"""
Límite de tasa por dirección de origen.

El sistema ya bloquea una cuenta tras varios intentos fallidos, pero eso no impide tantear
muchas cuentas distintas desde el mismo origen: con cinco intentos por cuenta y un listado de
usuarios plausibles, un atacante prueba cientos de combinaciones sin activar ningún bloqueo.
Este límite cierra esa vía.

Dos advertencias sobre su alcance, que conviene conocer antes de confiar en él:

*Vive en la memoria del proceso.* Si el sistema se levanta con varios trabajadores, cada uno
lleva su propio contador y el límite efectivo se multiplica. Para un despliegue con varios
procesos hace falta un contador compartido; en la instalación de un solo proceso —que es la
prevista— funciona tal cual.

*Se reinicia al reiniciar el servicio.* Es aceptable: el objetivo es frenar un tanteo
automatizado, no llevar un historial, y para eso está la bitácora de accesos.
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

from app.core import redis_cliente


class LimitePorOrigen:
    """
    Ventana deslizante de intentos por dirección de origen.

    Si Redis está disponible, el contador es COMPARTIDO entre procesos y réplicas (se corrige
    así que, con varios trabajadores, el límite efectivo se multiplicara). Si no, cae al
    contador en memoria del proceso, como antes. El `nombre` identifica al limitador para que
    su contador sea estable entre procesos y no se mezcle con el de otros limitadores.
    """

    def __init__(self, maximo: int, ventana_segundos: int, nombre: str = "global") -> None:
        self.maximo = maximo
        self.ventana = ventana_segundos
        self.nombre = nombre
        self._intentos: dict[str, deque[float]] = defaultdict(deque)
        self._candado = threading.Lock()

    def _clave(self, origen: str) -> str:
        return f"sgr:tasa:{self.nombre}:{origen}"

    def _rechazar(self, espera: int) -> None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "error": "Demasiados intentos de acceso desde esta dirección.",
                "detalles": [
                    f"Se admiten {self.maximo} intentos cada {self.ventana // 60} minuto(s).",
                    f"Vuelve a intentarlo en unos {espera} segundos.",
                ],
            },
            headers={"Retry-After": str(espera)},
        )

    def ajustar(self, maximo: int) -> None:
        """Alinea el máximo con la política vigente, que se edita desde Administración."""
        with self._candado:
            if self.maximo != maximo:
                self.maximo = maximo

    def registrar(self, origen: str | None) -> None:
        """
        Anota un intento y rechaza si el origen excedió el límite.

        Se rechaza con 429 y se indica cuántos segundos falta esperar, porque un mensaje que
        solo dice «demasiados intentos» deja al usuario legítimo sin saber qué hacer.
        """
        if not origen:
            return

        rc = redis_cliente.cliente()
        if rc is not None:
            try:
                self._registrar_redis(rc, origen)
                return
            except HTTPException:
                raise
            except Exception:  # noqa: BLE001 — Redis cayó; seguimos con memoria local
                redis_cliente.marcar_caido()

        ahora = time.monotonic()
        with self._candado:
            cola = self._intentos[origen]
            while cola and ahora - cola[0] > self.ventana:
                cola.popleft()

            if len(cola) >= self.maximo:
                espera = int(self.ventana - (ahora - cola[0])) + 1
                self._rechazar(espera)

            cola.append(ahora)

            # Se descartan los orígenes sin actividad reciente, para que la estructura no
            # crezca indefinidamente si alguien varía la dirección en cada intento.
            if len(self._intentos) > 5000:
                for clave in [k for k, v in self._intentos.items()
                              if not v or ahora - v[-1] > self.ventana]:
                    del self._intentos[clave]

    def perdonar(self, origen: str | None) -> None:
        """
        Descuenta el intento de un origen. Se llama tras un ingreso correcto.

        Sin esto, alguien que trabaja con normalidad —entra, sale, vuelve a entrar— consumiría
        su cuota igual que un atacante.
        """
        if not origen:
            return
        rc = redis_cliente.cliente()
        if rc is not None:
            try:
                rc.zpopmax(self._clave(origen), 1)  # quita el intento más reciente
                return
            except Exception:  # noqa: BLE001
                redis_cliente.marcar_caido()
        with self._candado:
            cola = self._intentos.get(origen)
            if cola:
                cola.pop()

    def _registrar_redis(self, rc, origen: str) -> None:
        """Ventana deslizante en Redis con un sorted-set por origen (contador compartido)."""
        clave = self._clave(origen)
        ahora = time.time()
        corte = ahora - self.ventana
        rc.zremrangebyscore(clave, 0, corte)
        cuenta = rc.zcard(clave)
        if cuenta >= self.maximo:
            primero = rc.zrange(clave, 0, 0, withscores=True)
            espera = int(self.ventana - (ahora - primero[0][1])) + 1 if primero else self.ventana
            self._rechazar(max(1, espera))
        # miembro único: el score es el instante; el sufijo evita colisiones en el mismo ms.
        rc.zadd(clave, {f"{ahora:.6f}:{secrets.token_hex(4)}": ahora})
        rc.expire(clave, self.ventana + 1)

    def reiniciar(self) -> None:
        """
        Vacía los contadores.

        Existe para las pruebas: la suite hace decenas de ingresos fallidos a propósito
        —tanteo, medición de temporización, bloqueo por cuenta— y sin poder reiniciar el
        contador esas pruebas se estorbarían entre sí en lugar de comprobar cada cosa.
        """
        rc = redis_cliente.cliente()
        if rc is not None:
            try:
                for k in rc.scan_iter(f"sgr:tasa:{self.nombre}:*"):
                    rc.delete(k)
            except Exception:  # noqa: BLE001
                redis_cliente.marcar_caido()
        with self._candado:
            self._intentos.clear()

    def estado(self, origen: str | None) -> dict:
        rc = redis_cliente.cliente()
        if origen and rc is not None:
            try:
                clave = self._clave(origen)
                rc.zremrangebyscore(clave, 0, time.time() - self.ventana)
                return {"intentos_recientes": rc.zcard(clave),
                        "maximo": self.maximo, "ventana_segundos": self.ventana}
            except Exception:  # noqa: BLE001
                redis_cliente.marcar_caido()
        with self._candado:
            cola = self._intentos.get(origen or "", deque())
            ahora = time.monotonic()
            vigentes = sum(1 for t in cola if ahora - t <= self.ventana)
        return {
            "intentos_recientes": vigentes,
            "maximo": self.maximo,
            "ventana_segundos": self.ventana,
        }


class BloqueoSimulado:
    """
    Reproduce el bloqueo por intentos fallidos para cuentas que no existen.

    Existe para cerrar un oráculo de enumeración que estaba a la vista: el mensaje de una
    contraseña incorrecta incluye cuántos intentos quedan antes del bloqueo, y ese contador
    solo podía calcularse para una cuenta real. Una cuenta inexistente recibía «Usuario o
    contraseña incorrectos» a secas, así que la diferencia de texto revelaba, en el primer
    intento, si el usuario existía.

    El sistema ya igualaba el **tiempo** de respuesta con un hash señuelo. Igualar el tiempo
    mientras el texto delataba la respuesta era defender la puerta con la ventana abierta.

    Con este contador, un usuario desconocido recibe la misma secuencia de mensajes y los
    mismos códigos de estado que uno real: mismo contador descendente, mismo bloqueo al
    agotarlo, misma duración.

    Vive en la memoria del proceso, igual que el límite por origen, y con el mismo alcance:
    varios trabajadores llevan cuentas separadas, y se reinicia al reiniciar el servicio. Para
    lo que hace —igualar respuestas— es suficiente: no es un control de acceso, ya que estas
    cuentas no existen y nunca van a poder entrar.
    """

    def __init__(self, maximo: int, bloqueo_minutos: int) -> None:
        self.maximo = maximo
        self.bloqueo = bloqueo_minutos
        self._intentos: dict[str, int] = {}
        self._bloqueados: dict[str, float] = {}
        self._candado = threading.Lock()

    def ajustar(self, maximo: int, bloqueo_minutos: int) -> None:
        """
        Alinea los valores con la política vigente.

        Hace falta porque el contador se construye al importar el módulo, y desde entonces la
        política puede haber cambiado desde Administración. Si no se ajustara, las cuentas
        inexistentes seguirían la política antigua y las reales la nueva: la diferencia de
        comportamiento volvería a delatar cuáles existen.
        """
        with self._candado:
            if self.maximo != maximo or self.bloqueo != bloqueo_minutos:
                self.maximo = maximo
                self.bloqueo = bloqueo_minutos

    def minutos_de_bloqueo_restantes(self, usuario: str) -> int | None:
        """Minutos que faltan si esta cuenta figura como bloqueada; None si no lo está."""
        with self._candado:
            hasta = self._bloqueados.get(usuario)
            if hasta is None:
                return None
            restante = hasta - time.monotonic()
            if restante <= 0:
                del self._bloqueados[usuario]
                self._intentos.pop(usuario, None)
                return None
            # El mismo redondeo que usa una cuenta real, o el minuto que se muestra
            # delataría cuál de las dos ramas respondió.
            return max(1, int(restante // 60))

    def registrar_fallo(self, usuario: str) -> int:
        """
        Anota un intento fallido y devuelve cuántos quedan.

        Devuelve 0 cuando el intento agota la cuota: en ese momento la cuenta pasa a figurar
        como bloqueada, igual que le ocurriría a una real.
        """
        with self._candado:
            self._intentos[usuario] = self._intentos.get(usuario, 0) + 1
            restantes = self.maximo - self._intentos[usuario]
            if restantes <= 0:
                self._bloqueados[usuario] = time.monotonic() + self.bloqueo * 60
                self._intentos[usuario] = 0
                return 0

            # La estructura no debe crecer sin tope si alguien prueba miles de nombres
            if len(self._intentos) > 5000:
                self._intentos.clear()
            return restantes

    def reiniciar(self) -> None:
        """Vacía los contadores. Para las pruebas."""
        with self._candado:
            self._intentos.clear()
            self._bloqueados.clear()
