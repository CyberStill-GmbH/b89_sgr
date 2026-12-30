"""
Diagnóstico de la conexión con Entra ID.

Existe porque «no estás en el grupo autorizado» es un mensaje que puede significar cinco cosas
distintas, y desde la pantalla de ingreso no hay forma de saber cuál. Esto habla con Azure con
la misma configuración que usa el sistema y **imprime lo que ve**, sin interpretarlo: qué
permisos trae el testigo, qué grupo está leyendo de verdad, quién está dentro y con qué
identificador.

No escribe nada. Ni en la base, ni en Azure. Se puede ejecutar en producción sin consecuencias.

Uso:

    PYTHONPATH=. python scripts/diagnostico_entra.py
    PYTHONPATH=. python scripts/diagnostico_entra.py ana.torres@b89.io

Con un correo detrás, además comprueba a esa persona por las dos vías que usa el ingreso y
compara los resultados, que es donde aparecen las discrepancias.
"""
from __future__ import annotations

import sys

from app.core.config import settings
from app.core.database import SessionLocal, init_db
from app.modules.directorio import graph, service as svc
from app.modules.directorio.graph import ErrorDirectorio


def titulo(texto: str) -> None:
    print(f"\n  {texto}")
    print("  " + "─" * 70)


def dato(etiqueta: str, valor: object) -> None:
    print(f"    {etiqueta:.<34} {valor}")


