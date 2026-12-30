"""
Matriz de accesos y permisos temporales.

Dos instrumentos que se complementan, y conviene tener claro qué responde cada uno.

**La matriz** dice qué perfil de acceso *corresponde* a cada cargo en cada aplicativo. Es una
declaración de lo esperado, aprobada, que se revisa periódicamente. Sus filas son cargos y no
personas: describe la posición, no a quien la ocupa. Si fueran personas, cambiaría con cada
contratación y dejaría de servir como referencia contra la cual comparar.

**Los permisos temporales** registran las excepciones: una suplencia por vacaciones, un acceso
para una migración, un proveedor durante una implantación. Son accesos que se conceden fuera de
lo que la matriz establece y que **hay que retirar**. Sin este registro se conceden por correo y
nadie los revoca, que es una de las observaciones más repetidas en una revisión de accesos.

## Tres decisiones

**El perfil es un catálogo editable, no texto libre ni una lista fija.** Cada aplicativo nombra
sus perfiles a su manera —«Administrador», «Supervisor», «Consulta CTS»— así que una lista
cerrada en el código no sirve. Pero con texto libre en cada celda, «Admin», «admin» y
«ADMINISTRADOR» serían tres perfiles distintos y ningún reporte podría agrupar por nivel de
privilegio. El catálogo se amplía desde la pantalla, incluso al vuelo mientras se llena la
matriz.

**La ausencia de celda significa «sin acceso».** No se guarda una fila vacía por cada
combinación: con cuarenta cargos y treinta aplicativos serían mil doscientas filas de las que la
mayoría no dirían nada.

**El vencimiento de un permiso lo detecta el motor de avisos que ya existe.** Se añade una regla
más, junto a las de planes e indicadores, en lugar de construir un vigilante paralelo.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import (
    AccesoMatriz, Aplicativo, Area, Cargo, PantallaAplicativo, PerfilAcceso, PerfilPantalla,
    PermisoTemporal, Usuario,
)

ESTADOS_PERMISO = ("Vigente", "Revocado", "Vencido")

# Perfiles con que arranca el catálogo. Son los más habituales; la entidad añade los suyos.
PERFILES_INICIALES: tuple[tuple[str, bool, int, str], ...] = (
    ("Administrador", True, 10,
     "Control total del aplicativo, incluida la gestión de otros usuarios."),
    ("Supervisor", True, 20,
     "Aprueba o autoriza operaciones de otros usuarios."),
    ("Usuario", False, 30,
     "Registra y modifica información en el ámbito de su función."),
    ("Consulta", False, 40,
     "Solo lectura."),
    ("Sin acceso", False, 90,
     "Se documenta expresamente que el cargo no debe tener acceso. Distinto de dejar la celda "
     "vacía: acá alguien lo decidió."),
)


def sembrar_perfiles(db: Session) -> int:
    """Crea los perfiles iniciales que falten. Idempotente."""
    existentes = {n for (n,) in db.execute(select(PerfilAcceso.nombre)).all()}
    creados = 0
    for nombre, privilegiado, orden, descripcion in PERFILES_INICIALES:
        if nombre in existentes:
            continue
        db.add(PerfilAcceso(
            nombre=nombre, privilegiado=privilegiado, orden=orden, descripcion=descripcion,
        ))
        creados += 1
    if creados:
        db.flush()
    return creados


# ─────────────────────────────────────────────────────────────────────────────
# Catálogos: cargos, aplicativos, perfiles
# ─────────────────────────────────────────────────────────────────────────────


def _sin_duplicar(db: Session, modelo, nombre: str, excluir: int | None = None) -> None:
    consulta = select(modelo).where(func.lower(modelo.nombre) == nombre.strip().lower())
    if excluir:
        consulta = consulta.where(modelo.id != excluir)
    if db.execute(consulta).scalar_one_or_none():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ya existe «{nombre.strip()}». Los nombres no distinguen mayúsculas.",
        )


def crear_cargo(db: Session, nombre: str, area_id: int | None = None,
                descripcion: str | None = None) -> Cargo:
    _sin_duplicar(db, Cargo, nombre)
    if area_id and db.get(Area, area_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El área indicada no existe.")
    cargo = Cargo(nombre=nombre.strip(), area_id=area_id, descripcion=descripcion)
    db.add(cargo)
    db.flush()
    return cargo


def crear_aplicativo(db: Session, nombre: str, **campos) -> Aplicativo:
    _sin_duplicar(db, Aplicativo, nombre)
    aplicativo = Aplicativo(nombre=nombre.strip(), **campos)
    db.add(aplicativo)
    db.flush()
    return aplicativo


def crear_perfil(db: Session, nombre: str, privilegiado: bool = False,
                 descripcion: str | None = None, orden: int = 50) -> PerfilAcceso:
    _sin_duplicar(db, PerfilAcceso, nombre)
    perfil = PerfilAcceso(
        nombre=nombre.strip(), privilegiado=privilegiado, descripcion=descripcion, orden=orden,
    )
    db.add(perfil)
    db.flush()
    return perfil


def editar_cargo(db: Session, cargo: Cargo, cambios: dict) -> Cargo:
    """
    Cambia el nombre, el área o la descripción de un cargo.

    Que se pueda renombrar es imprescindible: recursos humanos cambia la denominación de los
    puestos —«Analista de Créditos» pasa a «Ejecutivo de Negocios»— y sin poder editarlo habría
    que crear el cargo nuevo, rehacer su fila de la matriz y perder el histórico de lo aprobado.
    El identificador no cambia, así que la matriz y los permisos siguen apuntando al mismo cargo.
    """
    if "nombre" in cambios and cambios["nombre"]:
        _sin_duplicar(db, Cargo, cambios["nombre"], excluir=cargo.id)
        cargo.nombre = cambios["nombre"].strip()
    if "area_id" in cambios:
        if cambios["area_id"] and db.get(Area, cambios["area_id"]) is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "El área indicada no existe."
            )
        cargo.area_id = cambios["area_id"]
    if "descripcion" in cambios:
        cargo.descripcion = cambios["descripcion"]
    if "activo" in cambios and cambios["activo"] is not None:
        cargo.activo = bool(cambios["activo"])
    db.add(cargo)
    db.flush()
    return cargo


def editar_aplicativo(db: Session, aplicativo: Aplicativo, cambios: dict) -> Aplicativo:
    """Cambia los datos de un aplicativo. Los sistemas también se renombran."""
    if "nombre" in cambios and cambios["nombre"]:
        _sin_duplicar(db, Aplicativo, cambios["nombre"], excluir=aplicativo.id)
        aplicativo.nombre = cambios["nombre"].strip()
    for campo in ("descripcion", "responsable", "activo_informacion_id"):
        if campo in cambios:
            setattr(aplicativo, campo, cambios[campo])
    for campo in ("critico", "activo"):
        if campo in cambios and cambios[campo] is not None:
            setattr(aplicativo, campo, bool(cambios[campo]))
    db.add(aplicativo)
    db.flush()
    return aplicativo


def dependencias_de(db: Session, que: str, identificador: int) -> list[str]:
    """
    Qué cuelga de un cargo o de un aplicativo, en lenguaje legible.

    Se consulta antes de borrar: un cargo con accesos declarados o con permisos concedidos no es
    un error de tecleo, y borrarlo se llevaría por delante lo aprobado. En ese caso lo que
    corresponde es desactivarlo, que lo saca de la matriz sin perder la historia.
    """
    encontradas: list[str] = []
    if que == "cargo":
        celdas = db.execute(
            select(func.count(AccesoMatriz.id)).where(AccesoMatriz.cargo_id == identificador)
        ).scalar_one()
        permisos = db.execute(
            select(func.count(PermisoTemporal.id))
            .where(PermisoTemporal.cargo_id == identificador)
        ).scalar_one()
        if celdas:
            encontradas.append(f"{celdas} acceso(s) declarado(s) en la matriz")
        if permisos:
            encontradas.append(f"{permisos} permiso(s) temporal(es)")
    elif que == "aplicativo":
        celdas = db.execute(
            select(func.count(AccesoMatriz.id))
            .where(AccesoMatriz.aplicativo_id == identificador)
        ).scalar_one()
        permisos = db.execute(
            select(func.count(PermisoTemporal.id))
            .where(PermisoTemporal.aplicativo_id == identificador)
        ).scalar_one()
        if celdas:
            encontradas.append(f"{celdas} acceso(s) declarado(s) en la matriz")
        if permisos:
            encontradas.append(f"{permisos} permiso(s) temporal(es)")
    return encontradas


def eliminar_catalogo(db: Session, objeto, que: str) -> None:
    """
    Borra un cargo o un aplicativo, solo si nada depende de él.

    Es para el error de tecleo. Si ya tiene accesos declarados o permisos concedidos, borrarlo se
    llevaría lo aprobado: en ese caso hay que desactivarlo, que lo saca de la matriz vigente y
    conserva el histórico.
    """
    colgando = dependencias_de(db, que, objeto.id)
    if colgando:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"«{objeto.nombre}» no se puede eliminar porque hay información que "
                         "depende de él.",
                "detalles": [
                    "Tiene: " + ", ".join(colgando) + ".",
                    "Eliminar existe para corregir un error de tecleo. Si ya tiene accesos "
                    "declarados, desactívalo en lugar de borrarlo: sale de la matriz vigente y "
                    "el histórico se conserva.",
                ],
            },
        )
    db.delete(objeto)
    db.flush()


# ─────────────────────────────────────────────────────────────────────────────
# La matriz
# ─────────────────────────────────────────────────────────────────────────────


def asignar(
    db: Session, cargo_id: int, aplicativo_id: int, perfil_id: int,
    observacion: str | None = None, aprobado_por: str | None = None,
    fecha_aprobacion: date | None = None,
) -> AccesoMatriz:
    """
    Fija el perfil de un cargo en un aplicativo. Si ya había uno, lo reemplaza.

    Reemplazar en lugar de rechazar es lo que hace usable una matriz: se llena y se corrige
    celda por celda, y exigir borrar antes de cambiar convertiría cada corrección en dos pasos.
    """
    for modelo, identificador, etiqueta in (
        (Cargo, cargo_id, "cargo"),
        (Aplicativo, aplicativo_id, "aplicativo"),
        (PerfilAcceso, perfil_id, "perfil de acceso"),
    ):
        if db.get(modelo, identificador) is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, f"El {etiqueta} indicado no existe."
            )

    celda = db.execute(
        select(AccesoMatriz).where(
            AccesoMatriz.cargo_id == cargo_id,
            AccesoMatriz.aplicativo_id == aplicativo_id,
        )
    ).scalar_one_or_none()

    if celda is None:
        celda = AccesoMatriz(cargo_id=cargo_id, aplicativo_id=aplicativo_id)
        db.add(celda)

    celda.perfil_id = perfil_id
    if observacion is not None:
        celda.observacion = observacion
    if aprobado_por is not None:
        celda.aprobado_por = aprobado_por
    if fecha_aprobacion is not None:
        celda.fecha_aprobacion = fecha_aprobacion
    db.flush()
    return celda


def quitar(db: Session, cargo_id: int, aplicativo_id: int) -> bool:
    """
    Borra la celda, con lo que el cargo queda «sin acceso» a ese aplicativo.

    Es distinto de asignar el perfil «Sin acceso»: borrar la celda significa que nadie se
    pronunció; el perfil «Sin acceso» significa que alguien decidió que no debe tenerlo. La
    diferencia importa en una revisión, porque la primera es un hueco y la segunda una decisión.
    """
    celda = db.execute(
        select(AccesoMatriz).where(
            AccesoMatriz.cargo_id == cargo_id,
            AccesoMatriz.aplicativo_id == aplicativo_id,
        )
    ).scalar_one_or_none()
    if celda is None:
        return False
    db.delete(celda)
    db.flush()
    return True


# El aplicativo que representa a este propio sistema dentro de la matriz.
NOMBRE_SGR = "SGR — Sistema de Gestión de Riesgos"


def sincronizar_sgr(db: Session) -> dict:
    """
    Rellena la columna del propio SGR a partir de quién tiene qué perfil aquí dentro.

    ## Por qué

    La matriz declara qué perfil corresponde a cada cargo en cada aplicativo, y uno de esos
    aplicativos es este sistema. Ese dato ya lo tiene el SGR: sabe qué cuentas existen, qué
    cargo tiene cada una y qué perfil se le asignó.

    Mantenerlo a mano significa copiarlo, y una copia de un dato que el sistema ya conoce se
    desactualiza el primer día que alguien cambia un perfil sin acordarse de la matriz. Ese
    desfase es justo lo que una revisión de accesos busca encontrar, y encontrarlo en la
    herramienta que debía prevenirlo es el peor sitio.

    ## Cómo

    Por cada cargo se miran las cuentas activas que lo tienen y se toma **el perfil más alto**
    de entre las suyas: si en un cargo hay alguien con Administrador, la matriz debe declarar
    que ese cargo puede llegar a Administrador. Declarar el más bajo escondería la atribución
    mayor, que es la que importa en una revisión.

    Los cargos sin ninguna cuenta quedan sin acceso: nadie con ese cargo entra al sistema.
    """

    aplicativo = db.execute(
        select(Aplicativo).where(Aplicativo.nombre == NOMBRE_SGR)
    ).scalar_one_or_none()
    if aplicativo is None:
        aplicativo = Aplicativo(
            nombre=NOMBRE_SGR,
            descripcion="Este mismo sistema. Su columna la mantiene el SGR: refleja los "
                        "perfiles realmente asignados, no una declaración escrita a mano.",
            critico=True,
        )
        db.add(aplicativo)
        db.flush()

    # El orden de mayor a menor atribución. Un perfil que no esté acá se considera el más bajo:
    # es preferible subestimar un perfil desconocido a declararlo por encima de lo que es.
    JERARQUIA = ["Administrador", "Gestor de Riesgos", "Auditoría Interna",
                 "Responsable de Proceso", "Alta Dirección", "Consulta"]

    def altura(nombre: str) -> int:
        return JERARQUIA.index(nombre) if nombre in JERARQUIA else len(JERARQUIA)

    cargos = db.execute(select(Cargo).where(Cargo.activo == True)).scalars().all()
    cuentas = db.execute(
        select(Usuario).where(Usuario.activo == True)
    ).scalars().unique().all()

    puestos, retirados, sin_perfil = 0, 0, []

    for cargo in cargos:
        suyas = [
            u for u in cuentas
            if (u.cargo or "").strip().casefold() == cargo.nombre.strip().casefold()
        ]
        nombres = [r.nombre for u in suyas for r in (u.roles or [])]

        if not nombres:
            if quitar(db, cargo.id, aplicativo.id):
                retirados += 1
            continue

        mayor = min(nombres, key=altura)
        perfil = db.execute(
            select(PerfilAcceso).where(func.lower(PerfilAcceso.nombre) == mayor.lower())
        ).scalar_one_or_none()

        if perfil is None:
            # Se crea el perfil con el nombre del rol del SGR. Mapearlo a uno de los genéricos
            # —«Gestor de Riesgos» → «Supervisor»— obligaría a mantener una tabla de
            # equivalencias y haría que la matriz dijera algo distinto de lo que el sistema
            # concede de verdad.
            perfil = PerfilAcceso(
                nombre=mayor,
                descripcion=f"Perfil del SGR. Lo concede el propio sistema a las cuentas con "
                            f"el rol «{mayor}».",
            )
            db.add(perfil)
            db.flush()
            sin_perfil.append(mayor)

        asignar(
            db,
            cargo_id=cargo.id,
            aplicativo_id=aplicativo.id,
            perfil_id=perfil.id,
            observacion=f"Derivado del SGR: {len(suyas)} cuenta(s) con este cargo.",
        )
        puestos += 1

    db.commit()
    return {
        "aplicativo": aplicativo.nombre,
        "cargos_con_acceso": puestos,
        "cargos_sin_cuentas": retirados,
        "perfiles_creados": sorted(set(sin_perfil)),
    }


def matriz(db: Session, incluir_inactivos: bool = False) -> dict:
    """
    La matriz completa: cargos como filas, aplicativos como columnas.

    Se devuelve la rejilla armada y no una lista de celdas, para que la pantalla no tenga que
    reconstruirla: con cuarenta cargos y treinta aplicativos, hacerlo en el navegador significa
    mil doscientas búsquedas por cada redibujado.
    """
    filtro_cargo = select(Cargo).order_by(Cargo.nombre)
    filtro_app = select(Aplicativo).order_by(Aplicativo.nombre)
    if not incluir_inactivos:
        filtro_cargo = filtro_cargo.where(Cargo.activo == True)
        filtro_app = filtro_app.where(Aplicativo.activo == True)

    cargos = list(db.execute(filtro_cargo).scalars().all())
    aplicativos = list(db.execute(filtro_app).scalars().all())
    perfiles = list(db.execute(
        select(PerfilAcceso).order_by(PerfilAcceso.orden, PerfilAcceso.nombre)
    ).scalars().all())

    celdas = {
        (c.cargo_id, c.aplicativo_id): c
        for c in db.execute(select(AccesoMatriz)).scalars().all()
    }
    por_perfil = {p.id: p for p in perfiles}

    filas = []
    for cargo in cargos:
        columnas = []
        for aplicativo in aplicativos:
            celda = celdas.get((cargo.id, aplicativo.id))
            perfil = por_perfil.get(celda.perfil_id) if celda else None
            columnas.append({
                # El identificador de la celda hace falta para adjuntarle el sustento: sin él, la
                # pantalla pedía la evidencia a «/api/evidencias/acceso_matriz/undefined» y el
                # servidor respondía que revisara los datos enviados, sin más pista.
                "id": celda.id if celda else None,
                "aplicativo_id": aplicativo.id,
                "perfil_id": perfil.id if perfil else None,
                "perfil": perfil.nombre if perfil else None,
                "privilegiado": bool(perfil and perfil.privilegiado),
                "observacion": celda.observacion if celda else None,
                "aprobado_por": celda.aprobado_por if celda else None,
                "fecha_aprobacion": celda.fecha_aprobacion if celda else None,
            })
        filas.append({
            "cargo_id": cargo.id,
            "cargo": cargo.nombre,
            "area": cargo.area.nombre if cargo.area else None,
            "activo": cargo.activo,
            "accesos": columnas,
            "con_acceso": sum(1 for x in columnas if x["perfil_id"]),
            "privilegiados": sum(1 for x in columnas if x["privilegiado"]),
        })

    return {
        "cargos": [
            {"id": c.id, "nombre": c.nombre,
             "area": c.area.nombre if c.area else None, "activo": c.activo}
            for c in cargos
        ],
        "aplicativos": [
            {"id": a.id, "nombre": a.nombre, "critico": a.critico,
             "responsable": a.responsable, "activo": a.activo}
            for a in aplicativos
        ],
        "perfiles": [
            {"id": p.id, "nombre": p.nombre, "privilegiado": p.privilegiado,
             "descripcion": p.descripcion}
            for p in perfiles
        ],
        "filas": filas,
        "resumen": resumen_matriz(cargos, aplicativos, filas),
    }


def resumen_matriz(cargos: list, aplicativos: list, filas: list) -> dict:
    """
    Las cifras que interesan al revisar la matriz.

    La cobertura importa porque una matriz a medio llenar da una falsa sensación de control: si
    solo se declaró la mitad de las combinaciones, lo que no aparece no significa «sin acceso»,
    significa «no se revisó».
    """
    total_celdas = len(cargos) * len(aplicativos)
    declaradas = sum(f["con_acceso"] for f in filas)
    privilegiados = sum(f["privilegiados"] for f in filas)
    return {
        "cargos": len(cargos),
        "aplicativos": len(aplicativos),
        "combinaciones_posibles": total_celdas,
        "accesos_declarados": declaradas,
        "cobertura_pct": round(declaradas / total_celdas * 100, 1) if total_celdas else 0.0,
        "accesos_privilegiados": privilegiados,
        "aplicativos_criticos": sum(1 for a in aplicativos if a.critico),
        "cargos_sin_ningun_acceso": sum(1 for f in filas if f["con_acceso"] == 0),
        "aplicativos_sin_nadie": [
            a.nombre for a in aplicativos
            if not any(
                x["perfil_id"] for f in filas for x in f["accesos"]
                if x["aplicativo_id"] == a.id
            )
        ],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Permisos temporales
# ─────────────────────────────────────────────────────────────────────────────


def crear_permiso(db: Session, datos: dict) -> PermisoTemporal:
    """Registra un acceso concedido por un plazo."""
    if db.get(Aplicativo, datos["aplicativo_id"]) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El aplicativo no existe.")
    if db.get(PerfilAcceso, datos["perfil_id"]) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El perfil no existe.")
    if datos.get("cargo_id") and db.get(Cargo, datos["cargo_id"]) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El cargo no existe.")

    if datos["fecha_fin"] < datos["fecha_inicio"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de fin no puede ser anterior a la de inicio.",
        )

    permiso = PermisoTemporal(
        persona=datos["persona"].strip(),
        cargo_id=datos.get("cargo_id"),
        aplicativo_id=datos["aplicativo_id"],
        perfil_id=datos["perfil_id"],
        motivo=datos["motivo"],
        solicitado_por=datos.get("solicitado_por"),
        aprobado_por=datos["aprobado_por"],
        fecha_inicio=datos["fecha_inicio"],
        fecha_fin=datos["fecha_fin"],
        estado="Vigente",
    )
    db.add(permiso)
    db.flush()
    return permiso


def revocar_permiso(
    db: Session, permiso: PermisoTemporal, por: str, constancia: str | None = None
) -> PermisoTemporal:
    """
    Marca el permiso como retirado.

    Se exige constancia porque revocar acá es una anotación: el acceso se retira en el
    aplicativo, y este registro solo lo documenta. Sin la constancia —quién lo hizo en el
    sistema, con qué ticket— la anotación no prueba nada.
    """
    if permiso.estado == "Revocado":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El permiso de {permiso.persona} ya figura revocado desde el "
            f"{permiso.revocado_en:%d/%m/%Y}." if permiso.revocado_en
            else "El permiso ya figura revocado.",
        )
    permiso.estado = "Revocado"
    permiso.revocado_en = date.today()
    permiso.revocado_por = por
    permiso.constancia_revocacion = constancia
    db.add(permiso)
    db.flush()
    return permiso


def refrescar_vencidos(db: Session) -> int:
    """
    Marca como vencidos los permisos cuya fecha pasó sin revocarse.

    Se ejecuta antes de listar y desde el vigilante periódico, igual que con los planes. El
    estado «Vencido» es el que importa en una revisión: significa que el plazo terminó y nadie
    confirmó que el acceso se retirara.
    """
    vencidos = list(db.execute(
        select(PermisoTemporal).where(
            PermisoTemporal.estado == "Vigente",
            PermisoTemporal.fecha_fin < date.today(),
        )
    ).scalars().all())
    for permiso in vencidos:
        permiso.estado = "Vencido"
        db.add(permiso)
    if vencidos:
        db.commit()
    return len(vencidos)


def listar_permisos(
    db: Session, estado: str | None = None, aplicativo_id: int | None = None,
    persona: str | None = None, por_vencer_en: int | None = None,
) -> list[PermisoTemporal]:
    refrescar_vencidos(db)
    consulta = select(PermisoTemporal).order_by(PermisoTemporal.fecha_fin)
    if estado:
        consulta = consulta.where(PermisoTemporal.estado == estado)
    if aplicativo_id:
        consulta = consulta.where(PermisoTemporal.aplicativo_id == aplicativo_id)
    if persona:
        consulta = consulta.where(PermisoTemporal.persona.ilike(f"%{persona.strip()}%"))
    if por_vencer_en is not None:
        consulta = consulta.where(
            PermisoTemporal.estado == "Vigente",
            PermisoTemporal.fecha_fin <= date.today() + timedelta(days=por_vencer_en),
        )
    return list(db.execute(consulta).scalars().all())


def por_vencer(db: Session, dias: int = 7) -> list[PermisoTemporal]:
    """Permisos vigentes cuyo plazo termina dentro de `dias`. Lo usa el motor de avisos."""
    return listar_permisos(db, por_vencer_en=dias)


def vencidos_sin_revocar(db: Session) -> list[PermisoTemporal]:
    """Permisos cuyo plazo terminó y nadie confirmó la revocación."""
    refrescar_vencidos(db)
    return list(db.execute(
        select(PermisoTemporal)
        .where(PermisoTemporal.estado == "Vencido")
        .order_by(PermisoTemporal.fecha_fin)
    ).scalars().all())


def con_sustento(db: Session, entidad: str, ids: list[int]) -> set[int]:
    """
    De los identificadores dados, cuáles tienen al menos una evidencia adjunta.

    Se consulta en bloque y no uno por uno: con doscientos permisos, preguntar por cada uno
    serían doscientas consultas para pintar una columna.
    """
    from app.domain.models import Evidencia

    if not ids:
        return set()
    filas = db.execute(
        select(Evidencia.entidad_id).where(
            Evidencia.entidad == entidad,
            Evidencia.entidad_id.in_(ids),
        ).distinct()
    ).scalars().all()
    return set(filas)


def resumen_permisos(db: Session) -> dict:
    refrescar_vencidos(db)
    filas = list(db.execute(select(PermisoTemporal)).scalars().all())
    respaldados = con_sustento(db, "permiso_temporal", [p.id for p in filas])
    return {
        "total": len(filas),
        "vigentes": sum(1 for p in filas if p.estado == "Vigente"),
        "vencidos_sin_revocar": sum(1 for p in filas if p.estado == "Vencido"),
        "revocados": sum(1 for p in filas if p.estado == "Revocado"),
        "por_vencer_7_dias": len(por_vencer(db, 7)),
        "privilegiados_vigentes": sum(
            1 for p in filas
            if p.estado == "Vigente" and p.perfil and p.perfil.privilegiado
        ),
        # Un permiso sin el correo o el documento que lo autoriza dice qué se decidió pero no
        # prueba que alguien lo haya autorizado. No se bloquea el registro —eso empujaría a no
        # registrar nada— pero la falta se cuenta y se ve.
        "sin_sustento": sum(1 for p in filas if p.id not in respaldados),
        "vigentes_sin_sustento": sum(
            1 for p in filas if p.estado == "Vigente" and p.id not in respaldados
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Contraste con la matriz
# ─────────────────────────────────────────────────────────────────────────────


def excepciones(db: Session) -> list[dict]:
    """
    Permisos temporales vigentes que dan más de lo que la matriz prevé para el cargo.

    Es la pregunta que hace útiles a los dos instrumentos juntos: no basta saber que hay
    permisos temporales, hay que saber cuáles conceden algo que el cargo no tendría de
    ordinario, porque esos son los que importa revisar y retirar a tiempo.
    """
    refrescar_vencidos(db)
    vigentes = list(db.execute(
        select(PermisoTemporal).where(PermisoTemporal.estado.in_(("Vigente", "Vencido")))
    ).scalars().all())

    celdas = {
        (c.cargo_id, c.aplicativo_id): c
        for c in db.execute(select(AccesoMatriz)).scalars().all()
    }

    resultado = []
    for permiso in vigentes:
        if not permiso.cargo_id:
            motivo = "El permiso no indica cargo, así que no se puede contrastar con la matriz."
        else:
            celda = celdas.get((permiso.cargo_id, permiso.aplicativo_id))
            if celda is None:
                motivo = ("La matriz no prevé ningún acceso de este cargo a este aplicativo.")
            elif celda.perfil_id == permiso.perfil_id:
                continue   # coincide con lo previsto: no es una excepción
            else:
                motivo = (
                    f"La matriz prevé «{celda.perfil.nombre}» para este cargo y el permiso "
                    f"concede «{permiso.perfil.nombre}»."
                )
        resultado.append({
            "permiso_id": permiso.id,
            "persona": permiso.persona,
            "cargo": permiso.cargo.nombre if permiso.cargo else None,
            "aplicativo": permiso.aplicativo.nombre,
            "perfil": permiso.perfil.nombre,
            "privilegiado": permiso.perfil.privilegiado,
            "estado": permiso.estado,
            "fecha_fin": permiso.fecha_fin,
            "dias_restantes": permiso.dias_restantes,
            "motivo": motivo,
        })
    return resultado


# ─────────────────────────────────────────────────────────────────────────────
# Perfiles: edición del catálogo
# ─────────────────────────────────────────────────────────────────────────────


def editar_perfil(db: Session, perfil: PerfilAcceso, cambios: dict) -> PerfilAcceso:
    """
    Cambia un perfil del catálogo.

    Renombrarlo es lo habitual: el nombre viene del aplicativo, y los aplicativos renombran sus
    perfiles. El identificador no cambia, así que la matriz, los permisos temporales y el mapeo de
    pantallas siguen apuntando al mismo perfil.
    """
    if "nombre" in cambios and cambios["nombre"]:
        _sin_duplicar(db, PerfilAcceso, cambios["nombre"], excluir=perfil.id)
        perfil.nombre = cambios["nombre"].strip()
    for campo in ("descripcion", "orden"):
        if campo in cambios and cambios[campo] is not None:
            setattr(perfil, campo, cambios[campo])
    if "privilegiado" in cambios and cambios["privilegiado"] is not None:
        perfil.privilegiado = bool(cambios["privilegiado"])
    db.add(perfil)
    db.flush()
    return perfil


def dependencias_de_perfil(db: Session, perfil_id: int) -> list[str]:
    """Qué usa este perfil. Se consulta antes de borrarlo."""
    encontradas = []
    celdas = db.execute(
        select(func.count(AccesoMatriz.id)).where(AccesoMatriz.perfil_id == perfil_id)
    ).scalar_one()
    permisos = db.execute(
        select(func.count(PermisoTemporal.id)).where(PermisoTemporal.perfil_id == perfil_id)
    ).scalar_one()
    pantallas = db.execute(
        select(func.count(PerfilPantalla.id)).where(PerfilPantalla.perfil_id == perfil_id)
    ).scalar_one()
    if celdas:
        encontradas.append(f"{celdas} celda(s) de la matriz")
    if permisos:
        encontradas.append(f"{permisos} permiso(s) temporal(es)")
    if pantallas:
        encontradas.append(f"{pantallas} pantalla(s) mapeada(s)")
    return encontradas


def eliminar_perfil(db: Session, perfil: PerfilAcceso) -> None:
    """
    Borra un perfil del catálogo, solo si nadie lo usa.

    A diferencia de los cargos, un perfil no se «desactiva»: o está en el catálogo o no. Si ya se
    usó en la matriz, borrarlo dejaría celdas sin perfil, así que se rechaza y lo que corresponde
    es reasignar esas celdas primero.
    """
    colgando = dependencias_de_perfil(db, perfil.id)
    if colgando:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El perfil «{perfil.nombre}» está en uso.",
                "detalles": [
                    "Lo usan: " + ", ".join(colgando) + ".",
                    "Reasigna esas celdas o permisos a otro perfil antes de borrarlo. Un perfil "
                    "no se desactiva: o está en el catálogo o no, y borrarlo con celdas "
                    "apuntándolo las dejaría sin perfil.",
                ],
            },
        )
    db.delete(perfil)
    db.flush()


# ─────────────────────────────────────────────────────────────────────────────
# Pantallas de los aplicativos y qué concede cada perfil
#
# Es el nivel de detalle que falta para poder juzgar la matriz. Saber que el Cajero tiene perfil
# «Usuario» en el core no permite decidir si el acceso es adecuado: hay que saber qué permite ese
# perfil. Sin esto, aprobar una matriz es aprobar nombres cuyo contenido nadie documentó.
# ─────────────────────────────────────────────────────────────────────────────

NIVELES = ("lectura", "escritura")


def crear_pantalla(db: Session, aplicativo_id: int, nombre: str, **campos) -> PantallaAplicativo:
    if db.get(Aplicativo, aplicativo_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El aplicativo no existe.")
    existe = db.execute(
        select(PantallaAplicativo).where(
            PantallaAplicativo.aplicativo_id == aplicativo_id,
            func.lower(PantallaAplicativo.nombre) == nombre.strip().lower(),
        )
    ).scalar_one_or_none()
    if existe:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ese aplicativo ya tiene una pantalla llamada «{existe.nombre}».",
        )
    pantalla = PantallaAplicativo(
        aplicativo_id=aplicativo_id, nombre=nombre.strip(), **campos)
    db.add(pantalla)
    db.flush()
    return pantalla


def editar_pantalla(
    db: Session, pantalla: PantallaAplicativo, cambios: dict
) -> PantallaAplicativo:
    if "nombre" in cambios and cambios["nombre"]:
        otra = db.execute(
            select(PantallaAplicativo).where(
                PantallaAplicativo.aplicativo_id == pantalla.aplicativo_id,
                func.lower(PantallaAplicativo.nombre) == cambios["nombre"].strip().lower(),
                PantallaAplicativo.id != pantalla.id,
            )
        ).scalar_one_or_none()
        if otra:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Ese aplicativo ya tiene una pantalla llamada «{otra.nombre}».",
            )
        pantalla.nombre = cambios["nombre"].strip()
    for campo in ("descripcion", "orden"):
        if campo in cambios and cambios[campo] is not None:
            setattr(pantalla, campo, cambios[campo])
    for campo in ("sensible", "activa"):
        if campo in cambios and cambios[campo] is not None:
            setattr(pantalla, campo, bool(cambios[campo]))
    db.add(pantalla)
    db.flush()
    return pantalla


def eliminar_pantalla(db: Session, pantalla: PantallaAplicativo) -> int:
    """
    Borra una pantalla y sus asignaciones de perfil.

    Acá sí se borra en cascada, al contrario que con los cargos: una asignación de perfil sobre una
    pantalla que ya no existe no documenta nada, así que conservarla sería ruido. Se devuelve
    cuántas se retiraron para poder decirlo.
    """
    asignaciones = list(db.execute(
        select(PerfilPantalla).where(PerfilPantalla.pantalla_id == pantalla.id)
    ).scalars().all())
    for asignacion in asignaciones:
        db.delete(asignacion)
    db.delete(pantalla)
    db.flush()
    return len(asignaciones)


def asignar_pantalla(
    db: Session, perfil_id: int, pantalla_id: int, nivel: str,
    observacion: str | None = None,
) -> PerfilPantalla | None:
    """
    Fija el nivel de un perfil sobre una pantalla. Con nivel vacío, retira la asignación.

    Retirar y asignar comparten la misma operación porque en la pantalla es el mismo gesto:
    elegir «Sin acceso» en el selector. Separarlas obligaría a la interfaz a decidir a qué
    endpoint llamar según el valor elegido.
    """
    if db.get(PerfilAcceso, perfil_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El perfil no existe.")
    if db.get(PantallaAplicativo, pantalla_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "La pantalla no existe.")

    fila = db.execute(
        select(PerfilPantalla).where(
            PerfilPantalla.perfil_id == perfil_id,
            PerfilPantalla.pantalla_id == pantalla_id,
        )
    ).scalar_one_or_none()

    if not nivel:
        if fila is not None:
            db.delete(fila)
            db.flush()
        return None

    if nivel not in NIVELES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El nivel debe ser «lectura» o «escritura», o vacío para retirar el acceso.",
        )

    if fila is None:
        fila = PerfilPantalla(perfil_id=perfil_id, pantalla_id=pantalla_id)
        db.add(fila)
    fila.nivel = nivel
    if observacion is not None:
        fila.observacion = observacion
    db.flush()
    return fila


def mapeo_de_aplicativo(db: Session, aplicativo_id: int) -> dict:
    """
    Perfiles × pantallas de un aplicativo, con el nivel en cada cruce.

    Se arma por aplicativo y no en una sola rejilla global porque las pantallas son de cada
    sistema: una tabla que juntara las de todos tendría la mayoría de celdas vacías por
    definición, no por falta de información.

    Se listan solo los perfiles que la matriz usa en ESE aplicativo, más los que ya tienen alguna
    pantalla mapeada. Mostrar el catálogo completo llenaría la rejilla de perfiles que no aplican.
    """
    aplicativo = db.get(Aplicativo, aplicativo_id)
    if aplicativo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el aplicativo indicado.")

    pantallas = list(db.execute(
        select(PantallaAplicativo)
        .where(PantallaAplicativo.aplicativo_id == aplicativo_id,
               PantallaAplicativo.activa == True)
        .order_by(PantallaAplicativo.orden, PantallaAplicativo.nombre)
    ).scalars().all())

    usados = set(db.execute(
        select(AccesoMatriz.perfil_id).where(AccesoMatriz.aplicativo_id == aplicativo_id)
    ).scalars().all())
    usados |= set(db.execute(
        select(PermisoTemporal.perfil_id)
        .where(PermisoTemporal.aplicativo_id == aplicativo_id)
    ).scalars().all())
    if pantallas:
        usados |= set(db.execute(
            select(PerfilPantalla.perfil_id)
            .where(PerfilPantalla.pantalla_id.in_([p.id for p in pantallas]))
        ).scalars().all())

    perfiles = list(db.execute(
        select(PerfilAcceso)
        .where(PerfilAcceso.id.in_(usados) if usados else PerfilAcceso.id.is_(None))
        .order_by(PerfilAcceso.orden, PerfilAcceso.nombre)
    ).scalars().all())

    asignaciones = {}
    if pantallas:
        for fila in db.execute(
            select(PerfilPantalla)
            .where(PerfilPantalla.pantalla_id.in_([p.id for p in pantallas]))
        ).scalars().all():
            asignaciones[(fila.perfil_id, fila.pantalla_id)] = fila

    filas = []
    for perfil in perfiles:
        columnas = []
        for pantalla in pantallas:
            fila = asignaciones.get((perfil.id, pantalla.id))
            columnas.append({
                "pantalla_id": pantalla.id,
                "nivel": fila.nivel if fila else None,
                "observacion": fila.observacion if fila else None,
            })
        filas.append({
            "perfil_id": perfil.id,
            "perfil": perfil.nombre,
            "privilegiado": perfil.privilegiado,
            "accesos": columnas,
            "con_escritura": sum(1 for x in columnas if x["nivel"] == "escritura"),
            "solo_lectura": sum(1 for x in columnas if x["nivel"] == "lectura"),
        })

    total = len(perfiles) * len(pantallas)
    declaradas = sum(1 for f in filas for x in f["accesos"] if x["nivel"])
    sensibles_con_escritura = sum(
        1 for f in filas for x, p in zip(f["accesos"], pantallas)
        if x["nivel"] == "escritura" and p.sensible
    )

    return {
        "aplicativo": {
            "id": aplicativo.id, "nombre": aplicativo.nombre,
            "critico": aplicativo.critico, "responsable": aplicativo.responsable,
        },
        "pantallas": [
            {"id": p.id, "nombre": p.nombre, "descripcion": p.descripcion,
             "sensible": p.sensible, "orden": p.orden}
            for p in pantallas
        ],
        "perfiles": [
            {"id": p.id, "nombre": p.nombre, "privilegiado": p.privilegiado}
            for p in perfiles
        ],
        "filas": filas,
        "resumen": {
            "pantallas": len(pantallas),
            "perfiles": len(perfiles),
            "combinaciones_posibles": total,
            "accesos_declarados": declaradas,
            "cobertura_pct": round(declaradas / total * 100, 1) if total else 0.0,
            "pantallas_sensibles": sum(1 for p in pantallas if p.sensible),
            "escrituras_sobre_sensibles": sensibles_con_escritura,
            "perfiles_sin_nada": sum(
                1 for f in filas if not f["con_escritura"] and not f["solo_lectura"]),
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Quién ejecuta el retiro
#
# El aviso de vencimiento iba a quien figura en el permiso, que normalmente es quien lo aprobó
# —una gerencia— y no quien lo retira. Retirar un acceso lo hace mesa de ayuda, infraestructura o
# el área que administra el aplicativo; si el recordatorio no les llega, el acceso sigue vigente
# aunque el sistema haya avisado a alguien.
# ─────────────────────────────────────────────────────────────────────────────

TIPOS_EJECUTOR = ("area", "usuario")


def ejecutores_posibles(db: Session) -> dict:
    """
    Las áreas y las personas que pueden figurar como ejecutoras del retiro.

    Se informa quién no tiene correo, porque sin él el aviso no sale aunque el ejecutor esté
    designado: es el mismo fallo silencioso que se corrigió con los responsables de gestión.
    """
    from app.domain.models import Area, Usuario as _Usuario

    areas = list(db.execute(select(Area).order_by(Area.nombre)).scalars().all())
    usuarios = list(db.execute(
        select(_Usuario).where(_Usuario.activo == True).order_by(_Usuario.nombre)
    ).scalars().all())
    return {
        "areas": [
            {"id": a.id, "nombre": a.nombre, "correo": a.correo_responsable,
             "responsable": a.responsable, "sin_correo": not a.correo_responsable}
            for a in areas
        ],
        "usuarios": [
            {"id": u.id, "nombre": u.nombre, "usuario": u.usuario, "correo": u.correo,
             "sin_correo": not u.correo}
            for u in usuarios
        ],
        "nota": (
            "El aviso de vencimiento va a quien retira el acceso, no a quien lo aprobó. Si el "
            "ejecutor no tiene correo registrado, el recordatorio no sale: el acceso seguiría "
            "vigente sin que nadie se enterara."
        ),
    }


def fijar_ejecutor(
    db: Session, entidad: str, entidad_id: int, tipo: str | None,
    area_id: int | None = None, usuario_id: int | None = None,
    observacion: str | None = None,
):
    """
    Designa el área o la persona que ejecuta el retiro. Con tipo None se retira la designación.
    """
    from app.domain.models import Area, EjecutorRetiro, Usuario as _Usuario

    actual = db.execute(
        select(EjecutorRetiro).where(
            EjecutorRetiro.entidad == entidad, EjecutorRetiro.entidad_id == entidad_id
        )
    ).scalar_one_or_none()

    if tipo is None:
        if actual is not None:
            db.delete(actual)
        return None

    if tipo not in TIPOS_EJECUTOR:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El ejecutor debe ser «area» o «usuario».",
        )
    if tipo == "area":
        if not area_id or db.get(Area, area_id) is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "El área indicada no existe."
            )
        usuario_id = None
    else:
        destino = db.get(_Usuario, usuario_id) if usuario_id else None
        if destino is None or not destino.activo:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "La cuenta indicada no existe o está desactivada.",
            )
        area_id = None

    if actual is None:
        actual = EjecutorRetiro(entidad=entidad, entidad_id=entidad_id)
        db.add(actual)
    actual.tipo = tipo
    actual.area_id = area_id
    actual.usuario_id = usuario_id
    if observacion is not None:
        actual.observacion = observacion
    db.flush()
    return actual


def ejecutor_de(db: Session, entidad: str, entidad_id: int):
    from app.domain.models import EjecutorRetiro

    return db.execute(
        select(EjecutorRetiro).where(
            EjecutorRetiro.entidad == entidad, EjecutorRetiro.entidad_id == entidad_id
        )
    ).scalar_one_or_none()


def correo_del_ejecutor(db: Session, permiso) -> tuple[str | None, str | None]:
    """
    A quién avisar del vencimiento y su correo.

    Si no hay ejecutor designado, se cae al aplicativo: quien lo administra es el candidato más
    razonable, y avisar a alguien es mejor que no avisar a nadie. Devuelve (nombre, correo) para
    que el aviso pueda decir a quién se dirigió.
    """
    designado = ejecutor_de(db, "permiso_temporal", permiso.id)
    if designado is not None and designado.correo:
        return designado.nombre, designado.correo
    if designado is not None:
        # Designado pero sin correo: se informa igual para que el aviso lo diga.
        return designado.nombre, None
    responsable = getattr(permiso.aplicativo, "responsable", None)
    return responsable, None
