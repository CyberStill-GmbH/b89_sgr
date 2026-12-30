"""
Prueba de la personalización de la apariencia.

Lo que más importa verificar acá no es que se puedan cambiar los colores, sino lo contrario:
que **mientras nadie los cambie, el sistema se vea exactamente igual**. La hoja de estilos de
fábrica no se reescribe; el tema solo añade encima las variables que la entidad haya
modificado, y restablecer consiste en borrar esa capa y no en recordar los valores originales.

Uso:  PYTHONPATH=. python scripts/prueba_apariencia.py
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0

# Un PNG mínimo válido, de un solo píxel
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def main() -> int:
    hoja_original = Path("app/static/css/sgr.css").read_text()

    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── Sin personalizar, la apariencia es la de fábrica ─────────────────")

        r = c.get("/api/apariencia", headers=auth)
        estado = r.json()
        verificar(
            "El sistema arranca sin ninguna personalización",
            r.status_code == 200 and estado["personalizado"] is False
            and estado["colores"] == {} and estado["tipografias"] == {},
        )
        verificar(
            "Y no devuelve los valores de fábrica como si estuvieran configurados",
            not estado["colores"],
            "un valor ausente significa «conserva su aspecto actual»",
        )

        r = c.get("/api/apariencia/tema.css")
        verificar(
            "La hoja del tema no contiene ninguna regla",
            r.status_code == 200 and ":root" not in r.text
            and "Sin personalización" in r.text,
            r.text.strip()[:62] + "…",
        )
        verificar(
            "Se sirve como hoja de estilos y sin exigir sesión, que es lo que necesita "
            "la pantalla de ingreso",
            r.headers["content-type"].startswith("text/css"),
            r.headers["content-type"],
        )

        base = c.get("/css/sgr.css")
        verificar(
            "La hoja base sigue trayendo los colores de fábrica",
            "--amarillo:   #ff5999" in base.text and "--tinta:      #0b0b0d" in base.text,
            "B89 Pink #ff5999 y tinta #0b0b0d del manual de marca",
        )
        verificar(
            "El armazón carga el tema después de la hoja base, para que solo escriba encima",
            c.get("/").text.index("/api/apariencia/tema.css")
            > c.get("/").text.index("/css/sgr.css"),
        )

        print("\n── Personalizar solo escribe lo que se cambió ───────────────────────")

        r = c.put("/api/apariencia", headers=auth,
                  json={"colores": {"acento": "#1f6feb"}})
        verificar("Se guarda un color", r.status_code == 200, r.json().get("mensaje", "")[:48])

        r = c.get("/api/apariencia/tema.css")
        verificar(
            "La hoja del tema redefine ese color y ningún otro",
            "--amarillo: #1f6feb;" in r.text
            and len(re.findall(r"^\s+--[\w-]+:", r.text, re.M)) == 1,
            r.text.strip().splitlines()[-2].strip(),
        )
        verificar(
            "La hoja base no se modificó en el disco",
            Path("app/static/css/sgr.css").read_text() == hoja_original,
            "sgr.css intacto byte a byte",
        )

        estado = c.get("/api/apariencia", headers=auth).json()
        verificar(
            "Se informa qué se cambió, y solo eso",
            estado["personalizado"] is True and list(estado["colores"]) == ["acento"],
            f"personalizado: {list(estado['colores'])}",
        )

        print("\n── Un color vacío devuelve ese elemento a su valor de fábrica ───────")

        c.put("/api/apariencia", headers=auth,
              json={"colores": {"menu": "#101820", "lienzo": "#fafafa"}})
        r = c.put("/api/apariencia", headers=auth, json={"colores": {"menu": ""}})
        estado = c.get("/api/apariencia", headers=auth).json()
        verificar(
            "Enviar un valor vacío quita esa personalización sin tocar las demás",
            "menu" not in estado["colores"] and "lienzo" in estado["colores"]
            and "acento" in estado["colores"],
            f"quedan: {sorted(estado['colores'])}",
        )

        print("\n── Tipografías ──────────────────────────────────────────────────────")

        familias = c.get("/api/apariencia", headers=auth).json()["catalogo"]["familias"]
        verificar(
            "Solo se ofrecen familias instaladas en Windows y macOS",
            all(not f["valor"].startswith("url") for f in familias)
            and any(f["tipo"] == "mono" for f in familias),
            f"{len(familias)} familias, "
            f"{sum(1 for f in familias if f['tipo'] == 'mono')} monoespaciadas",
        )

        mono = next(f for f in familias if f["tipo"] == "mono" and "Courier" in f["nombre"])
        r = c.put("/api/apariencia", headers=auth,
                  json={"tipografias": {"cifra": mono["valor"]}})
        verificar("Se guarda una tipografía", r.status_code == 200)
        verificar(
            "Y aparece en la hoja del tema",
            "--cifra:" in c.get("/api/apariencia/tema.css").text,
        )

        r = c.put("/api/apariencia", headers=auth,
                  json={"tipografias": {"cuerpo": "Arial; } body { display:none"}})
        verificar(
            "Una tipografía con caracteres que cierran la regla se rechaza",
            r.status_code == 422 and "hoja de estilos" in str(r.json()["error"]),
            "no se puede inyectar CSS por el nombre de la familia",
        )
        verificar(
            "Y la hoja del tema sigue sin esa inyección",
            "display:none" not in c.get("/api/apariencia/tema.css").text,
        )

        print("\n── Validación de los colores ────────────────────────────────────────")

        for valor, motivo in (("azul", "un nombre en vez de un hexadecimal"),
                              ("#12345", "un hexadecimal incompleto"),
                              ("#ff0000; }", "un intento de cerrar la regla")):
            r = c.put("/api/apariencia", headers=auth, json={"colores": {"acento": valor}})
            verificar(f"Se rechaza {motivo}", r.status_code == 422, f"«{valor}»")

        r = c.put("/api/apariencia", headers=auth,
                  json={"colores": {"inventado": "#ffffff"}})
        verificar("Se rechaza un elemento que no es personalizable", r.status_code == 422)

        print("\n── Aviso de contraste, sin bloquear ────────────────────────────────")

        r = c.post("/api/apariencia/previsualizar", headers=auth,
                   json={"colores": {"acento": "#fffde0", "texto_acento": "#fdfdfd"}})
        revision = r.json()
        verificar(
            "Una combinación ilegible se advierte con su medida de contraste",
            revision["valida"] is True and revision["advertencias"],
            revision["advertencias"][0]["mensaje"][:70] + "…",
        )
        r = c.put("/api/apariencia", headers=auth,
                  json={"colores": {"acento": "#fffde0", "texto_acento": "#fdfdfd"}})
        verificar(
            "Pero no se bloquea: la identidad la decide la entidad",
            r.status_code == 200 and r.json()["advertencias"],
            f"{len(r.json()['advertencias'])} advertencia(s) al guardar",
        )

        r = c.post("/api/apariencia/previsualizar", headers=auth,
                   json={"colores": {"acento": "#ff5999", "texto_acento": "#0b0b0d"}})
        verificar(
            "Y la combinación de fábrica no genera ninguna advertencia",
            not r.json()["advertencias"],
            "rosa B89 con tinta encima: contraste 6.6",
        )

        print("\n── Logotipo ─────────────────────────────────────────────────────────")

        r = c.get("/api/apariencia/logo")
        verificar(
            "Sin carga de la entidad, la ruta sirve la marca institucional de fábrica",
            r.status_code == 200 and r.headers["content-type"] == "image/png",
            "restablecer devuelve la marca de B89, no un membrete sin logotipo",
        )
        verificar(
            "Y ese logotipo de fábrica no cuenta como personalización",
            c.get("/api/apariencia", headers=auth).json()["logo"]["de_fabrica"] is True,
        )

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("marca.png", io.BytesIO(PNG), "image/png")})
        verificar("Se carga un logotipo PNG", r.status_code == 200, r.json().get("mensaje", ""))
        r = c.get("/api/apariencia/logo")
        verificar(
            "Y se sirve como imagen, sin exigir sesión",
            r.status_code == 200 and r.headers["content-type"] == "image/png",
        )

        catalogo = c.get("/api/apariencia", headers=auth).json()["catalogo"]
        verificar(
            "Solo se admiten formatos con canal de transparencia y sin código ejecutable",
            sorted(catalogo["formatos_logo"]) == [".png", ".webp"],
            ", ".join(catalogo["formatos_logo"]),
        )

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("virus.exe", io.BytesIO(b"MZ" + b"\x00" * 200),
                                      "application/octet-stream")})
        verificar("Un ejecutable disfrazado se rechaza", r.status_code == 422)

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("falso.png", io.BytesIO(b"no soy una imagen" * 20),
                                      "image/png")})
        verificar(
            "Un archivo con extensión de imagen pero otro contenido se rechaza",
            r.status_code == 422 and "no corresponde a un PNG" in str(r.json()["error"]),
            "se comprueba la firma del archivo",
        )

        # El SVG ya no se filtra: se rechaza el formato entero. Filtrar «<script» dejaba
        # pasar onload=, onerror= y javascript: en los atributos, que es una carrera que no
        # conviene correr en un archivo que se muestra en todas las pantallas.
        for carga, descripcion in (
            (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
             "con script"),
            (b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
             "con onload"),
            (b'<svg xmlns="http://www.w3.org/2000/svg"><image href="javascript:alert(1)"/></svg>',
             "con javascript: en un atributo"),
        ):
            r = c.post("/api/apariencia/logo", headers=auth,
                       files={"archivo": ("logo.svg", io.BytesIO(carga), "image/svg+xml")})
            verificar(
                f"Un SVG {descripcion} se rechaza",
                r.status_code == 422,
                "no se filtra el contenido: se descarta el formato",
            )
        verificar(
            "Y el rechazo del SVG explica por qué, no solo que no se admite",
            "código ejecutable" in str(r.json()["error"]["detalles"]),
            str(r.json()["error"]["detalles"][0])[:64] + "…",
        )

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("marca.jpg", io.BytesIO(
                       b"\xff\xd8\xff\xe0" + b"\x00" * 200), "image/jpeg")})
        verificar(
            "Un JPG se rechaza porque no tiene transparencia",
            r.status_code == 422 and "transparencia" in str(r.json()["error"]["detalles"]),
            "sobre el membrete oscuro quedaría en un rectángulo blanco",
        )
        verificar(
            "Y el rechazo indica cómo resolverlo",
            "convertirlo a PNG" in str(r.json()["error"]["detalles"]),
        )

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("audio.webp", io.BytesIO(
                       b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 100), "image/webp")})
        verificar(
            "Un contenedor RIFF que no es WEBP se rechaza",
            r.status_code == 422 and "no es un WEBP" in str(r.json()["error"]),
            "no basta con que empiece como RIFF",
        )

        r = c.post("/api/apariencia/logo", headers=auth,
                   files={"archivo": ("grande.png", io.BytesIO(PNG + b"\x00" * 600_000),
                                      "image/png")})
        verificar("Un logotipo desmedido se rechaza", r.status_code == 413)

        print("\n── Restablecer borra, no reescribe ─────────────────────────────────")

        r = c.post("/api/apariencia/restablecer", headers=auth, json={})
        verificar("Se restablece la apariencia", r.status_code == 200)

        estado = c.get("/api/apariencia", headers=auth).json()
        verificar(
            "No queda ninguna personalización ni logotipo",
            estado["personalizado"] is False and estado["colores"] == {}
            and estado["logo"]["presente"] is False,
        )
        r = c.get("/api/apariencia/tema.css")
        verificar(
            "La hoja del tema vuelve a estar sin reglas, no con los valores originales escritos",
            ":root" not in r.text,
            "el sistema los vuelve a leer de sgr.css",
        )
        verificar(
            "Y la hoja base nunca se tocó en todo el proceso",
            Path("app/static/css/sgr.css").read_text() == hoja_original,
        )

        print("\n── Permisos y constancia ───────────────────────────────────────────")

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        CLAVE = "Trebol#Marino47x"
        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.tema", "nombre": "Usuario de consulta", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        if creado.status_code == 201:
            token = c.post("/api/auth/ingresar",
                           json={"usuario": "consulta.tema", "clave": CLAVE}).json()
            lector = {"Authorization": f"Bearer {token['token']}"}
            verificar(
                "Un perfil de consulta ve la pantalla",
                c.get("/api/apariencia", headers=lector).status_code == 200,
            )
            verificar(
                "Pero no puede cambiar la apariencia",
                c.put("/api/apariencia", headers=lector,
                      json={"colores": {"acento": "#000000"}}).status_code == 403,
            )
        else:
            verificar("Un perfil de consulta ve la pantalla", False)
            verificar("Pero no puede cambiar la apariencia", False)

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "apariencia"}).json()["filas"]
        verificar(
            "Cada cambio de apariencia queda asentado con lo que se modificó",
            len(asientos) >= 4
            and any("Elementos modificados" in (a["descripcion"] or "") for a in asientos),
            asientos[0]["descripcion"][:66] + "…" if asientos else "",
        )

        print("\n── Ningún documento de identidad viaja en el paquete ────────────────")

        verificar(
            "No hay documentos de identidad corporativa en el paquete",
            not Path("documentos").exists(),
            "carpeta documentos/ retirada",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de apariencia pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