def main() -> int:
    buscada = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()

    print()
    print("  DIAGNÓSTICO DEL DIRECTORIO CORPORATIVO — Microsoft Entra ID")
    print("  " + "═" * 70)

    # Se asegura el esquema antes de leer: si alguien ejecuta esto sobre una instalación
    # recién descomprimida, la tabla de configuración todavía no existe y el fallo sería un
    # rastro de SQLAlchemy en lugar de un diagnóstico.
    init_db()
    db = SessionLocal()
    try:
        cfg = svc.configuracion(db)
    finally:
        db.close()

    # ── 1 · Qué está configurado ─────────────────────────────────────────────
    titulo("1 · Configuración que está usando el sistema")
    dato("Inquilino (tenant)", cfg["tenant_id"] or "◄ VACÍO")
    dato("Aplicación (client)", cfg["client_id"] or "◄ VACÍO")
    dato("Grupo configurado", cfg["grupo_id"] or "◄ VACÍO")
    dato("Nombre guardado del grupo", cfg["grupo_nombre"] or "(sin guardar)")
    dato("Secreto en el .env", "sí" if cfg["client_secret"] else "◄ NO ESTÁ")
    dato("Autoridad", cfg["autoridad"])
    dato("Graph", cfg["graph"])

    if not all([cfg["tenant_id"], cfg["client_id"], cfg["grupo_id"], cfg["client_secret"]]):
        print("\n    Falta configuración. No se puede seguir.")
        return 1

    # ── 2 · Qué permisos trae el testigo ─────────────────────────────────────
    titulo("2 · Permisos que Entra pone DENTRO del testigo")
    print("    Esto es lo que Entra aplica de verdad, más allá de lo que muestre el portal.")
    print()
    graph.limpiar_cache()
    try:
        permisos = graph.permisos_del_testigo(cfg)
    except ErrorDirectorio as exc:
        print(f"    ✗ No se pudo obtener un testigo: {exc.mensaje}")
        for d in exc.detalles:
            print(f"      · {d}")
        return 1

    if not permisos:
        print("    ✗ El testigo NO trae ningún permiso de aplicación.")
        print("      El consentimiento no ha llegado, o los permisos son «Delegada» en vez")
        print("      de «Aplicación».")
    else:
        for p in permisos:
            print(f"    · {p}")
    faltan = [p for p in graph.PERMISOS_REQUERIDOS if p not in permisos]
    if faltan:
        print(f"\n    ✗ Falta, del tipo APLICACIÓN: {', '.join(faltan)}")

    # ── 3 · Qué grupo se está leyendo ────────────────────────────────────────
    titulo("3 · El grupo que el sistema está leyendo")
    try:
        g = graph.grupo(cfg, cfg["grupo_id"])
    except ErrorDirectorio as exc:
        print(f"    ✗ {exc.mensaje}")
        for d in exc.detalles:
            print(f"      · {d}")
        print("\n    Si el error es 404, el identificador configurado no corresponde a ningún")
        print("    grupo de este inquilino. Es la causa más frecuente.")
        return 1

    visibilidad = str(g.get("visibility") or "—")
    dato("Nombre", g.get("displayName"))
    dato("Identificador", g.get("id"))
    dato("Descripción", g.get("description") or "—")
    dato("Visibilidad", visibilidad)

    if visibilidad.lower() == "hiddenmembership":
        print("\n    ATENCIÓN: pertenencia OCULTA. Microsoft omite este grupo al comprobar la")
        print("    pertenencia de una persona, sin devolver error. Hace falta el permiso de")
        print("    aplicación Member.Read.Hidden, o cambiar la visibilidad a Private.")

    if cfg["grupo_nombre"] and cfg["grupo_nombre"] != g.get("displayName"):
        print(f"\n    OJO: el nombre guardado era «{cfg['grupo_nombre']}» pero el grupo que")
        print(f"    responde se llama «{g.get('displayName')}». El identificador cambió de")
        print("    grupo en algún momento.")

    # ── 4 · Quién está dentro ────────────────────────────────────────────────
    titulo("4 · Miembros del grupo, según Graph")
    try:
        personas = graph.miembros_del_grupo(cfg, cfg["grupo_id"])
    except ErrorDirectorio as exc:
        print(f"    ✗ {exc.mensaje}")
        for d in exc.detalles:
            print(f"      · {d}")
        return 1

    print(f"    {len(personas)} persona(s) en el grupo (incluidos los subgrupos).\n")
    if not personas:
        print("    ✗ El grupo NO tiene miembros. Con un grupo vacío nadie puede entrar por")
        print("      Microsoft. Casi siempre significa que el identificador es de otro grupo.")
    for p in personas[:40]:
        marca = " " if p.get("accountEnabled") is not False else "✗"
        print(f"    {marca} {(p.get('userPrincipalName') or '—'):<42} {p.get('id')}")
    if len(personas) > 40:
        print(f"    … y {len(personas) - 40} más.")

    # ── 5 · Una persona concreta ─────────────────────────────────────────────
    if not buscada:
        print()
        print("  " + "═" * 70)
        print("  Para comprobar a una persona, vuelve a ejecutar con su correo detrás:")
        print("      PYTHONPATH=. python scripts/diagnostico_entra.py persona@dominio.com")
        print()
        return 0

    titulo(f"5 · La cuenta «{buscada}»")

    def coincide(p: dict) -> bool:
        campos = [
            (p.get("userPrincipalName") or "").lower(),
            (p.get("mail") or "").lower(),
        ]
        return buscada in campos or any(c.split("@")[0] == buscada for c in campos if c)

    encontrada = next((p for p in personas if coincide(p)), None)

    if encontrada is None:
        print("    ✗ NO aparece en la lista de miembros del grupo de arriba.")
        print()
        print("    Si estás seguro de que esa persona está en el grupo dentro del portal,")
        print("    entonces el grupo que el sistema lee (punto 3) no es el mismo que estás")
        print("    mirando en Azure. Compara el identificador.")
        return 0

    oid = encontrada.get("id") or ""
    print("    ✓ SÍ aparece en la lista de miembros.")
    dato("Nombre", encontrada.get("displayName"))
    dato("UPN", encontrada.get("userPrincipalName"))
    dato("Identificador de objeto (oid)", oid)
    dato("Habilitada en Entra ID", "sí" if encontrada.get("accountEnabled") is not False else "NO")
    dato("Usuario que tendría en el SGR", svc.nombre_de_usuario(encontrada))

    # La segunda vía: la misma consulta que hace el ingreso.
    titulo("6 · Las dos vías que usa el ingreso, comparadas")
    print("    El ingreso pregunta primero por «checkMemberGroups». Si dice que no, contrasta")
    print("    con la lista de miembros. Cuando las dos discrepan, el motivo casi siempre es")
    print("    la pertenencia oculta.")
    print()
    try:
        respuesta = graph._reintentando(cfg, lambda testigo: graph._pedir(
            f"{cfg['graph'].rstrip('/')}/users/{oid}/checkMemberGroups",
            metodo="POST",
            cabeceras={"Authorization": f"Bearer {testigo}"},
            json_cuerpo={"groupIds": [cfg["grupo_id"]]},
            espera=cfg["espera"],
        ))
        devueltos = respuesta.get("value") or []
        dato("checkMemberGroups", "SÍ está" if cfg["grupo_id"] in devueltos else "dice que NO")
        if devueltos and cfg["grupo_id"] not in devueltos:
            dato("  (devolvió en cambio)", ", ".join(devueltos))
    except ErrorDirectorio as exc:
        dato("checkMemberGroups", f"ERROR: {exc.mensaje}")

    dato("Lista de miembros", "SÍ está")

    veredicto = graph.pertenece_al_grupo(cfg, oid, cfg["grupo_id"])
    print()
    dato("VEREDICTO DEL SISTEMA", "ENTRA" if veredicto else "◄ RECHAZA")

    if not veredicto:
        print()
        print("    El sistema la rechaza pese a estar en la lista. Esto no debería ocurrir:")
        print("    manda esta salida completa para revisarlo.")

    print()
    print("  " + "═" * 70)
    print()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
