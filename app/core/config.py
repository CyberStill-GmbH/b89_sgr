"""Configuración central del SGR. Se alimenta de variables de entorno / archivo .env."""
from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent.parent
DATOS = RAIZ / "datos"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=RAIZ / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ── Identidad institucional ──────────────────────────────────────────────
    APP_NAME: str = "SGR — Sistema de Gestión de Riesgos"
    # Se muestra en la barra lateral. Sirve para responder de un vistazo la pregunta que más
    # tiempo cuesta cuando un arreglo «no funciona»: ¿está corriendo el código nuevo?
    VERSION: str = "1.1.0"
    # Razón social de la entidad que opera ESTA instalación. B89 despliega una instalación
    # por entidad —B89 S.A. y B89 Payments S.A.C.—, así que este valor, la base de datos y
    # el puerto son lo único que distingue una de otra.
    ENTIDAD: str = "B89 Payments S.A.C."
    METODOLOGIA: str = "Política de Gestión Integral de Riesgos POL-GIR-01 · ISO 31000:2018"

    # ── Servidor local ───────────────────────────────────────────────────────
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    DEBUG: bool = False

    # ── Seguridad de acceso ──────────────────────────────────────────────────
    # Pimienta del hash de contraseñas. No es un valor decorativo: se combina con cada
    # contraseña antes de derivar su hash, así que un atacante que se lleve la base de datos
    # no puede intentar contraseñas sin conocerla. Cambiarla invalida los hashes existentes.
    SECRET_KEY: str = "cambia-esta-clave-por-una-cadena-larga-y-aleatoria"

    # La cookie de sesión solo debe viajar cifrada cuando haya HTTPS. En una instalación
    # local sobre HTTP tiene que quedar en falso, o el navegador la descartaría.
    COOKIE_SECURE: bool = False

    # La documentación interactiva de la API (/docs y /redoc) expone el mapa completo de
    # rutas y esquemas. Es útil durante la instalación y las pruebas; en un servidor
    # accesible desde la red conviene apagarla.
    DOCS_HABILITADAS: bool = True

    # Intentos de ingreso admitidos por dirección de origen. El bloqueo por cuenta no
    # impide tantear muchas cuentas distintas desde el mismo sitio; este límite sí.
    # Solo se hace caso a la cabecera X-Forwarded-For cuando hay un proxy inverso delante
    # que la sobrescribe. Sin proxy, cualquiera puede enviarla y falsear la dirección que
    # queda en la bitácora de accesos y en la pista de auditoría.
    # Zona horaria de la entidad. El almacenamiento es UTC; esto define en qué hora se
    # muestran las pantallas, los reportes y los libros de Excel. Perú es UTC-5 sin horario
    # de verano.
    ZONA_HORARIA: str = "America/Lima"

    PROXY_CONFIABLE: bool = False

    # Cuántos proxies inversos de CONFIANZA hay delante. Solo se usa cuando PROXY_CONFIABLE=true.
    # La dirección real del cliente es la que escribió el proxy más externo de confianza, es
    # decir, el elemento en esa posición contando DESDE LA DERECHA de X-Forwarded-For. Tomar el
    # elemento izquierdo —que lo pone el cliente— permitía falsear la IP y evadir el límite de
    # intentos (ver corrección de seguridad). Con un solo proxy, el valor correcto es 1.
    PROXY_SALTOS_CONFIABLES: int = 1

    # ── Redis (opcional): límite de intentos distribuido y caché de lecturas calientes ───────
    #
    # El sistema FUNCIONA SIN Redis: si no está habilitado o no responde, el límite de intentos
    # y la caché usan memoria del proceso (como antes). Habilitarlo aporta dos cosas en un
    # despliegue con varios trabajadores o varias réplicas:
    #   · un contador de intentos COMPARTIDO (el de memoria se multiplica por proceso), y
    #   · una caché de los parámetros que se leen en cada petición, para no golpear la base.
    REDIS_HABILITADO: bool = False
    REDIS_URL: str = "redis://127.0.0.1:6379/0"
    # Segundos que un parámetro leído de la base vive en caché. Un cambio en Administración
    # tarda, como mucho, este tiempo en aplicarse (la escritura además invalida la clave).
    CACHE_TTL_SEGUNDOS: int = 30

    # ── WebAuthn: anclaje del RP ID / origen (opcional pero recomendado tras un proxy) ───────
    # Si se fijan, el RP ID y el origen de las llaves de seguridad NO se deducen de cabeceras
    # que el cliente puede falsificar (Host / X-Forwarded-Host). Vacío = deducir de la petición.
    RP_ID_WEBAUTHN: str = ""
    ORIGEN_WEBAUTHN: str = ""

    # Tope de tamaño (MB) de un archivo de importación, aplicado ANTES de leerlo en memoria.
    # Evita que una carga enorme o un .xlsx en bomba de descompresión agote el worker.
    IMPORT_MAX_MB: int = 10

    # El eco de las consultas SQL se separa de DEBUG: activarlo volcaría los valores de cada
    # consulta al registro, y DEBUG se enciende por muchas otras razones.
    SQL_ECHO: bool = False

    LOGIN_MAX_POR_IP: int = 30
    LOGIN_VENTANA_SEGUNDOS: int = 300

    # Cuánto espera una escritura de SQLite cuando la base está ocupada, en milisegundos.
    # Solo aplica a SQLite: PostgreSQL resuelve la concurrencia por su cuenta.
    SQLITE_ESPERA_MS: int = 8000
    TOKEN_MINUTES: int = 480
    # Intentos fallidos consecutivos antes de bloquear la cuenta. Se cuenta por cuenta, así
    # que es distinto del límite por dirección de origen: este protege una cuenta concreta de
    # que alguien adivine su contraseña; el otro impide tantear muchas cuentas desde un sitio.
    MAX_INTENTOS_FALLIDOS: int = 3
    BLOQUEO_MINUTOS: int = 15

    # Minutos de inactividad tras los cuales la sesión se cierra sola. Cuenta desde la última
    # operación que hizo la persona: el sondeo automático de la campana de avisos no cuenta
    # como actividad, porque si contara la sesión no expiraría nunca con la pantalla abierta.
    #
    # Es independiente de TOKEN_MINUTES, que es el tope absoluto de una sesión aunque se esté
    # usando. Vence el primero de los dos.
    INACTIVIDAD_MINUTOS: int = 5
    PASSWORD_MIN_LEN: int = 10
    PASSWORD_DIAS_VIGENCIA: int = 90

    # ── Persistencia ─────────────────────────────────────────────────────────
    DATABASE_URL: str = f"sqlite:///{DATOS / 'sgr.db'}"

    # ── Notificaciones por correo (opcional) ─────────────────────────────────
    SMTP_ENABLED: bool = False
    SMTP_HOST: str = "smtp.office365.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "sgr@b89.io"
    SMTP_TLS: bool = True

    # Cómo se envían los avisos: «smtp» o «graph».
    #
    # «graph» los manda por Microsoft Graph con la MISMA aplicación de Entra ID que ya se usa
    # para el directorio: sin servidor, sin puerto, sin contraseña de buzón y sin depender de
    # que el inquilino tenga habilitada la autenticación básica de SMTP —que Microsoft trae
    # desactivada en la mayoría y retira del todo a finales de 2026—.
    #
    # Requiere un permiso más en la aplicación: Mail.Send, de tipo aplicación, con
    # consentimiento del administrador. Ver MANUAL_CORREO.md.
    CORREO_METODO: str = "smtp"

    # Bloquear la configuración de correo al archivo, dejando la pantalla en modo lectura.
    #
    # Por omisión es FALSO: lo del .env son los valores de partida y la pantalla manda en
    # cuanto alguien guarda. Poner esto en verdadero es para entidades donde la configuración
    # del servidor la administra otro equipo con su propio control de cambios, y quieren que
    # nadie la toque desde la interfaz aunque tenga permiso.
    SMTP_SOLO_ARCHIVO: bool = False

    # ── Vigilancia automática ────────────────────────────────────────────────
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_MIN: int = 60

    # ── Evidencias ───────────────────────────────────────────────────────────
    MAX_UPLOAD_MB: int = 20   # admite escaneos; ajustable en .env

    # Registro de actividad: anota toda operación de cada usuario, consultas incluidas.
    # Se puede desactivar, pero conviene no hacerlo: es el control de acceso a posteriori.
    REGISTRO_ACTIVIDAD: bool = True
    # Días que se conservan los avisos ya leídos. Los no leídos no se tocan: mientras nadie
    # los haya visto, siguen siendo información pendiente.
    RETENCION_AVISOS_DIAS: int = 90

    RETENCION_ACTIVIDAD_DIAS: int = 365
    DIR_EVIDENCIAS: Path = DATOS / "evidencias"

    # ── Directorio corporativo · Microsoft Entra ID ──────────────────────────
    #
    # Solo el SECRETO vive acá. Todo lo demás —inquilino, aplicación, grupo, rol de destino—
    # se configura desde Administración → Directorio corporativo y se guarda en la base, para
    # que cambiar el grupo no obligue a editar archivos ni a reiniciar el servicio.
    #
    # El secreto es la excepción a propósito. Es la credencial que permite leer el directorio
    # de la entidad: guardarlo en la misma base que el sistema respalda, exporta y copia a un
    # entorno de pruebas significaría que viaja en cada una de esas copias. En el .env queda
    # bajo los permisos del sistema de archivos del servidor, fuera de los respaldos de datos,
    # y una fuga de la base no lo entrega.
    ENTRA_CLIENT_SECRET: str = ""

    # Valores de partida. Si están en el .env, la pantalla arranca con ellos ya escritos; si
    # no, se configuran desde la interfaz. Lo guardado en la base tiene prioridad.
    ENTRA_TENANT_ID: str = ""
    ENTRA_CLIENT_ID: str = ""
    ENTRA_GRUPO_ID: str = ""

    # Nubes soberanas: Entra ID para gobierno de EE. UU. usa login.microsoftonline.us y
    # graph.microsoft.us. Una instalación normal no toca estos dos valores.
    ENTRA_AUTORIDAD: str = "https://login.microsoftonline.com"
    ENTRA_GRAPH: str = "https://graph.microsoft.com/v1.0"

    # Segundos de espera de cada llamada a Microsoft. Si la red corporativa sale por un proxy
    # lento, subirlo evita que una sincronización se corte a medias.
    ENTRA_ESPERA_SEGUNDOS: int = 25

    # Dirección a la que Entra devuelve el navegador tras el ingreso. Tiene que coincidir
    # EXACTAMENTE con la registrada en la aplicación del portal de Azure. Vacía significa
    # deducirla de la petición, que es lo correcto en una instalación local.
    ENTRA_REDIRECT_URI: str = ""

    # ── Primer administrador (solo en el arranque inicial) ───────────────────
    ADMIN_USUARIO: str = "admin"
    ADMIN_CLAVE: str = "B89.Sgr2026*"
    ADMIN_NOMBRE: str = "Administrador del SGR"
    ADMIN_CORREO: str = "sgr@b89.io"


    # ── Comillas tipográficas ────────────────────────────────────────────────
    #
    # TextEdit en macOS convierte las comillas rectas en curvas —«"» en «"»— sin avisar, y
    # Word y Notas hacen lo mismo. El archivo sigue siendo válido, así que el sistema arranca
    # con normalidad y las comillas quedan DENTRO del valor.
    #
    # Eso es peor que un error de arranque. Con SECRET_KEY significa que la pimienta del hash
    # no es la que la entidad cree que guardó: si más adelante alguien corrige las comillas,
    # todas las contraseñas dejan de funcionar y no hay nada que explique por qué.
    #
    # Por eso se descartan aquí, en un solo sitio, para todos los valores de texto.

    @field_validator("*", mode="before")
    @classmethod
    def _quitar_comillas_tipograficas(cls, valor: object) -> object:
        if not isinstance(valor, str):
            return valor
        limpio = valor.strip()
        for apertura, cierre in (("\u201c", "\u201d"), ("\u2018", "\u2019"),
                                 ("\u00ab", "\u00bb")):
            if limpio.startswith(apertura) and limpio.endswith(cierre) and len(limpio) > 1:
                return limpio[1:-1].strip()
        return valor


settings = Settings()
settings.DIR_EVIDENCIAS.mkdir(parents=True, exist_ok=True)
DATOS.mkdir(parents=True, exist_ok=True)
