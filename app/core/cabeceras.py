"""
Cabeceras de seguridad de las respuestas.

Son instrucciones al navegador sobre qué le está permitido hacer con la página. Ninguna
sustituye una validación del servidor, pero cada una cierra una vía de ataque que no depende
del código de la aplicación, y por eso conviene tenerlas incluso en un sistema local.

La política de contenido es la más valiosa de las cuatro: acota de dónde puede cargarse y
ejecutarse código, así que si en alguna pantalla se colara una inyección de HTML, el
navegador se negaría a ejecutar el script igualmente.
"""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

# Los scripts son archivos propios: no hace falta admitir código incrustado, que es
# justamente lo que aprovecharía una inyección. Los estilos sí se admiten incrustados
# porque la interfaz usa atributos «style» en línea.
POLITICA_CONTENIDO = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))

CABECERAS = {
    # El navegador no debe adivinar el tipo de contenido: un archivo adjunto declarado
    # como texto no puede terminar ejecutándose como script.
    "X-Content-Type-Options": "nosniff",
    # La interfaz no se puede incrustar en otro sitio, lo que impide superponerle
    # elementos invisibles para capturar pulsaciones.
    "X-Frame-Options": "DENY",
    # No se filtra la dirección interna al navegar hacia afuera.
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": POLITICA_CONTENIDO,
    # Sin funciones del navegador que el sistema no necesita.
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    # Aislamiento de ventana y de recurso entre orígenes: una página de otro sitio no comparte
    # contexto de navegación con la interfaz ni puede embeber sus respuestas.
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    # Sin políticas de dominio cruzado heredadas (Flash/Acrobat): nada que un cliente antiguo
    # pudiera interpretar como permiso para cargar datos entre dominios.
    "X-Permitted-Cross-Domain-Policies": "none",
}


class CabecerasDeSeguridad(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        respuesta = await call_next(request)
        for cabecera, valor in CABECERAS.items():
            respuesta.headers.setdefault(cabecera, valor)
        # HSTS solo tiene sentido sobre HTTPS (sobre HTTP el navegador la ignora). Se envía
        # cuando la petición llegó cifrada, directamente o a través de un proxy de confianza.
        from app.core.config import settings
        es_https = request.url.scheme == "https" or (
            settings.PROXY_CONFIABLE
            and request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"
        )
        if es_https:
            respuesta.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return respuesta
