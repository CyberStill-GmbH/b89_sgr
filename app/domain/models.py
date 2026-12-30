"""
Modelo de datos del SGR.

Organización de las tablas
──────────────────────────
  Acceso            Usuario · Rol · Sesion · IntentoAcceso
  Catálogos         Area · Proceso · Subproceso · ActivoInformacion · Configuracion
  Núcleo de riesgo  Riesgo · Control · PlanAccion · AvancePlan
  Eventos y KRI     EventoRiesgo · Kri · MedicionKri
  Transversales     Seguimiento · Evidencia · Notificacion · ReglaNotificacion · Auditoria

Criterio de carga
─────────────────
  Solo las colecciones que la API serializa usan carga anticipada («selectin»):
  los controles y planes de un riesgo, los subprocesos de un proceso, las mediciones
  de un indicador y los roles de un usuario. Las referencias del hijo hacia su padre
  usan carga diferida, porque combinarlas con las colecciones del padre genera ciclos
  de carga que multiplican las consultas de forma explosiva.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Table, Text, Column,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.core.database import Base, Registro, ahora

# ═════════════════════════════════════════════════════════════════════════════
# ACCESO
# ═════════════════════════════════════════════════════════════════════════════

usuario_rol = Table(
    "usuario_rol",
    Base.metadata,
    Column("usuario_id", ForeignKey("usuario.id", ondelete="CASCADE"), primary_key=True),
    Column("rol_id", ForeignKey("rol.id", ondelete="CASCADE"), primary_key=True),
)


class Rol(Registro):
    __tablename__ = "rol"

    nombre: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    permisos: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    del_sistema: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    usuarios: Mapped[list["Usuario"]] = relationship(
        secondary=usuario_rol, back_populates="roles"
    )


class Usuario(Registro):
    __tablename__ = "usuario"

    usuario: Mapped[str] = mapped_column(String(60), unique=True, index=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(300), nullable=False)
    correo: Mapped[str | None] = mapped_column(String(160), index=True)
    cargo: Mapped[str | None] = mapped_column(String(300))
    clave_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    area: Mapped["Area | None"] = relationship()

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    debe_cambiar_clave: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    clave_actualizada_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, nullable=False)

    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DateTime)
    ultimo_acceso: Mapped[datetime | None] = mapped_column(DateTime)

    # ── Procedencia de la cuenta ─────────────────────────────────────────────
    #
    # «local»  la cuenta nació en este sistema; su contraseña vive acá y se administra acá.
    # «entra»  la cuenta llegó del directorio corporativo; su contraseña vive en Microsoft.
    #
    # La distinción no es informativa: es la frontera de lo que la sincronización puede tocar.
    # Ninguna cuenta local se modifica ni se desactiva jamás desde el directorio, y esa es la
    # razón por la que el administrador del sistema sobrevive a cualquier cambio en Azure —
    # incluido que alguien borre el grupo, revoque el secreto o desconecte el inquilino.
    origen: Mapped[str] = mapped_column(String(20), default="local", nullable=False, index=True)

    # Identificador del objeto en Entra ID. Es el ancla de la correspondencia entre la cuenta
    # de acá y la de allá, y se prefiere al correo o al UPN porque esos dos cambian cuando una
    # persona se casa, cambia de apellido o la entidad migra de dominio; el identificador no.
    #
    # Solo lleva índice, no restricción de unicidad. En SQL Server una restricción única admite
    # UN solo NULL, y todas las cuentas locales lo tienen: la restricción haría imposible tener
    # dos cuentas locales. La unicidad se comprueba en el servicio antes de escribir.
    entra_oid: Mapped[str | None] = mapped_column(String(64), index=True)
    entra_upn: Mapped[str | None] = mapped_column(String(160))
    sincronizado_en: Mapped[datetime | None] = mapped_column(DateTime)

    @property
    def del_directorio(self) -> bool:
        """Si la cuenta la gobierna el directorio corporativo y no este sistema."""
        return self.origen == "entra"

    roles: Mapped[list[Rol]] = relationship(
        secondary=usuario_rol, back_populates="usuarios", lazy="selectin"
    )

    # ── Ayudas de dominio ────────────────────────────────────────────────────
    @property
    def permisos(self) -> set[str]:
        """Unión de los permisos de todos sus roles."""
        return {p for rol in self.roles for p in (rol.permisos or [])}

    def puede(self, permiso: str) -> bool:
        return permiso in self.permisos

    @property
    def esta_bloqueado(self) -> bool:
        return bool(self.bloqueado_hasta and self.bloqueado_hasta > ahora())

    @property
    def nombres_roles(self) -> list[str]:
        return sorted(rol.nombre for rol in self.roles)


class Sesion(Registro):
    __tablename__ = "sesion"

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), index=True, nullable=False
    )
    usuario: Mapped[Usuario] = relationship(lazy="joined")

    huella: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expira_en: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revocada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    origen_ip: Mapped[str | None] = mapped_column(String(64))
    agente: Mapped[str | None] = mapped_column(String(255))

    @property
    def vigente(self) -> bool:
        return not self.revocada and self.expira_en > ahora()


class IntentoAcceso(Registro):
    """Bitácora de intentos de autenticación, exitosos y fallidos."""

    __tablename__ = "intento_acceso"

    usuario_texto: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    exitoso: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    motivo: Mapped[str | None] = mapped_column(String(300))
    origen_ip: Mapped[str | None] = mapped_column(String(64))
    agente: Mapped[str | None] = mapped_column(String(255))


# ═════════════════════════════════════════════════════════════════════════════
# CATÁLOGOS
# ═════════════════════════════════════════════════════════════════════════════


# ── Sobre el largo de los nombres ────────────────────────────────────────────
#
# Todo campo descriptivo que la entidad escribe a partir de su propia documentación admite 500
# caracteres. Los nombres reales de una entidad financiera no son etiquetas: llevan dentro la
# aclaración, la referencia normativa o el proceso al que pertenecen —«Falta de verificación de
# la titularidad de la cuenta debido a la incorrecta identificación del titular conforme al
# procedimiento…»— y rondan los 350.
#
# Se ajustó dos veces a lo que se vio ese día —200, luego 255— y las dos veces se volvió a
# chocar. 500 es holgado a propósito. Para el detalle que aun así no cabe está el campo de
# descripción, y el importador lo dice cuando el texto se pasa.


class Area(Registro):
    __tablename__ = "area"

    codigo: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    linea_defensa: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    procesos: Mapped[list["Proceso"]] = relationship(back_populates="area")


# Niveles de criticidad de un proceso. Se declaran acá y no como texto libre para que la
# interfaz, la importación y la API no puedan ofrecer variantes distintas de lo mismo.
NIVEL_PROCESO_BAJO = "Bajo"
NIVEL_PROCESO_MEDIO = "Medio"
NIVEL_PROCESO_ALTO = "Alto"
NIVELES_PROCESO = (NIVEL_PROCESO_BAJO, NIVEL_PROCESO_MEDIO, NIVEL_PROCESO_ALTO)


class Proceso(Registro):
    __tablename__ = "proceso"

    codigo: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    # 500 y no 200: los nombres reales de la entidad llevan la aclaración dentro del propio
    # nombre y rondaban los 300 caracteres. Ajustar el límite a lo que se vio hoy garantiza
    # volver a chocar el mes que viene; el sitio para el detalle es «descripcion», y el
    # importador lo dice cuando el texto no cabe.
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(String(30), default="Operativo", nullable=False)

    # ── Criticidad: se DERIVA de los subprocesos ─────────────────────────────
    #
    # La criticidad vive en el subproceso, no acá. Un proceso como «Captación de Recursos
    # Externos» es demasiado amplio para tener un solo nivel: la negociación de una captación
    # y su cancelación no pesan lo mismo, y obligarlas a compartir nivel obliga a elegir entre
    # sobrevalorar la una o subestimar la otra.
    #
    # Esta columna se conserva y guarda **el nivel más alto de sus subprocesos**. No se edita:
    # la recalcula el servicio cada vez que un subproceso cambia. Está almacenada y no
    # calculada al vuelo para que el filtro por criticidad siga siendo una consulta indexada
    # sobre una columna, sin unir con subprocesos en cada listado.
    criticidad: Mapped[str] = mapped_column(String(10), default="Bajo", nullable=False)

    # `critico` es la columna original, de cuando esto era un sí/no. Se conserva y se mantiene
    # al día sola —ver el validador de abajo— porque la usan la plantilla de importación y los
    # reportes que ya están en manos de la entidad. Quitarla exigiría recrear la tabla en una
    # base en producción, y el beneficio no compensa el riesgo.
    #
    # La fuente de la verdad es `criticidad`. Nadie debería escribir `critico` a mano.
    critico: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    @validates("criticidad")
    def _sincronizar_critico(self, _clave: str, valor: str) -> str:
        """
        Mantiene el booleano heredado en sintonía con el nivel derivado.

        Va en un validador y no en el servicio a propósito: así no hay forma de escribir la
        criticidad por un camino que se olvide de actualizar el booleano. Dos columnas que
        dicen lo mismo divergen en cuanto la sincronización dependa de que alguien se acuerde.
        """
        self.critico = valor == NIVEL_PROCESO_ALTO
        return valor

    # ── Responsable del proceso ──────────────────────────────────────────────
    #
    # Tres campos y no uno, porque hay dos situaciones que conviven y ninguna puede quedar
    # fuera:
    #
    #   · La persona TIENE cuenta en el sistema. Entonces `responsable_id` la señala, y el
    #     nombre y el correo se leen de su cuenta: siempre al día, aunque se case y cambie de
    #     apellido o el área migre de dominio de correo.
    #   · La persona NO tiene cuenta —una jefatura antes de que sistemas la cree, un proveedor
    #     durante una implantación, un área que no usa el SGR—. Entonces se escriben a mano.
    #
    # Exigir cuenta empujaría a dejar el proceso sin responsable, y un proceso sin responsable
    # es peor que uno con el nombre tecleado. Se admiten las dos y el sistema prefiere la
    # cuenta cuando existe.
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    area: Mapped[Area | None] = relationship(back_populates="procesos")

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    subprocesos: Mapped[list["Subproceso"]] = relationship(
        back_populates="proceso", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def responsable_nombre(self) -> str | None:
        """El nombre vigente: el de la cuenta si está vinculada, si no el escrito a mano."""
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def responsable_correo(self) -> str | None:
        """
        El correo al que hay que escribirle.

        Se prefiere el de la cuenta porque es el que la entidad mantiene. El tecleado se
        queda como respaldo para cuando no hay cuenta, no como alternativa a elegir: dos
        correos vigentes para la misma persona es cómo un aviso acaba yendo al buzón que
        alguien dejó de leer hace dos años.
        """
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        return self.correo_responsable


class Subproceso(Registro):
    __tablename__ = "subproceso"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)

    # El proceso siempre tuvo descripción y el subproceso no. La consecuencia práctica era que
    # la explicación —«Tesorería envía reportes a BCR y SBS, con horario de corte…»— se metía
    # dentro del nombre, entre paréntesis, hasta reventar el largo de la columna. El sitio
    # para eso es este campo, sin límite de caracteres.
    descripcion: Mapped[str | None] = mapped_column(Text)

    proceso_id: Mapped[int] = mapped_column(
        ForeignKey("proceso.id", ondelete="CASCADE"), nullable=False
    )
    proceso: Mapped[Proceso] = relationship(back_populates="subprocesos")

    # ── Responsable del subproceso ───────────────────────────────────────────
    #
    # Mismo esquema que el del proceso, y por una razón concreta: un proceso de desembolso
    # puede tener la evaluación crediticia a cargo de Riesgos y el abono a cargo de
    # Operaciones. Con un solo responsable en la cabecera, el aviso de una revisión atrasada
    # llegaría a quien no puede resolverla, y la trazabilidad diría que responde alguien que
    # no ejecuta ese tramo.
    #
    # Sin responsable propio, el subproceso hereda el del proceso. Así no obliga a repetir el
    # dato cuando de verdad es el mismo, que es el caso más común.
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    # ── Criticidad ───────────────────────────────────────────────────────────
    #
    # Acá es donde vive de verdad. Es el tramo de trabajo que se puede valorar con criterio:
    # tiene un responsable concreto, un riesgo asociado y un impacto acotado.
    criticidad: Mapped[str] = mapped_column(String(10), default="Bajo", nullable=False)

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    @property
    def responsable_propio(self) -> bool:
        """Si tiene responsable declarado, o si lo hereda del proceso."""
        return bool(self.responsable_id or self.responsable)

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        if self.responsable:
            return self.responsable
        return self.proceso.responsable_nombre if self.proceso else None

    @property
    def responsable_correo(self) -> str | None:
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        if self.responsable or self.responsable_id:
            return self.correo_responsable
        return self.proceso.responsable_correo if self.proceso else None


# Escala de valoración de un activo de información
ETIQUETAS_CID: dict[int, str] = {
    1: "Muy baja", 2: "Baja", 3: "Media", 4: "Alta", 5: "Muy alta",
}


class ActivoInformacion(Registro):
    __tablename__ = "activo_informacion"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    tipo: Mapped[str] = mapped_column(String(60), default="Información", nullable=False)
    propietario: Mapped[str | None] = mapped_column(String(300))
    custodio: Mapped[str | None] = mapped_column(String(300))
    clasificacion: Mapped[str] = mapped_column(String(40), default="Interno", nullable=False)

    # Valoración CID, 1 a 5
    confidencialidad: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    integridad: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    disponibilidad: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    proceso_id: Mapped[int | None] = mapped_column(ForeignKey("proceso.id", ondelete="SET NULL"))
    proceso: Mapped[Proceso | None] = relationship()

    # Continuidad del negocio
    rto_horas: Mapped[float | None] = mapped_column(Float)
    rpo_horas: Mapped[float | None] = mapped_column(Float)

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    @property
    def criticidad(self) -> str:
        """
        Criticidad del activo: el **máximo** de sus tres dimensiones.

        Se toma el valor máximo de las tres características y no su promedio. La lógica es
        conservadora a propósito: un activo con
        confidencialidad 5 e integridad y disponibilidad 1 sigue siendo crítico, porque
        una sola dimensión comprometida basta para producir un incidente grave.

        Promediarlas diluiría justamente eso.
        """
        return ETIQUETAS_CID[self.valor_maximo]

    @property
    def valor_maximo(self) -> int:
        return max(self.confidencialidad, self.integridad, self.disponibilidad)

    def valoracion_de(self, dimension: str) -> int:
        """
        Valoración del activo en una dimensión concreta.

        La usa el riesgo de seguridad de la información: si el riesgo afecta la
        confidencialidad, su impacto se ancla en la confidencialidad del activo y no en el
        máximo, que podría venir de otra dimensión que el riesgo no toca.
        """
        return {
            "Confidencialidad": self.confidencialidad,
            "Integridad": self.integridad,
            "Disponibilidad": self.disponibilidad,
        }.get(dimension, self.valor_maximo)


class DeclaracionApetito(Registro):
    """
    Declaración anual del apetito y la tolerancia de pérdida.

    El Comité de Riesgos aprueba cada año el límite de pérdida operacional que la entidad
    está dispuesta a asumir, expresado como un porcentaje de una base económica —el
    patrimonio efectivo al cierre del año— que cambia de un ejercicio a otro.

    Se guarda una fila por año y no un parámetro que se sobrescribe, porque un riesgo
    valorado en un ejercicio se comparó contra el apetito de ese ejercicio. Sin la historia,
    una revisión posterior no podría reconstruir por qué una pérdida se consideró aceptable
    en su momento.
    """

    __tablename__ = "declaracion_apetito"

    anio: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)

    base_calculo: Mapped[str] = mapped_column(
        String(500), default="Patrimonio efectivo al cierre del año", nullable=False
    )
    monto_base: Mapped[float] = mapped_column(Float, nullable=False)

    apetito_pct: Mapped[float] = mapped_column(Float, nullable=False)
    tolerancia_pct: Mapped[float] = mapped_column(Float, nullable=False)

    aprobado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_aprobacion: Mapped[date | None] = mapped_column(Date)
    acta: Mapped[str | None] = mapped_column(String(300))
    observaciones: Mapped[str | None] = mapped_column(Text)

    @property
    def apetito_soles(self) -> float:
        """Monto de pérdida que la entidad asume sin requerir decisión del Comité."""
        return round(self.monto_base * self.apetito_pct / 100, 2)

    @property
    def tolerancia_soles(self) -> float:
        """Monto por encima del cual la pérdida acumulada es inaceptable."""
        return round(self.monto_base * self.tolerancia_pct / 100, 2)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DeclaracionApetito {self.anio}: {self.apetito_pct}% / {self.tolerancia_pct}%>"


class Desestimacion(Registro):
    """
    Registro de un elemento desestimado, con su sustento y la aprobación del Comité.

    Existe como tabla propia y no como columnas en cada modelo por dos razones. La primera es
    práctica: añadir columnas a una base ya creada exigiría una migración, y una tabla nueva
    la crea el sistema al arrancar sin tocar lo existente. La segunda es de fondo: así queda
    un registro uniforme de todo lo que se apartó de la gestión, consultable de una sola vez
    —«qué se desestimó este año y con qué respaldo»— en lugar de tener que recorrer cinco
    módulos para reconstruirlo.

    Desestimar no es eliminar. El elemento sigue en la base y en el histórico, marcado como
    inactivo, con el motivo y quién lo aprobó. Si la autoridad pregunta qué pasó con un plan,
    hay una respuesta. Un plan borrado no la tiene.
    """

    __tablename__ = "desestimacion"

    entidad: Mapped[str] = mapped_column(String(30), index=True, nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    codigo: Mapped[str | None] = mapped_column(String(40), index=True)
    resumen: Mapped[str | None] = mapped_column(String(500))

    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    aprobado_por: Mapped[str] = mapped_column(String(300), nullable=False)
    fecha_aprobacion: Mapped[date] = mapped_column(Date, nullable=False)
    acta: Mapped[str | None] = mapped_column(String(300))

    desestimado_por: Mapped[str | None] = mapped_column(String(60))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Desestimacion {self.entidad} {self.codigo}>"


class SegundoFactor(Registro):
    """
    Segundo factor de autenticación de un usuario, por aplicación autenticadora.

    Es una tabla propia y no columnas en `usuario` por la misma razón que la desestimación:
    añadir columnas a una base ya creada exigiría una migración, y una tabla nueva la crea el
    sistema al arrancar sin tocar lo existente.

    Hay además una razón de fondo. El secreto de un segundo factor es una credencial, y
    conviene que viva separada del registro de la persona: se revoca, se vuelve a generar y se
    borra sin tocar la cuenta, y quien consulte la tabla de usuarios no lo tiene delante.

    `ultimo_contador` es la defensa contra la reutilización de un código. Un código TOTP es
    válido durante treinta segundos, así que sin esta marca alguien que lo viera —por encima
    del hombro, en una captura de pantalla— podría usarlo dentro de esa ventana. Se guarda el
    contador del último código aceptado y no se admite ninguno igual o anterior.
    """

    __tablename__ = "segundo_factor"

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    usuario: Mapped["Usuario"] = relationship()

    # Secreto en base32, que es el formato que consumen las aplicaciones autenticadoras
    secreto: Mapped[str] = mapped_column(String(64), nullable=False)

    # Mientras no se confirme con un código válido, el segundo factor no se exige: si se
    # exigiera desde el momento de generar el secreto, un error al escanear dejaría a la
    # persona fuera de su propia cuenta.
    confirmado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmado_en: Mapped[datetime | None] = mapped_column(DateTime)

    ultimo_contador: Mapped[int | None] = mapped_column(Integer)
    ultimo_uso: Mapped[datetime | None] = mapped_column(DateTime)

    # Códigos de recuperación de un solo uso, guardados como hash. Son la salida cuando alguien
    # pierde el teléfono: sin ellos, la única vía sería que un administrador revoque el factor.
    codigos_respaldo: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    codigos_usados: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    revocado_por: Mapped[str | None] = mapped_column(String(60))
    revocado_en: Mapped[datetime | None] = mapped_column(DateTime)
    motivo_revocacion: Mapped[str | None] = mapped_column(Text)

    @property
    def vigente(self) -> bool:
        return self.confirmado and self.revocado_en is None

    @property
    def codigos_disponibles(self) -> int:
        return max(0, len(self.codigos_respaldo or []) - (self.codigos_usados or 0))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SegundoFactor usuario={self.usuario_id} vigente={self.vigente}>"


class ClaveTemporal(Registro):
    """
    Vigencia de una contraseña temporal emitida en un restablecimiento.

    Es una tabla propia y no una columna en `usuario` porque añadir columnas a una base ya
    creada exigiría una migración, y una tabla nueva la crea el sistema al arrancar.

    Hace falta distinguir dos situaciones que comparten la misma marca de «debe cambiar la
    contraseña»: la cuenta que un administrador acaba de crear, cuya contraseña inicial puede
    esperar a que la persona entre mañana, y la temporal de un restablecimiento, que viaja por
    correo y debe caducar pronto. Sin esta tabla, ambas se verían igual y habría que elegir entre
    caducar las dos o ninguna.
    """

    __tablename__ = "clave_temporal"

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    expira_en: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    motivo: Mapped[str | None] = mapped_column(String(300))
    emitida_por: Mapped[str | None] = mapped_column(String(300))

    @property
    def vencida(self) -> bool:
        from app.core.database import ahora

        return ahora() > self.expira_en


# ═════════════════════════════════════════════════════════════════════════════
# MATRIZ DE ACCESOS
#
# Mapea qué perfil de acceso corresponde a cada cargo en cada aplicativo. Es un instrumento de
# control distinto de los permisos del propio SGR: acá se documenta el acceso que las personas
# tienen en los sistemas de la entidad —el core bancario, el correo, la mesa de dinero— para
# poder revisarlo periódicamente y detectar quién tiene más de lo que su cargo justifica.
#
# Las filas son CARGOS y no personas, a propósito. La matriz describe el acceso que
# corresponde a una posición; lo que tenga una persona concreta se compara contra eso, y la
# diferencia es un hallazgo. Si las filas fueran personas, la matriz cambiaría con cada
# contratación y dejaría de servir como referencia.
# ═════════════════════════════════════════════════════════════════════════════


class Cargo(Registro):
    """Un cargo o puesto de la entidad. Es una fila de la matriz de accesos."""

    __tablename__ = "cargo"

    nombre: Mapped[str] = mapped_column(String(500), unique=True, index=True, nullable=False)
    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    area: Mapped["Area | None"] = relationship()
    descripcion: Mapped[str | None] = mapped_column(Text)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Cargo {self.nombre}>"


class Aplicativo(Registro):
    """
    Un sistema o aplicación de la entidad. Es una columna de la matriz.

    Se vincula opcionalmente con un activo de información: si el aplicativo ya está inventariado
    como activo, la matriz de accesos y la valoración de criticidad hablan del mismo objeto, y
    conviene que se pueda ver la relación en lugar de mantener dos listas paralelas.
    """

    __tablename__ = "aplicativo"

    nombre: Mapped[str] = mapped_column(String(500), unique=True, index=True, nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    responsable: Mapped[str | None] = mapped_column(String(300))
    critico: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    activo_informacion_id: Mapped[int | None] = mapped_column(
        ForeignKey("activo_informacion.id", ondelete="SET NULL")
    )
    activo_informacion: Mapped["ActivoInformacion | None"] = relationship()
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Aplicativo {self.nombre}>"


class PerfilAcceso(Registro):
    """
    Un nivel de acceso posible: Administrador, Usuario, Consulta, el nombre de un rol del
    aplicativo, o cualquier otro que la entidad use.

    Es un catálogo editable y no una lista fija en el código, porque cada aplicativo nombra sus
    perfiles a su manera y no hay un conjunto universal. Pero es catálogo y no texto libre en la
    celda: con texto libre, «Admin», «admin» y «ADMINISTRADOR» serían tres perfiles distintos y
    ningún reporte podría agrupar por nivel de privilegio.
    """

    __tablename__ = "perfil_acceso"

    nombre: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)

    # Marca los perfiles que conceden privilegios amplios. Sirve para que un reporte pueda
    # responder «cuántos cargos tienen acceso administrativo» sin depender de cómo se llame el
    # perfil en cada aplicativo.
    privilegiado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    orden: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PerfilAcceso {self.nombre}>"


class AccesoMatriz(Registro):
    """
    Una celda de la matriz: el perfil que corresponde a un cargo en un aplicativo.

    La ausencia de fila significa «sin acceso». Es más limpio que guardar una celda vacía por
    cada combinación: con cuarenta cargos y treinta aplicativos serían mil doscientas filas de
    las que la mayoría no dirían nada.
    """

    __tablename__ = "acceso_matriz"
    __table_args__ = (
        UniqueConstraint("cargo_id", "aplicativo_id", name="uq_acceso_cargo_aplicativo"),
    )

    cargo_id: Mapped[int] = mapped_column(
        ForeignKey("cargo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    aplicativo_id: Mapped[int] = mapped_column(
        ForeignKey("aplicativo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    perfil_id: Mapped[int] = mapped_column(
        ForeignKey("perfil_acceso.id", ondelete="RESTRICT"), index=True, nullable=False
    )

    cargo: Mapped[Cargo] = relationship()
    aplicativo: Mapped[Aplicativo] = relationship()
    perfil: Mapped[PerfilAcceso] = relationship()

    observacion: Mapped[str | None] = mapped_column(Text)
    aprobado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_aprobacion: Mapped[date | None] = mapped_column(Date)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AccesoMatriz cargo={self.cargo_id} app={self.aplicativo_id}>"


class PermisoTemporal(Registro):
    """
    Un acceso concedido por un plazo, fuera de lo que la matriz establece para el cargo.

    Es el complemento necesario de la matriz. La matriz dice lo que corresponde; esto registra
    las excepciones: una suplencia por vacaciones, un acceso para una migración, un proveedor
    durante una implantación. Sin este registro las excepciones se conceden por correo y nadie
    las retira, que es una de las observaciones más frecuentes en una revisión de accesos.

    El sistema avisa antes del vencimiento y cuando venció sin revocarse, usando el mismo motor
    de reglas que los planes y los indicadores.
    """

    __tablename__ = "permiso_temporal"

    # La persona se guarda como texto y no como usuario del SGR: el acceso concedido es en OTRO
    # sistema, y quien lo recibe puede no tener cuenta acá.
    persona: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    cargo_id: Mapped[int | None] = mapped_column(ForeignKey("cargo.id", ondelete="SET NULL"))
    cargo: Mapped[Cargo | None] = relationship()

    aplicativo_id: Mapped[int] = mapped_column(
        ForeignKey("aplicativo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    aplicativo: Mapped[Aplicativo] = relationship()
    perfil_id: Mapped[int] = mapped_column(
        ForeignKey("perfil_acceso.id", ondelete="RESTRICT"), nullable=False
    )
    perfil: Mapped[PerfilAcceso] = relationship()

    motivo: Mapped[str] = mapped_column(Text, nullable=False)
    solicitado_por: Mapped[str | None] = mapped_column(String(300))
    aprobado_por: Mapped[str] = mapped_column(String(300), nullable=False)

    fecha_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_fin: Mapped[date] = mapped_column(Date, index=True, nullable=False)

    # Vigente / Revocado / Vencido. El estado «Vencido» lo pone el sistema al pasar la fecha
    # sin que nadie confirme la revocación: es justamente el caso que hay que poder listar.
    estado: Mapped[str] = mapped_column(String(20), default="Vigente", nullable=False)
    revocado_en: Mapped[date | None] = mapped_column(Date)
    revocado_por: Mapped[str | None] = mapped_column(String(60))
    constancia_revocacion: Mapped[str | None] = mapped_column(Text)

    @property
    def dias_restantes(self) -> int | None:
        if self.estado != "Vigente":
            return None
        return (self.fecha_fin - date.today()).days

    @property
    def vencido_sin_revocar(self) -> bool:
        return self.estado == "Vigente" and self.fecha_fin < date.today()

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PermisoTemporal {self.persona} en {self.aplicativo_id}>"


class AprobacionPerfil(Registro):
    """
    Aprobación de los accesos de un perfil del sistema, y cada modificación posterior.

    Es una fila por evento y no un campo en el rol, porque lo que interesa auditar es la
    **secuencia**: cuándo se aprobó por primera vez, qué se cambió después, quién autorizó cada
    cambio y quién lo ejecutó. Con un solo campo de «aprobado por» se perdería todo salvo el
    último.

    `permisos_aprobados` guarda la instantánea de lo que se aprobó en ese momento. Es lo que
    permite responder la pregunta que hace útil este registro: **¿el perfil sigue siendo el que
    se aprobó?** Sin la instantánea, un rol al que alguien añadió una pantalla después de la
    aprobación se vería igual que uno intacto, y esa diferencia es precisamente el hallazgo.

    La separación entre quien aprueba y quien ejecuta no es burocracia: es segregación de
    funciones. Que la misma persona autorice y aplique un cambio de privilegios es exactamente lo
    que una revisión de accesos busca detectar.
    """

    __tablename__ = "aprobacion_perfil"

    rol_id: Mapped[int] = mapped_column(
        ForeignKey("rol.id", ondelete="CASCADE"), index=True, nullable=False
    )
    rol: Mapped["Rol"] = relationship()

    # «Aprobación» para la primera, «Modificación» para las siguientes, «Revisión» cuando se
    # recertifica sin cambiar nada. Los tres son eventos que una auditoría pide ver.
    tipo: Mapped[str] = mapped_column(String(20), default="Aprobación", nullable=False)

    aprobado_por: Mapped[str] = mapped_column(String(300), nullable=False)
    fecha_aprobacion: Mapped[date] = mapped_column(Date, nullable=False)
    ejecutado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_ejecucion: Mapped[date | None] = mapped_column(Date)

    referencia: Mapped[str | None] = mapped_column(String(300))
    observaciones: Mapped[str | None] = mapped_column(Text)

    # Instantánea de los permisos vigentes en el momento de aprobar
    permisos_aprobados: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    registrado_por: Mapped[str | None] = mapped_column(String(300))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AprobacionPerfil rol={self.rol_id} {self.tipo} {self.fecha_aprobacion}>"


class PantallaAplicativo(Registro):
    """
    Una pantalla, módulo o función de un aplicativo.

    Existe porque la matriz de accesos responde «el Cajero tiene perfil Usuario en el core» y esa
    frase no permite juzgar si el acceso es adecuado: hay que saber **qué permite el perfil
    Usuario**. Sin este nivel de detalle, aprobar una matriz es aprobar nombres de perfiles cuyo
    contenido nadie documentó.

    Las pantallas pertenecen a un aplicativo, no son globales: «Desembolsos» en el core y
    «Desembolsos» en el sistema de reportes son cosas distintas aunque se llamen igual.
    """

    __tablename__ = "pantalla_aplicativo"
    __table_args__ = (
        UniqueConstraint("aplicativo_id", "nombre", name="uq_pantalla_por_aplicativo"),
    )

    aplicativo_id: Mapped[int] = mapped_column(
        ForeignKey("aplicativo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    aplicativo: Mapped["Aplicativo"] = relationship()

    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    orden: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    # Marca las pantallas cuyo uso indebido tiene consecuencia directa: aprobar un desembolso,
    # modificar una tasa, cerrar un periodo. Permite revisar primero lo que importa.
    sensible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    activa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PantallaAplicativo {self.nombre} de {self.aplicativo_id}>"


class PerfilPantalla(Registro):
    """
    Qué nivel concede un perfil sobre una pantalla de un aplicativo.

    La ausencia de fila significa «sin acceso», igual que en la matriz de cargos: guardar una fila
    por cada combinación posible llenaría la tabla de nada.

    El perfil es el mismo catálogo que usa la matriz, y la pantalla pertenece a un aplicativo, así
    que el par ya identifica de qué aplicativo se habla. Eso permite que un perfil llamado
    «Usuario» conceda cosas distintas en dos sistemas sin necesidad de duplicar el catálogo.
    """

    __tablename__ = "perfil_pantalla"
    __table_args__ = (
        UniqueConstraint("perfil_id", "pantalla_id", name="uq_perfil_pantalla"),
    )

    perfil_id: Mapped[int] = mapped_column(
        ForeignKey("perfil_acceso.id", ondelete="CASCADE"), index=True, nullable=False
    )
    pantalla_id: Mapped[int] = mapped_column(
        ForeignKey("pantalla_aplicativo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    perfil: Mapped["PerfilAcceso"] = relationship()
    pantalla: Mapped[PantallaAplicativo] = relationship()

    # «lectura» o «escritura». Sin fila = sin acceso.
    nivel: Mapped[str] = mapped_column(String(12), nullable=False)
    observacion: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PerfilPantalla {self.perfil_id}/{self.pantalla_id} {self.nivel}>"


class Asignacion(Registro):
    """
    Quién es el responsable de una gestión, vinculado a su cuenta del sistema.

    El campo `responsable` de un plan, un control o un indicador es texto libre, y eso está bien
    para documentar. Pero un nombre escrito a mano **no permite gestionar**: la persona no puede
    entrar y ver qué tiene asignado, y el aviso se manda al `correo_responsable`, que también se
    teclea. Un dedazo ahí y el recordatorio no llega a nadie sin que nada falle.

    Esta tabla ata la gestión a una cuenta. Con ella el sistema puede responder «qué tengo
    asignado» y mandar el aviso al correo que está en el registro del usuario, no al que alguien
    escribió meses atrás.

    **No sustituye al texto libre, lo complementa.** Hay responsables que no tienen cuenta —un
    proveedor durante una implantación, un área que no usa el SGR— y exigir una cuenta para
    registrar un plan empujaría a no registrarlo. Cuando hay cuenta se vincula; cuando no, queda
    el texto y el sistema cuenta el hueco en lugar de ocultarlo.

    Es una tabla y no una columna en cada modelo porque añadir columnas a una base ya creada
    exigiría una migración, y porque así el mismo mecanismo sirve para los seis modelos que tienen
    responsable sin repetir nada en cada uno.
    """

    __tablename__ = "asignacion"
    __table_args__ = (
        UniqueConstraint("entidad", "entidad_id", name="uq_asignacion_por_entidad"),
    )

    entidad: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), index=True, nullable=False
    )
    usuario: Mapped["Usuario"] = relationship()

    asignado_por: Mapped[str | None] = mapped_column(String(300))
    observacion: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Asignacion {self.entidad}/{self.entidad_id} → {self.usuario_id}>"


class EjecutorRetiro(Registro):
    """
    Quién ejecuta el retiro de un acceso temporal, para que el aviso le llegue a esa persona.

    El aviso de vencimiento iba a quien figura como responsable del permiso, que normalmente es
    quien lo aprobó —una gerencia— y no quien lo retira. Retirar un acceso lo hace mesa de ayuda,
    infraestructura o el área que administra el aplicativo, y si el recordatorio no les llega, el
    acceso sigue vigente aunque el sistema haya avisado a alguien.

    El ejecutor puede ser **un área o una persona**, porque en la práctica es una de las dos: «que
    lo vea infraestructura» o «que lo haga Rosa». Se guarda la referencia y no el correo copiado,
    así que si el área cambia de responsable o la persona de correo, el aviso sigue llegando.

    Es una tabla propia porque añadir columnas a `permiso_temporal` exigiría una migración, y
    porque así el mismo mecanismo puede servir para otras gestiones que también necesiten
    distinguir quién autoriza de quién ejecuta.
    """

    __tablename__ = "ejecutor_retiro"
    __table_args__ = (
        UniqueConstraint("entidad", "entidad_id", name="uq_ejecutor_por_entidad"),
    )

    entidad: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)

    # «area» o «usuario». Uno de los dos identificadores va poblado según el tipo.
    tipo: Mapped[str] = mapped_column(String(12), nullable=False)
    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    usuario_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL")
    )
    area: Mapped["Area | None"] = relationship()
    usuario: Mapped["Usuario | None"] = relationship()

    observacion: Mapped[str | None] = mapped_column(Text)

    @property
    def nombre(self) -> str | None:
        if self.tipo == "area" and self.area:
            return self.area.nombre
        if self.tipo == "usuario" and self.usuario:
            return self.usuario.nombre
        return None

    @property
    def correo(self) -> str | None:
        """
        El correo al que avisar, tomado del registro y no copiado.

        Si el área cambia de responsable o la persona de correo, el aviso sigue llegando al sitio
        correcto sin que nadie tenga que actualizar cada permiso.
        """
        if self.tipo == "area" and self.area:
            return self.area.correo_responsable
        if self.tipo == "usuario" and self.usuario:
            return self.usuario.correo
        return None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<EjecutorRetiro {self.entidad}/{self.entidad_id} → {self.tipo}>"


class Supervision(Registro):
    """
    Quién es el jefe directo de cada usuario, para poder escalar un incumplimiento.

    Existe porque un recordatorio que se repite sin llegar a nadie más no consigue nada: pasado
    cierto plazo, lo que mueve una gestión atrasada es que su jefe se entere. Sin esta relación el
    sistema no sabe a quién escalar.

    Es una tabla y no una columna en `usuario` porque añadir columnas a una base ya creada
    exigiría una migración. Y tiene una ventaja: la relación de reporte cambia sin tocar el
    registro de la persona, que es lo que ocurre en una reorganización.

    Se impide que alguien sea su propio jefe y que se formen ciclos: con «A reporta a B» y «B
    reporta a A», escalar entraría en un bucle y el aviso no saldría de esas dos personas.
    """

    __tablename__ = "supervision"
    __table_args__ = (
        UniqueConstraint("usuario_id", name="uq_supervision_por_usuario"),
    )

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supervisor_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), index=True, nullable=False
    )

    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])
    supervisor: Mapped["Usuario"] = relationship(foreign_keys=[supervisor_id])

    observacion: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Supervision {self.usuario_id} → {self.supervisor_id}>"


class Configuracion(Registro):
    """Parámetros del sistema en formato clave-valor, editables sin tocar el código."""

    __tablename__ = "configuracion"

    clave: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    valor: Mapped[str] = mapped_column(Text, nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    grupo: Mapped[str] = mapped_column(String(40), default="general", nullable=False)


# ═════════════════════════════════════════════════════════════════════════════
# NÚCLEO DE RIESGO
# ═════════════════════════════════════════════════════════════════════════════

riesgo_activo = Table(
    "riesgo_activo",
    Base.metadata,
    Column("riesgo_id", ForeignKey("riesgo.id", ondelete="CASCADE"), primary_key=True),
    Column("activo_id", ForeignKey("activo_informacion.id", ondelete="CASCADE"), primary_key=True),
)


class Riesgo(Registro):
    __tablename__ = "riesgo"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    tipo: Mapped[str] = mapped_column(String(4), index=True, nullable=False)  # SI · CN · RO
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)

    # Descripción estructurada: evento + causa + consecuencia
    descripcion: Mapped[str | None] = mapped_column(Text)
    causa: Mapped[str | None] = mapped_column(Text)
    consecuencia: Mapped[str | None] = mapped_column(Text)

    # Clasificación
    factor_ro: Mapped[str | None] = mapped_column(String(60))
    tipo_evento: Mapped[str | None] = mapped_column(String(120))
    dimension_si: Mapped[str | None] = mapped_column(String(120))
    categoria: Mapped[str | None] = mapped_column(String(120))

    # Contexto organizacional
    proceso_id: Mapped[int | None] = mapped_column(ForeignKey("proceso.id", ondelete="SET NULL"))
    proceso: Mapped[Proceso | None] = relationship()
    subproceso_id: Mapped[int | None] = mapped_column(
        ForeignKey("subproceso.id", ondelete="SET NULL")
    )
    subproceso: Mapped[Subproceso | None] = relationship()

    @property
    def proceso_nombre(self) -> str | None:
        return self.proceso.nombre if self.proceso else None

    @property
    def subproceso_nombre(self) -> str | None:
        """
        El tramo al que pertenece el riesgo, o nada si es del proceso entero.

        Se expone por nombre y no solo por identificador porque lo consumen la ficha y el
        reporte, y ninguno debería tener que resolver una segunda consulta para escribir una
        celda.
        """
        return self.subproceso.nombre if self.subproceso else None
    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    area: Mapped[Area | None] = relationship()

    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))

    # ── Vínculo con la cuenta del responsable ────────────────────────────────
    #
    # Mismo esquema que en procesos y subprocesos: si la persona tiene cuenta, se señala y el
    # nombre y el correo se leen de ella —siempre al día—; si no la tiene, se escriben a mano.
    # Exigir cuenta empujaría a dejar el registro sin responsable, que es peor.
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def responsable_correo(self) -> str | None:
        """Se prefiere el de la cuenta: es el que la entidad mantiene al día."""
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        return self.correo_responsable

    activos: Mapped[list[ActivoInformacion]] = relationship(secondary=riesgo_activo)

    # ── Valoración inherente ─────────────────────────────────────────────────
    nivel_probabilidad: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    nivel_impacto: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    impacto_soles: Mapped[float | None] = mapped_column(Float)

    # ── Cómo se llegó a esa cifra ────────────────────────────────────────────
    #
    # Un importe sin memoria de cálculo es un número que nadie puede defender seis meses
    # después: ni quien lo puso, que ya no se acuerda, ni quien lo hereda, que no estaba. Y es
    # lo primero que pregunta una revisión —«¿de dónde sale este monto?»—.
    #
    # Se guardaba en un archivo aparte, que es donde estos datos se pierden. Va acá, es
    # opcional —hay riesgos cuyo importe es evidente— y sin límite de caracteres: el cálculo
    # puede ser una frase o media página con supuestos y fuentes.
    sustento_impacto: Mapped[str | None] = mapped_column(Text)

    score_inherente: Mapped[float | None] = mapped_column(Float)
    criticidad_inherente: Mapped[str | None] = mapped_column(String(20))
    exposicion_inherente: Mapped[float | None] = mapped_column(Float)

    # ── Valoración residual (derivada de los controles) ──────────────────────
    solidez_controles: Mapped[float | None] = mapped_column(Float)
    efectividad: Mapped[str | None] = mapped_column(String(20))
    probabilidad_residual: Mapped[float | None] = mapped_column(Float)
    score_residual: Mapped[float | None] = mapped_column(Float)
    criticidad_residual: Mapped[str | None] = mapped_column(String(20))
    exposicion_residual: Mapped[float | None] = mapped_column(Float)
    valoracion: Mapped[str | None] = mapped_column(String(30))

    # ── Tratamiento y ciclo de vida ──────────────────────────────────────────
    estrategia: Mapped[str | None] = mapped_column(String(30))
    justificacion_estrategia: Mapped[str | None] = mapped_column(Text)
    estado: Mapped[str] = mapped_column(String(30), default="Identificado", nullable=False)

    fecha_identificacion: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    fecha_ultima_evaluacion: Mapped[date | None] = mapped_column(Date)
    fecha_proxima_evaluacion: Mapped[date | None] = mapped_column(Date)
    frecuencia_evaluacion_meses: Mapped[int] = mapped_column(Integer, default=12, nullable=False)

    aprobado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_aprobacion: Mapped[date | None] = mapped_column(Date)

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    observaciones: Mapped[str | None] = mapped_column(Text)

    # ── Relaciones ───────────────────────────────────────────────────────────
    controles: Mapped[list["Control"]] = relationship(
        back_populates="riesgo", lazy="selectin", cascade="all, delete-orphan"
    )
    planes: Mapped[list["PlanAccion"]] = relationship(
        back_populates="riesgo", lazy="selectin", cascade="all, delete-orphan"
    )
    eventos: Mapped[list["EventoRiesgo"]] = relationship(back_populates="riesgo")
    kris: Mapped[list["Kri"]] = relationship(back_populates="riesgo")
    seguimientos: Mapped[list["Seguimiento"]] = relationship(
        back_populates="riesgo", cascade="all, delete-orphan"
    )


class Control(Registro):
    __tablename__ = "control"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)

    riesgo_id: Mapped[int] = mapped_column(
        ForeignKey("riesgo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    riesgo: Mapped[Riesgo] = relationship(back_populates="controles")

    tipo: Mapped[str] = mapped_column(String(20), default="Preventivo", nullable=False)
    naturaleza: Mapped[str] = mapped_column(String(20), default="Manual", nullable=False)
    frecuencia: Mapped[str] = mapped_column(String(20), default="Mensual", nullable=False)

    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))

    # ── Vínculo con la cuenta del responsable ────────────────────────────────
    #
    # Mismo esquema que en procesos y subprocesos: si la persona tiene cuenta, se señala y el
    # nombre y el correo se leen de ella —siempre al día—; si no la tiene, se escriben a mano.
    # Exigir cuenta empujaría a dejar el registro sin responsable, que es peor.
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def responsable_correo(self) -> str | None:
        """Se prefiere el de la cuenta: es el que la entidad mantiene al día."""
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        return self.correo_responsable
    evidencia_esperada: Mapped[str | None] = mapped_column(Text)

    planes: Mapped[list["PlanAccion"]] = relationship(back_populates="control")

    # ── Evaluación de diseño (6 variables, 0 a 100) ──────────────────────────
    d_segun_diseno: Mapped[float | None] = mapped_column(Float)
    d_oportunidad: Mapped[float | None] = mapped_column(Float)
    d_periodicidad: Mapped[float | None] = mapped_column(Float)
    d_asignacion: Mapped[float | None] = mapped_column(Float)
    d_documentacion: Mapped[float | None] = mapped_column(Float)
    d_constancia: Mapped[float | None] = mapped_column(Float)

    # ── Evaluación de ejecución (3 variables, 0 a 100) ───────────────────────
    e_materializacion: Mapped[float | None] = mapped_column(Float)
    e_diseno_cobertura: Mapped[float | None] = mapped_column(Float)
    e_evidencia: Mapped[float | None] = mapped_column(Float)

    # ── Resultados calculados ────────────────────────────────────────────────
    nivel_diseno: Mapped[float | None] = mapped_column(Float)
    nivel_ejecucion: Mapped[float | None] = mapped_column(Float)
    solidez: Mapped[float | None] = mapped_column(Float)
    efectividad: Mapped[str | None] = mapped_column(String(20))

    fecha_ultima_evaluacion: Mapped[date | None] = mapped_column(Date)
    evaluado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_proxima_evaluacion: Mapped[date | None] = mapped_column(Date)

    estado: Mapped[str] = mapped_column(String(30), default="Vigente", nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    @property
    def variables_diseno(self) -> dict[str, float | None]:
        return {
            "segun_diseno": self.d_segun_diseno,
            "oportunidad": self.d_oportunidad,
            "periodicidad": self.d_periodicidad,
            "asignacion": self.d_asignacion,
            "documentacion": self.d_documentacion,
            "constancia": self.d_constancia,
        }

    @property
    def variables_ejecucion(self) -> dict[str, float | None]:
        return {
            "materializacion": self.e_materializacion,
            "diseno_cobertura": self.e_diseno_cobertura,
            "evidencia": self.e_evidencia,
        }


class PlanAccion(Registro):
    __tablename__ = "plan_accion"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    accion: Mapped[str] = mapped_column(Text, nullable=False)
    # 200 y no 60: acá va el texto libre de un plan que no cuelga de la matriz —«Hallazgo de
    # Auditoría Interna, informe AI-2026-014»— y una referencia de informe con su número no
    # cabe en sesenta caracteres.
    origen: Mapped[str] = mapped_column(
        String(200), default="Evaluación de riesgos", nullable=False
    )

    riesgo_id: Mapped[int | None] = mapped_column(ForeignKey("riesgo.id", ondelete="CASCADE"))
    riesgo: Mapped[Riesgo | None] = relationship(back_populates="planes")
    control_id: Mapped[int | None] = mapped_column(ForeignKey("control.id", ondelete="SET NULL"))
    control: Mapped["Control | None"] = relationship(back_populates="planes")
    evento_id: Mapped[int | None] = mapped_column(ForeignKey("evento_riesgo.id", ondelete="SET NULL"))
    kri_id: Mapped[int | None] = mapped_column(ForeignKey("kri.id", ondelete="SET NULL"))
    # El proyecto va APARTE de los cuatro vínculos de arriba, no en su lugar: aquéllos dicen
    # qué trata el plan, éste dice bajo qué iniciativa se ejecuta. Ver la nota en Proyecto.
    proyecto_id: Mapped[int | None] = mapped_column(
        ForeignKey("proyecto.id", ondelete="SET NULL"), index=True
    )
    proyecto: Mapped["Proyecto | None"] = relationship(back_populates="planes", lazy="selectin")
    tareas: Mapped[list["Tarea"]] = relationship(
        back_populates="plan", lazy="selectin", cascade="all, delete-orphan",
        order_by="Tarea.orden",
    )
    tareas_periodicas: Mapped[list["TareaPeriodica"]] = relationship(
        back_populates="plan", lazy="selectin", cascade="all, delete-orphan",
    )

    prioridad: Mapped[str] = mapped_column(String(20), default="Media", nullable=False)
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))

    # ── Vínculo con la cuenta del responsable ────────────────────────────────
    #
    # Mismo esquema que en procesos y subprocesos: si la persona tiene cuenta, se señala y el
    # nombre y el correo se leen de ella —siempre al día—; si no la tiene, se escriben a mano.
    # Exigir cuenta empujaría a dejar el registro sin responsable, que es peor.
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def responsable_correo(self) -> str | None:
        """Se prefiere el de la cuenta: es el que la entidad mantiene al día."""
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        return self.correo_responsable

    fecha_inicio: Mapped[date | None] = mapped_column(Date)
    fecha_compromiso: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_cierre_real: Mapped[date | None] = mapped_column(Date)

    # El avance sigue siendo columna y no propiedad calculada, aunque un plan CON tareas lo
    # derive de ellas. La razón es que el sistema entero lo lee —el tablero, los reportes, los
    # pendientes, la exportación al Comité— y convertirlo en propiedad obligaría a cargar las
    # tareas de cada plan en todas esas consultas. Lo que hace el servicio es RECALCULARLO y
    # escribirlo cada vez que una tarea cambia, y bloquear el reporte manual mientras el plan
    # tenga tareas: si se pudieran las dos cosas, la cifra se contradiría consigo misma.
    avance: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estado: Mapped[str] = mapped_column(String(30), default="Pendiente", nullable=False)
    replanteos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    validado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_validacion: Mapped[date | None] = mapped_column(Date)
    conclusion: Mapped[str | None] = mapped_column(Text)

    avances: Mapped[list["AvancePlan"]] = relationship(
        back_populates="plan", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def dias_restantes(self) -> int | None:
        if self.fecha_cierre_real or not self.fecha_compromiso:
            return None
        return (self.fecha_compromiso - date.today()).days

    @property
    def vencido(self) -> bool:
        return self.fecha_cierre_real is None and self.fecha_compromiso < date.today()


class AvancePlan(Registro):
    """Bitácora de reportes de avance de un plan de acción."""

    __tablename__ = "avance_plan"

    plan_id: Mapped[int] = mapped_column(
        ForeignKey("plan_accion.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan: Mapped[PlanAccion] = relationship(back_populates="avances")

    fecha: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    avance_anterior: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    avance_nuevo: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    comentario: Mapped[str | None] = mapped_column(Text)
    registrado_por: Mapped[str | None] = mapped_column(String(300))
    fecha_compromiso_anterior: Mapped[date | None] = mapped_column(Date)
    fecha_compromiso_nueva: Mapped[date | None] = mapped_column(Date)


# ═════════════════════════════════════════════════════════════════════════════
# PROYECTOS
# ═════════════════════════════════════════════════════════════════════════════


class Proyecto(Registro):
    """
    Iniciativa bajo la cual se ejecutan planes de acción.

    Un proyecto NO es un quinto origen del plan, al lado del control, el riesgo, el evento y
    el indicador. Esos cuatro responden «¿qué debilidad trata este plan?». El proyecto responde
    otra pregunta —«¿bajo qué iniciativa se ejecuta?»— y las dos son independientes: el plan
    que endurece la autenticación trata la debilidad de un control Y pertenece al proyecto de
    MFA, sin que una cosa reemplace a la otra.

    Por eso `PlanAccion.proyecto_id` es un campo APARTE del vínculo y no una alternativa. Si
    fuera una alternativa, colgar un plan de un proyecto lo dejaría sin decir qué trata, que es
    justo la trazabilidad falsa que el módulo de planes evita a propósito.

    El avance NO se teclea: se deriva de los planes que contiene, igual que el semáforo de un
    indicador se calcula y no se declara. Un proyecto al 80 % con sus planes al 30 % es un
    reporte que nadie puede sustentar.
    """

    __tablename__ = "proyecto"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    # Qué justifica el proyecto en un sistema de riesgos. No es adorno: es lo que se responde
    # cuando el Comité pregunta por qué la entidad gasta en esto.
    objetivo: Mapped[str | None] = mapped_column(Text)

    # ── Quién responde ───────────────────────────────────────────────────────
    # Mismo esquema que en planes y procesos: cuenta si la hay, texto si no.
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )
    # El patrocinador es quien responde ante el Directorio, y casi nunca es el mismo que
    # ejecuta. Separarlos evita que un proyecto quede sin doliente cuando cambia el jefe.
    patrocinador: Mapped[str | None] = mapped_column(String(300))

    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))
    area: Mapped["Area | None"] = relationship(lazy="selectin")

    prioridad: Mapped[str] = mapped_column(String(20), default="Media", nullable=False)
    estado: Mapped[str] = mapped_column(String(30), default="Planificado", nullable=False)

    fecha_inicio: Mapped[date | None] = mapped_column(Date)
    fecha_fin_prevista: Mapped[date | None] = mapped_column(Date)
    fecha_cierre_real: Mapped[date | None] = mapped_column(Date)

    # El presupuesto se pregunta en dos pasos —¿tiene aprobado? y luego cuánto— porque un
    # importe vacío es ambiguo: no distingue «no tiene presupuesto» de «nadie lo llenó».
    # Con la marca aparte, un proyecto sin presupuesto aprobado lo DICE, y uno que lo tiene
    # sin monto es un dato incompleto que se puede reclamar.
    tiene_presupuesto: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    presupuesto: Mapped[float | None] = mapped_column(Float)
    moneda: Mapped[str] = mapped_column(String(6), default="PEN", nullable=False)

    # El patrocinador se vincula a una cuenta igual que el responsable: copiar sólo el texto
    # deja el dato congelado cuando la persona cambia de correo o deja la entidad.
    patrocinador_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    patrocinador_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[patrocinador_id], lazy="selectin"
    )

    # Por qué se cerró o se canceló. Se exige al cerrar y queda en la ficha: un proyecto
    # cerrado sin motivo no responde la pregunta de una revisión —¿se cerró porque se
    # cumplió el objetivo, o porque se quedó sin presupuesto?—, y son cosas muy distintas
    # cuando el proyecto trataba riesgos que ahora quedan sin tratar.
    conclusion: Mapped[str | None] = mapped_column(Text)
    # Cuántas veces se sacó de «Cerrado». Mismo criterio que los replanteos de un plan: un
    # proyecto que se cierra y se reabre tres veces no se cerró nunca, y eso tiene que
    # verse sin leer la pista de auditoría entera.
    reaperturas: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    planes: Mapped[list["PlanAccion"]] = relationship(
        back_populates="proyecto", lazy="selectin"
    )
    # Tareas que cuelgan del proyecto sin pasar por un plan: trabajo real de la iniciativa
    # que no llegó a ser un compromiso formal ante nadie.
    tareas_sueltas: Mapped[list["Tarea"]] = relationship(
        back_populates="proyecto", lazy="selectin", cascade="all, delete-orphan",
        order_by="Tarea.orden",
    )
    tareas_periodicas: Mapped[list["TareaPeriodica"]] = relationship(
        back_populates="proyecto", lazy="selectin", cascade="all, delete-orphan",
    )
    # Los riesgos que el proyecto trata. Es lo que lo justifica dentro del SGR y lo que
    # permite responder «¿qué riesgos quedan sin tratar si este proyecto se cancela?».
    riesgos: Mapped[list["Riesgo"]] = relationship(
        secondary="proyecto_riesgo", lazy="selectin"
    )

    @property
    def responsable_nombre(self) -> str | None:
        """
        El nombre de la cuenta vinculada, y si no el que se escribió a mano.

        Se prefiere el de la cuenta porque es el que la entidad mantiene al día: el texto se
        queda como estaba el día que alguien lo tecleó.
        """
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def responsable_correo(self) -> str | None:
        """El de la cuenta si la hay: es a donde de verdad llegan los avisos."""
        if self.responsable_cuenta is not None and self.responsable_cuenta.correo:
            return self.responsable_cuenta.correo
        return self.correo_responsable

    @property
    def patrocinador_nombre(self) -> str | None:
        if self.patrocinador_cuenta is not None:
            return self.patrocinador_cuenta.nombre
        return self.patrocinador

    @property
    def unidades_de_avance(self) -> list[float]:
        """
        Lo que compone el avance: cada plan vigente y cada tarea suelta vigente.

        Las dos cosas cuentan porque las dos son trabajo del proyecto. Lo que NO se cuenta dos
        veces son las tareas que están dentro de un plan: ésas ya determinan el avance de su
        plan, y sumarlas aparte las pesaría doble.
        """
        unidades = [p.avance for p in self.planes if p.estado != "Desestimado"]
        unidades += [
            100.0 if t.estado == "Hecha" else 0.0
            for t in self.tareas_sueltas if t.estado != "Cancelada"
        ]
        return unidades

    @property
    def avance(self) -> float:
        """
        Avance del proyecto, derivado de su trabajo vigente.

        Es un promedio simple: ponderarlo por esfuerzo exigiría un campo de esfuerzo que nadie
        mantiene al día, y un peso inventado es peor que ninguno. Lo desestimado y lo cancelado
        no cuentan: si contaran, desestimar un plan atrasado subiría el avance del proyecto.
        """
        unidades = self.unidades_de_avance
        if not unidades:
            return 0.0
        return round(sum(unidades) / len(unidades), 1)

    @property
    def avance_compromisos(self) -> float | None:
        """
        Sólo los planes: lo que la entidad comprometió ante alguien.

        Va aparte del avance general a propósito. Un proyecto puede mostrar 80 % porque se
        completaron ocho tareas internas mientras su único compromiso formal sigue en 20 %, y
        ese es exactamente el reporte que no se puede sustentar ante el Comité. Con las dos
        cifras a la vista, esa diferencia se ve en lugar de promediarse.
        """
        vivos = [p for p in self.planes if p.estado != "Desestimado"]
        if not vivos:
            return None
        return round(sum(p.avance for p in vivos) / len(vivos), 1)

    @property
    def tareas_hechas(self) -> tuple[int, int]:
        """Tareas sueltas completadas sobre el total vigente."""
        vivas = [t for t in self.tareas_sueltas if t.estado != "Cancelada"]
        return sum(1 for t in vivas if t.estado == "Hecha"), len(vivas)

    @property
    def planes_vencidos(self) -> int:
        return sum(1 for p in self.planes if p.estado != "Desestimado" and p.vencido)

    @property
    def vencido(self) -> bool:
        if self.fecha_cierre_real or not self.fecha_fin_prevista:
            return False
        return self.fecha_fin_prevista < date.today()


class ProyectoRiesgo(Base):
    """Los riesgos que trata un proyecto."""

    __tablename__ = "proyecto_riesgo"

    proyecto_id: Mapped[int] = mapped_column(
        ForeignKey("proyecto.id", ondelete="CASCADE"), primary_key=True
    )
    riesgo_id: Mapped[int] = mapped_column(
        ForeignKey("riesgo.id", ondelete="CASCADE"), primary_key=True
    )


# ═════════════════════════════════════════════════════════════════════════════
# EVENTOS DE PÉRDIDA Y KRI
# ═════════════════════════════════════════════════════════════════════════════


class EventoRiesgo(Registro):
    """Base de datos de eventos de pérdida, conforme a la SBS."""

    __tablename__ = "evento_riesgo"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    titulo: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(String(4), default="RO", nullable=False)

    riesgo_id: Mapped[int | None] = mapped_column(ForeignKey("riesgo.id", ondelete="SET NULL"))
    riesgo: Mapped[Riesgo | None] = relationship(back_populates="eventos")
    proceso_id: Mapped[int | None] = mapped_column(ForeignKey("proceso.id", ondelete="SET NULL"))
    area_id: Mapped[int | None] = mapped_column(ForeignKey("area.id", ondelete="SET NULL"))

    factor_ro: Mapped[str | None] = mapped_column(String(60))
    tipo_evento: Mapped[str | None] = mapped_column(String(120))
    severidad: Mapped[str] = mapped_column(String(20), default="Media", nullable=False)

    fecha_ocurrencia: Mapped[date | None] = mapped_column(Date)
    fecha_descubrimiento: Mapped[date | None] = mapped_column(Date)
    fecha_contabilizacion: Mapped[date | None] = mapped_column(Date)
    fecha_cierre: Mapped[date | None] = mapped_column(Date)

    moneda: Mapped[str] = mapped_column(String(6), default="PEN", nullable=False)
    perdida_bruta: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    recuperacion: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    perdida_neta: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    perdida_potencial: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    causa_raiz: Mapped[str | None] = mapped_column(Text)
    leccion_aprendida: Mapped[str | None] = mapped_column(Text)
    reportado_sbs: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reportado_por: Mapped[str | None] = mapped_column(String(300))
    estado: Mapped[str] = mapped_column(String(30), default="Registrado", nullable=False)


class Kri(Registro):
    """Indicador clave de riesgo, con umbrales de semaforización."""

    __tablename__ = "kri"

    codigo: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(500), nullable=False)
    tipo: Mapped[str] = mapped_column(String(4), default="RO", nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    formula: Mapped[str | None] = mapped_column(Text)
    fuente_datos: Mapped[str | None] = mapped_column(String(500))
    unidad: Mapped[str] = mapped_column(String(30), default="%", nullable=False)

    # "ascendente": más alto es peor · "descendente": más bajo es peor
    sentido: Mapped[str] = mapped_column(String(15), default="ascendente", nullable=False)
    umbral_verde: Mapped[float] = mapped_column(Float, nullable=False)
    umbral_ambar: Mapped[float] = mapped_column(Float, nullable=False)
    umbral_rojo: Mapped[float] = mapped_column(Float, nullable=False)

    frecuencia: Mapped[str] = mapped_column(String(20), default="Mensual", nullable=False)
    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))


    riesgo_id: Mapped[int | None] = mapped_column(ForeignKey("riesgo.id", ondelete="SET NULL"))
    riesgo: Mapped[Riesgo | None] = relationship(back_populates="kris")
    proceso_id: Mapped[int | None] = mapped_column(ForeignKey("proceso.id", ondelete="SET NULL"))

    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    mediciones: Mapped[list["MedicionKri"]] = relationship(
        back_populates="kri", lazy="selectin", cascade="all, delete-orphan",
        order_by="MedicionKri.fecha.desc()",
    )

    def semaforo(self, valor: float | None) -> str:
        """
        Clasifica un valor medido según los umbrales y el sentido del indicador.

        Los tres umbrales delimitan tres tramos. El rojo empieza PASADO el umbral rojo: un
        valor igual al umbral todavía es ámbar, en los dos sentidos. Es la lectura natural de
        «el límite es 5» —cinco está dentro del límite— y la que hace simétricas las dos
        ramas.

        La primera versión clasificaba como rojo todo lo que no llegara al ámbar, y con eso
        `umbral_rojo` no se usaba nunca: se declaraba y no cambiaba nada. En un indicador de
        cumplimiento con verde 96, ámbar 95 y rojo 83, un 94 salía «Rojo» —igual que un 40—,
        cuando lo que la entidad declaró es que el rojo empieza en 83.

        Que el tercer umbral fuera decorativo era el síntoma: si todo lo que baja del ámbar es
        rojo, no hay nada que declarar en el rojo.
        """
        if valor is None:
            return "Sin medición"

        if self.sentido == "ascendente":
            # Un valor más ALTO es peor: la mora, los reclamos, los descuadres.
            if valor <= self.umbral_verde:
                return "Verde"
            if valor <= self.umbral_rojo:
                # Incluye el tramo del ámbar: la rama que lo comprobaba aparte devolvía lo
                # mismo y no podía alcanzarse, porque el validador ya exige ámbar ≤ rojo.
                return "Ámbar"
            return "Rojo"

        # Un valor más BAJO es peor: el cumplimiento, la cobertura, la disponibilidad.
        if valor >= self.umbral_verde:
            return "Verde"
        if valor >= self.umbral_rojo:
            return "Ámbar"
        return "Rojo"


class MedicionKri(Registro):
    __tablename__ = "medicion_kri"
    __table_args__ = (UniqueConstraint("kri_id", "periodo", name="uq_medicion_periodo"),)

    kri_id: Mapped[int] = mapped_column(
        ForeignKey("kri.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kri: Mapped[Kri] = relationship(back_populates="mediciones")

    periodo: Mapped[str] = mapped_column(String(20), nullable=False)  # p. ej. 2026-07
    fecha: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    valor: Mapped[float] = mapped_column(Float, nullable=False)
    estado: Mapped[str] = mapped_column(String(20), default="Verde", nullable=False)
    comentario: Mapped[str | None] = mapped_column(Text)
    registrado_por: Mapped[str | None] = mapped_column(String(300))


# ═════════════════════════════════════════════════════════════════════════════
# TRANSVERSALES
# ═════════════════════════════════════════════════════════════════════════════


class Seguimiento(Registro):
    """Registro de revisiones periódicas sobre un riesgo."""

    __tablename__ = "seguimiento"

    riesgo_id: Mapped[int] = mapped_column(
        ForeignKey("riesgo.id", ondelete="CASCADE"), index=True, nullable=False
    )
    riesgo: Mapped[Riesgo] = relationship(back_populates="seguimientos")

    fecha: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    tipo: Mapped[str] = mapped_column(String(40), default="Revisión periódica", nullable=False)
    hallazgo: Mapped[str | None] = mapped_column(Text)
    conclusion: Mapped[str | None] = mapped_column(Text)

    score_anterior: Mapped[float | None] = mapped_column(Float)
    score_nuevo: Mapped[float | None] = mapped_column(Float)
    requiere_accion: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    registrado_por: Mapped[str | None] = mapped_column(String(300))
    proxima_revision: Mapped[date | None] = mapped_column(Date)


class Tarea(Registro):
    """
    Unidad de ejecución. Cuelga de un plan de acción o directamente de un proyecto.

    Por qué existe
    ──────────────
    El plan de acción es un artefacto regulatorio: tiene código, fecha de compromiso y cierre
    formal con conclusión validada. «Coordinar con el proveedor» no es eso, y obligar a que lo
    sea tiene dos costos: ensucia el inventario de planes que ve el Comité —cuando el
    supervisor pregunta cuántos hay abiertos, el número incluiría gestiones internas— y pide
    un cierre validado para trabajo de dos días, con lo que la gente deja de registrarlo y el
    proyecto ya no refleja lo que pasa.

    Un padre y sólo uno
    ───────────────────
    O cuelga de un plan, o cuelga de un proyecto. Nunca de los dos: si colgara de ambos, su
    avance contaría dos veces —una dentro del plan y otra suelta en la cartera— y el avance
    del proyecto dejaría de significar algo. Es la misma razón por la que un plan pertenece a
    una sola cartera.

    La frontera con el plan
    ───────────────────────
    Si el compromiso se asumió ante alguien —Comité, Directorio, auditoría, el regulador— es
    un plan. Si es trabajo interno para llegar a ese compromiso, es tarea. La tarea que
    resulte ser más de lo que parecía se promueve a plan y conserva su historia.
    """

    __tablename__ = "tarea"

    titulo: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)

    # Exactamente uno de los dos. Lo verifica el servicio: una restricción CHECK sería más
    # estricta pero no podría explicar por qué, y este error lo va a leer una persona.
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_accion.id", ondelete="CASCADE"), index=True
    )
    plan: Mapped["PlanAccion | None"] = relationship(back_populates="tareas", lazy="selectin")
    proyecto_id: Mapped[int | None] = mapped_column(
        ForeignKey("proyecto.id", ondelete="CASCADE"), index=True
    )
    proyecto: Mapped["Proyecto | None"] = relationship(
        back_populates="tareas_sueltas", lazy="selectin"
    )

    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    fecha_limite: Mapped[date | None] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(String(20), default="Pendiente", nullable=False)
    fecha_hecha: Mapped[date | None] = mapped_column(Date)
    orden: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Se enciende cuando el cierre de esta tarea tiene que quedar sustentado. No está
    # encendido siempre a propósito: exigir un archivo para «convocar la reunión» enseña a
    # subir cualquier cosa con tal de avanzar, y entonces la evidencia deja de probar nada.
    requiere_evidencia: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    # Si esta tarea es la ocurrencia de una definición periódica, de cuál y de qué periodo.
    # El periodo se guarda como texto —«2026-03», «2026-T2», «2026»— porque es una etiqueta
    # que se muestra, y derivarlo de la fecha en cada consulta obligaría a repetir la regla
    # de la frecuencia en cada sitio que la mire.
    periodica_id: Mapped[int | None] = mapped_column(
        ForeignKey("tarea_periodica.id", ondelete="CASCADE"), index=True
    )
    periodica: Mapped["TareaPeriodica | None"] = relationship(
        back_populates="ocurrencias", lazy="selectin"
    )
    periodo: Mapped[str | None] = mapped_column(String(16))

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def vencida(self) -> bool:
        if self.estado in ("Hecha", "Cancelada") or not self.fecha_limite:
            return False
        return self.fecha_limite < date.today()


class TareaPeriodica(Registro):
    """
    Definición de una tarea que se repite: la plantilla, no el trabajo.

    Separar la definición de la ocurrencia es lo que permite marcar la revisión de marzo sin
    marcar la de abril. Cada ocurrencia es una `Tarea` normal, con su fecha, su evidencia y su
    estado propios; esta tabla sólo dice qué se repite, cada cuánto y quién responde.

    Es el mismo patrón que el sistema ya usa para los indicadores: un KRI declara su frecuencia
    y sus mediciones son registros independientes. Copiarlo lo hace predecible para quien ya
    conoce el sistema, en vez de inventar un mecanismo paralelo.

    Alternativas descartadas
    ────────────────────────
    · Crear las doce ocurrencias de golpe: once tareas futuras contarían como no hechas y el
      plan quedaría clavado en 8 %.
    · Una tarea que se reinicia al marcarla: se pierde la historia, y no se podría probar que
      la revisión de marzo se hizo. Para una entidad supervisada, la evidencia de cada ciclo
      es justamente el punto.

    Cuándo NO usar esto
    ───────────────────
    Si la actividad se repite indefinidamente, casi siempre es un CONTROL y no una tarea: el
    sistema ya tiene controles con frecuencia y evaluación de diseño y ejecución. Las tareas
    periódicas son para ciclos acotados —la capacitación trimestral mientras dure el proyecto—,
    no para la operación permanente de la entidad.
    """

    __tablename__ = "tarea_periodica"

    titulo: Mapped[str] = mapped_column(String(500), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)

    # El mismo padre que una tarea suelta: uno de los dos, nunca ambos.
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_accion.id", ondelete="CASCADE"), index=True
    )
    plan: Mapped["PlanAccion | None"] = relationship(
        back_populates="tareas_periodicas", lazy="selectin"
    )
    proyecto_id: Mapped[int | None] = mapped_column(
        ForeignKey("proyecto.id", ondelete="CASCADE"), index=True
    )
    proyecto: Mapped["Proyecto | None"] = relationship(
        back_populates="tareas_periodicas", lazy="selectin"
    )

    frecuencia: Mapped[str] = mapped_column(String(20), default="Mensual", nullable=False)

    responsable: Mapped[str | None] = mapped_column(String(300))
    correo_responsable: Mapped[str | None] = mapped_column(String(160))
    responsable_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuario.id", ondelete="SET NULL"), index=True
    )
    responsable_cuenta: Mapped["Usuario | None"] = relationship(
        foreign_keys=[responsable_id], lazy="selectin"
    )

    requiere_evidencia: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    desde: Mapped[date] = mapped_column(Date, nullable=False)
    # El ciclo acotado: hasta cuándo se sigue generando. Sin fecha de fin, la definición
    # generaría ocurrencias para siempre, y eso es un control disfrazado de tarea.
    hasta: Mapped[date | None] = mapped_column(Date)
    activa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Días desde que abre el periodo hasta la fecha límite de esa ocurrencia. Sin esto, todas
    # vencerían el día 1 y estarían atrasadas desde que nacen.
    dias_de_plazo: Mapped[int] = mapped_column(Integer, default=10, nullable=False)

    ocurrencias: Mapped[list["Tarea"]] = relationship(
        back_populates="periodica", lazy="selectin",
    )

    @property
    def responsable_nombre(self) -> str | None:
        if self.responsable_cuenta is not None:
            return self.responsable_cuenta.nombre
        return self.responsable

    @property
    def cumplimiento(self) -> tuple[int, int]:
        """Ciclos cerrados sobre ciclos ya abiertos. No cuenta los que aún no llegaron."""
        abiertas = [t for t in self.ocurrencias if t.estado != "Cancelada"]
        return sum(1 for t in abiertas if t.estado == "Hecha"), len(abiertas)


class LlaveSeguridad(Registro):
    """
    Una llave física registrada como segundo factor: YubiKey, Titan, o el propio dispositivo.

    Por qué WebAuthn y no el OTP de Yubico
    ──────────────────────────────────────
    Una YubiKey puede usarse de tres formas, y sólo una aporta algo que el sistema no tenga ya:

    · Guardando el TOTP en la llave (Yubico Authenticator): funciona HOY con el segundo factor
      que ya existe, sin cambiar nada. Pero sigue siendo un código de seis dígitos, y un código
      se puede teclear en una página falsa.
    · OTP de Yubico contra YubiCloud: exige salida a Internet en cada ingreso, y este sistema
      tiene que funcionar sin red.
    · WebAuthn/FIDO2: la llave firma un reto que incluye el ORIGEN de la página. Una página
      falsa recibe una firma que no sirve en el sitio real. Eso es lo que no se puede lograr
      con un código, y es la razón real por la que una entidad compra llaves físicas.

    Qué se guarda y qué no
    ──────────────────────
    Sólo la CLAVE PÚBLICA y el identificador de la credencial. La privada nunca sale de la
    llave: ni el servidor ni un respaldo de la base pueden reconstruirla, y por eso robar la
    base no permite suplantar a nadie.

    El contador de firmas detecta clonación: la llave lo incrementa en cada uso, y un valor
    que no avanza delata una copia. No todas las llaves lo implementan —las que no, lo dejan
    en cero—, así que se vigila pero no se exige.
    """

    __tablename__ = "llave_seguridad"

    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuario.id", ondelete="CASCADE"), index=True, nullable=False
    )
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id], lazy="selectin")

    # El nombre lo pone quien la registra: «la llave del llavero», «la de respaldo del cajón».
    # Sin nombre, con dos llaves registradas nadie sabe cuál está retirando. Va a 200 como el
    # resto de campos que escribe una persona: 120 se queda corto en cuanto alguien describe
    # dónde guarda la llave, y truncar el texto de alguien es una forma tonta de perder datos.
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)

    credencial_id: Mapped[str] = mapped_column(String(512), unique=True, index=True,
                                               nullable=False)
    clave_publica: Mapped[str] = mapped_column(Text, nullable=False)
    contador: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Identifica el modelo de llave. Sirve para responder en una revisión «¿todas las llaves
    # del área son del modelo aprobado?» sin pedirle a nadie que mire su llavero.
    aaguid: Mapped[str | None] = mapped_column(String(64))
    transportes: Mapped[str | None] = mapped_column(String(120))

    ultimo_uso: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Evidencia(Registro):
    """Archivo adjunto asociado a cualquier entidad del sistema."""

    __tablename__ = "evidencia"

    entidad: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entidad_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)

    nombre_original: Mapped[str] = mapped_column(String(255), nullable=False)
    nombre_almacenado: Mapped[str] = mapped_column(String(255), nullable=False)
    tipo_mime: Mapped[str | None] = mapped_column(String(120))
    tamano_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    descripcion: Mapped[str | None] = mapped_column(Text)
    subido_por: Mapped[str | None] = mapped_column(String(300))


class ReglaNotificacion(Registro):
    """Regla que dispara notificaciones automáticas al cumplirse una condición."""

    __tablename__ = "regla_notificacion"

    codigo: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text)
    # plan_por_vencer · plan_vencido · kri_en_rojo · riesgo_sin_evaluar · control_sin_evaluar ...
    disparador: Mapped[str] = mapped_column(String(60), nullable=False)
    dias_antelacion: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    destinatarios: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    notificar_responsable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    canal: Mapped[str] = mapped_column(String(20), default="sistema", nullable=False)

    # ── Ojo con el nombre ────────────────────────────────────────────────────
    # `plantilla` NO guarda una plantilla: guarda la criticidad del aviso —«Crítica»,
    # «Advertencia», «Informativa»—. El nombre viene de la primera versión y cambiarlo exigiría
    # migrar una columna en uso. Se deja, y se anota acá para que nadie lo busque como lo que
    # no es. El texto del mensaje son las dos columnas de abajo.
    plantilla: Mapped[str | None] = mapped_column(Text)

    # ── El texto del aviso ───────────────────────────────────────────────────
    #
    # Vacío significa «usa el texto de fábrica», que está escrito en el código de cada regla.
    # No se copia el texto de fábrica a la base al sembrar, a propósito: si se copiara, una
    # mejora en la redacción no llegaría nunca a las instalaciones existentes, porque la base
    # ya tendría su copia del texto viejo y nadie sabría que quedó congelada.
    #
    # Admiten variables entre llaves — {codigo}, {responsable}, {dias} — distintas en cada
    # regla, porque un plan tiene fecha de compromiso y un indicador tiene umbral. Cuáles
    # admite cada una se declara en el servicio y se muestra en la pantalla.
    asunto_plantilla: Mapped[str | None] = mapped_column(String(500))
    cuerpo_plantilla: Mapped[str | None] = mapped_column(Text)

    activa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ultima_ejecucion: Mapped[datetime | None] = mapped_column(DateTime)


class Notificacion(Registro):
    __tablename__ = "notificacion"

    titulo: Mapped[str] = mapped_column(String(500), nullable=False)
    mensaje: Mapped[str] = mapped_column(Text, nullable=False)
    criticidad: Mapped[str] = mapped_column(String(20), default="Informativa", nullable=False)

    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id", ondelete="CASCADE"))
    destinatario_correo: Mapped[str | None] = mapped_column(String(160))

    entidad: Mapped[str | None] = mapped_column(String(40))
    entidad_id: Mapped[int | None] = mapped_column(Integer)
    regla_codigo: Mapped[str | None] = mapped_column(String(40))

    leida: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fecha_lectura: Mapped[datetime | None] = mapped_column(DateTime)
    enviada_correo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_envio: Mapped[str | None] = mapped_column(Text)


class RegistroActividad(Registro):
    """
    Registro de actividad: toda operación que hace cada usuario, consultas incluidas.

    Es distinto de la pista de auditoría y los dos hacen falta. La auditoría responde
    «qué cambió y de qué valor a qué valor», y por eso guarda el antes y el después de
    cada modificación. Este registro responde «qué hizo esta persona», que incluye lo
    que solo miró: quién consultó la matriz completa, quién descargó el inventario de
    controles, quién entró a la pantalla de usuarios.

    Para control de seguridad la segunda pregunta importa tanto como la primera. Una
    fuga de información no deja rastro en la auditoría, porque no modifica nada.
    """

    __tablename__ = "registro_actividad"

    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id", ondelete="SET NULL"))
    usuario_texto: Mapped[str | None] = mapped_column(String(60), index=True)

    metodo: Mapped[str] = mapped_column(String(10), nullable=False)
    ruta: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    consulta: Mapped[str | None] = mapped_column(String(500))

    # Nombre legible de la operación, derivado de la ruta: «Consultar la matriz de riesgos»
    operacion: Mapped[str | None] = mapped_column(String(120), index=True)
    naturaleza: Mapped[str] = mapped_column(String(20), default="lectura", nullable=False)

    estado_http: Mapped[int | None] = mapped_column(Integer, index=True)
    duracion_ms: Mapped[int | None] = mapped_column(Integer)

    origen_ip: Mapped[str | None] = mapped_column(String(64))
    agente: Mapped[str | None] = mapped_column(String(255))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<RegistroActividad {self.usuario_texto} {self.metodo} {self.ruta}>"


class Auditoria(Registro):
    """Pista de auditoría: quién hizo qué, cuándo y con qué valores."""

    __tablename__ = "auditoria"

    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id", ondelete="SET NULL"))
    usuario_texto: Mapped[str | None] = mapped_column(String(60), index=True)

    accion: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entidad: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entidad_id: Mapped[int | None] = mapped_column(Integer, index=True)
    descripcion: Mapped[str | None] = mapped_column(Text)

    valores_antes: Mapped[dict | None] = mapped_column(JSON)
    valores_despues: Mapped[dict | None] = mapped_column(JSON)

    origen_ip: Mapped[str | None] = mapped_column(String(64))
    ruta: Mapped[str | None] = mapped_column(String(255))
