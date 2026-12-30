"""
Responsables de gestión, vinculados a cuentas del sistema.

## El problema que resuelve

El campo `responsable` de un plan, un control o un indicador es texto libre. Para documentar está
bien; para **gestionar** no alcanza: la persona no puede entrar y ver qué tiene asignado, y el
recordatorio se manda al `correo_responsable`, que también se teclea. Un dedazo ahí y el aviso no
llega a nadie sin que nada falle.

Vinculando la gestión a una cuenta, el sistema puede responder «qué tengo asignado» y mandar el
aviso al correo que está en el registro del usuario, no al que alguien escribió meses atrás.

## Lo que NO se hace

**No se exige que el responsable tenga cuenta.** Hay responsables que no la tienen: un proveedor
durante una implantación, un área que no usa el SGR, o una jefatura antes de que sistemas cree la
cuenta. Exigirla para registrar un plan empujaría a no registrarlo, y un plan sin registrar es
peor que uno con el responsable en texto.

Cuando hay cuenta se vincula; cuando no, queda el texto y el sistema **cuenta el hueco**. Es el
mismo criterio que con la evidencia: no impedir, pero no dejar que pase inadvertido.

**No se tocan los campos de aprobación.** `aprobado_por`, `validado_por` y `evaluado_por` registran
un acto de alguien que puede no ser una persona con cuenta —el Comité de Riesgos, un auditor
externo— y forzarlos a un usuario sería confundir dos cosas distintas.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import (
    Asignacion, Control, Kri, PlanAccion, Proyecto, Riesgo, Tarea, Usuario,
)

# Los modelos que tienen un responsable de gestión, con su etiqueta y la ruta de su pantalla.
# Se declara acá y no se deduce, porque no toda tabla con un campo «responsable» es una gestión
# que alguien deba atender: un área o un proceso tienen responsable, pero no son tareas.
GESTIONES: dict[str, dict] = {
    "plan_accion": {
        "modelo": PlanAccion,
        "etiqueta": "Plan de acción",
        "ruta": "#/planes",
        # El plan no tiene pantalla propia: se abre en la ficha del riesgo que trata, que es
        # donde está su contexto.
        "enlace": lambda x: f"#/riesgos/{x.riesgo_id}" if x.riesgo_id else "#/planes",
        # Un plan de acción no tiene «titulo»: tiene «accion», que es lo que se comprometió a
        # hacer. Escribir el campo de memoria en lugar de comprobarlo dejó esta pantalla caída
        # para cualquiera que tuviera planes asignados.
        "titulo": lambda x: f"{x.codigo} — {x.accion}",
        "vencimiento": lambda x: x.fecha_compromiso,
        "estado": lambda x: x.estado,
    },
    "control": {
        "modelo": Control,
        "etiqueta": "Control",
        "ruta": "#/controles",
        "enlace": lambda x: f"#/riesgos/{x.riesgo_id}" if x.riesgo_id else "#/controles",
        "titulo": lambda x: f"{x.codigo} — {x.nombre}",
        "vencimiento": lambda x: x.fecha_proxima_evaluacion,
        "estado": lambda x: "Vigente" if x.activo else "Inactivo",
    },
    "kri": {
        "modelo": Kri,
        "etiqueta": "Indicador",
        "ruta": "#/indicadores",
        # A dónde lleva «Abrir». La lista no sirve: obliga a buscar entre cuarenta el que se
        # acaba de pulsar, que es exactamente lo que la bandeja debería ahorrar.
        "enlace": lambda x: f"#/indicadores/{x.id}",
        "titulo": lambda x: f"{x.codigo} — {x.nombre}",
        # El indicador no lleva fecha de próxima medición en el modelo: su vencimiento se deduce
        # de la última medición y la frecuencia, y eso lo calcula su propio servicio. Acá se deja
        # en None para no duplicar esa lógica: la lista sigue sirviendo, sin fecha.
        "vencimiento": lambda x: None,
        # El semáforo se calcula con la última medición, no está en la tabla.
        "estado": lambda x: "Vigente" if x.activo else "Inactivo",
    },
    "tarea": {
        "modelo": Tarea,
        "etiqueta": "Tarea",
        "ruta": "#/tareas",
        "enlace": lambda x: "#/tareas?mias=true",
        # La tarea no tiene código: su título ES su identificación.
        "titulo": lambda x: x.titulo,
        "vencimiento": lambda x: x.fecha_limite,
        "estado": lambda x: x.estado,
    },
    "proyecto": {
        "modelo": Proyecto,
        "etiqueta": "Proyecto",
        "ruta": "#/proyectos",
        "enlace": lambda x: "#/proyectos",
        "titulo": lambda x: f"{x.codigo} — {x.nombre}",
        # El plazo del proyecto es su fin previsto. Puede no tenerlo —un proyecto sin fecha
        # de cierre existe— y entonces aparece sin vencimiento, como el indicador.
        "vencimiento": lambda x: x.fecha_fin_prevista,
        "estado": lambda x: x.estado,
    },
    "riesgo": {
        "modelo": Riesgo,
        "etiqueta": "Riesgo",
        "ruta": "#/riesgos",
        "enlace": lambda x: f"#/riesgos/{x.id}",
        "titulo": lambda x: f"{x.codigo} — {x.nombre}",
        "vencimiento": lambda x: x.fecha_proxima_evaluacion,
        "estado": lambda x: x.exposicion_residual or x.exposicion_inherente or "Sin valorar",
    },
}


# Permiso de edición que exige CADA tipo de gestión para reasignar su responsable. Antes el
# endpoint pedía un único `plan:editar` para todas, lo que permitía —con un rol personalizado—
# reescribir el responsable y el correo de avisos de un control/riesgo/kri sin tener su permiso
# de edición (CWE-285). Ahora cada reasignación exige el permiso de su propia entidad.
PERMISO_POR_GESTION: dict[str, str] = {
    "plan_accion": "plan:editar",
    "control": "control:editar",
    "kri": "kri:editar",
    "tarea": "tarea:editar",
    "proyecto": "proyecto:editar",
    "riesgo": "riesgo:editar",
}


def _gestion(entidad: str) -> dict:
    if entidad not in GESTIONES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"«{entidad}» no es una gestión con responsable. "
            f"Son: {', '.join(GESTIONES)}.",
        )
    return GESTIONES[entidad]


def asignables(db: Session) -> list[dict]:
    """
    Los usuarios que pueden recibir una gestión.

    Solo cuentas activas: asignar a alguien desactivado produciría una gestión que nadie atiende y
    un aviso que no llega. Se informa si tienen correo, porque sin él el recordatorio no puede
    salir aunque la asignación exista.
    """
    usuarios = list(db.execute(
        select(Usuario).where(Usuario.activo == True).order_by(Usuario.nombre)
    ).scalars().all())
    return [
        {
            "id": u.id,
            "usuario": u.usuario,
            "nombre": u.nombre,
            "correo": u.correo,
            "sin_correo": not u.correo,
            "roles": [r.nombre for r in (u.roles or [])],
        }
        for u in usuarios
    ]


def asignar(
    db: Session, entidad: str, entidad_id: int, usuario_id: int | None,
    asignado_por: str | None = None, observacion: str | None = None,
) -> Asignacion | None:
    """
    Vincula la gestión a una cuenta, y sincroniza el nombre y el correo del registro.

    La sincronización es el punto importante. Si se guardara solo el vínculo, el campo
    `responsable` seguiría mostrando lo que alguien escribió antes y habría dos versiones de la
    verdad. Escribiendo los dos desde un único sitio no pueden divergir, y el correo del aviso
    sale del registro del usuario en lugar de un campo tecleado.

    Con `usuario_id` en None se retira el vínculo y el texto queda como estaba: es lo que
    corresponde cuando el responsable pasa a ser alguien sin cuenta.
    """
    gestion = _gestion(entidad)
    registro = db.get(gestion["modelo"], entidad_id)
    if registro is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No existe el {gestion['etiqueta'].lower()} indicado.",
        )

    actual = db.execute(
        select(Asignacion).where(
            Asignacion.entidad == entidad, Asignacion.entidad_id == entidad_id
        )
    ).scalar_one_or_none()

    if usuario_id is None:
        if actual is not None:
            db.delete(actual)
            db.flush()
        return None

    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La cuenta indicada no existe o está desactivada. Asignar a una cuenta inactiva "
            "produciría una gestión que nadie atiende.",
        )

    if actual is None:
        actual = Asignacion(entidad=entidad, entidad_id=entidad_id)
        db.add(actual)
    actual.usuario_id = usuario.id
    actual.asignado_por = asignado_por
    if observacion is not None:
        actual.observacion = observacion

    # Se sincroniza el texto y el correo desde el registro del usuario
    registro.responsable = usuario.nombre
    if hasattr(registro, "correo_responsable"):
        registro.correo_responsable = usuario.correo
    db.add(registro)
    db.flush()
    return actual



def mis_pendientes(db: Session, usuario: Usuario) -> dict:
    """
    Todo lo que esta persona tiene asignado, con lo que vence primero arriba.

    Es la razón de ser del vínculo. Sin esta vista, atar la gestión a una cuenta no cambia nada
    para quien la tiene que atender: seguiría enterándose por correo, si el correo llegó.
    """
    grupos = []
    total = vencidos = 0

    for entidad, gestion in GESTIONES.items():
        asignados = list(db.execute(
            select(Asignacion).where(
                Asignacion.entidad == entidad, Asignacion.usuario_id == usuario.id
            )
        ).scalars().all())
        if not asignados:
            continue

        registros = db.execute(
            select(gestion["modelo"]).where(
                gestion["modelo"].id.in_([a.entidad_id for a in asignados])
            )
        ).scalars().all()

        filas = []
        for registro in registros:
            vence = gestion["vencimiento"](registro)
            atrasado = bool(vence and vence < date.today())
            filas.append({
                "id": registro.id,
                # El enlace va por FILA, no por grupo: cada gestión lleva a la suya.
                "enlace": gestion.get("enlace", lambda x: gestion["ruta"])(registro),
                "titulo": gestion["titulo"](registro),
                "estado": gestion["estado"](registro),
                "vence": vence,
                "dias": (vence - date.today()).days if vence else None,
                "atrasado": atrasado,
            })
            total += 1
            if atrasado:
                vencidos += 1

        filas.sort(key=lambda x: (x["vence"] is None, x["vence"] or date.max))
        grupos.append({
            "entidad": entidad,
            "etiqueta": gestion["etiqueta"],
            "ruta": gestion["ruta"],
            "cantidad": len(filas),
            "atrasados": sum(1 for x in filas if x["atrasado"]),
            "filas": filas,
        })

    resultado = {
        "usuario": usuario.nombre,
        "grupos": grupos,
        "resumen": {
            "total": total,
            "atrasados": vencidos,
            "al_dia": total - vencidos,
        },
    }

    # Si no hay nada, se explica POR QUÉ con los datos del propio sistema.
    #
    # Un «no tienes gestiones asignadas» a alguien que sí las tiene es el peor mensaje posible:
    # no parece un defecto, parece que el sistema no sirve. Y la causa habitual es concreta y
    # comprobable: el responsable está escrito con un nombre que no es el de ninguna cuenta, o
    # el registro se creó antes de que el vínculo automático existiera.
    if total == 0:
        resultado["diagnostico"] = _por_que_no_tengo_nada(db, usuario)
    return resultado


def _por_que_no_tengo_nada(db: Session, usuario: Usuario) -> dict:
    """Qué encuentra el sistema cuando alguien no tiene nada asignado."""
    con_mi_nombre = []
    sin_vincular = 0
    nombres_sueltos: dict[str, int] = {}
    mio = (usuario.nombre or "").strip().lower()

    for entidad, gestion in GESTIONES.items():
        vinculados = set(db.execute(
            select(Asignacion.entidad_id).where(Asignacion.entidad == entidad)
        ).scalars().all())
        for registro in db.execute(select(gestion["modelo"])).scalars().all():
            if registro.id in vinculados:
                continue
            texto = (getattr(registro, "responsable", "") or "").strip()
            sin_vincular += 1
            if texto:
                nombres_sueltos[texto] = nombres_sueltos.get(texto, 0) + 1
            if texto.lower() == mio:
                con_mi_nombre.append(f"{gestion['etiqueta']}: {gestion['titulo'](registro)}")

    frecuentes = sorted(nombres_sueltos.items(), key=lambda x: -x[1])[:6]

    if con_mi_nombre:
        causa = (
            f"Hay {len(con_mi_nombre)} gestión(es) cuyo responsable dice «{usuario.nombre}», que "
            "es tu nombre, pero no están vinculadas a tu cuenta. Se registraron antes de que el "
            "vínculo automático existiera. Se arreglan en la pestaña «Vincular responsables»: el "
            "sistema ya te ofrece como cuenta sugerida."
        )
    elif frecuentes:
        causa = (
            f"Tu cuenta se llama «{usuario.nombre}», y ninguna gestión tiene ese nombre como "
            "responsable. Los nombres que aparecen escritos son otros: si alguno es tu forma de "
            "figurar, vincúlalo a tu cuenta en «Vincular responsables»."
        )
    else:
        causa = (
            "No hay ninguna gestión con responsable registrado. Cuando alguien te asigne un "
            "riesgo, un control, un indicador o un plan, aparecerá acá."
        )

    return {
        "mi_nombre": usuario.nombre,
        "mi_usuario": usuario.usuario,
        "gestiones_sin_vincular": sin_vincular,
        "con_mi_nombre_sin_vincular": con_mi_nombre[:10],
        "nombres_escritos": [{"nombre": n, "gestiones": c} for n, c in frecuentes],
        "causa": causa,
    }


def sugerir_usuario(db: Session, texto: str | None) -> Usuario | None:
    """
    Busca la cuenta que corresponde a un nombre escrito a mano.

    Sirve para vincular lo que ya está registrado sin teclearlo de nuevo. La coincidencia es por
    nombre completo o por nombre de usuario, sin distinguir mayúsculas; si hay más de una
    candidata devuelve None, porque adivinar entre dos personas es peor que no adivinar.
    """
    if not texto or not texto.strip():
        return None
    buscado = texto.strip().lower()
    candidatas = list(db.execute(
        select(Usuario).where(
            Usuario.activo == True,
            (func.lower(Usuario.nombre) == buscado) | (func.lower(Usuario.usuario) == buscado),
        )
    ).scalars().all())
    return candidatas[0] if len(candidatas) == 1 else None

def huecos(db: Session) -> dict:
    """
    Gestiones cuyo responsable no está vinculado a una cuenta.

    No es una lista de errores: hay responsables que legítimamente no tienen cuenta. Es la lista de
    gestiones que **nadie puede atender desde el sistema**, y saber cuántas son dice si el
    seguimiento funciona de verdad o solo está documentado.
    """
    resultado = []
    total = con_cuenta = 0

    for entidad, gestion in GESTIONES.items():
        modelo = gestion["modelo"]
        registros = list(db.execute(select(modelo)).scalars().all())
        vinculados = set(db.execute(
            select(Asignacion.entidad_id).where(Asignacion.entidad == entidad)
        ).scalars().all())

        sin_vinculo = []
        for r in registros:
            if r.id in vinculados:
                continue
            # Si el nombre escrito a mano coincide con una cuenta, se ofrece: es la forma de
            # vincular lo que ya está registrado sin volver a teclearlo.
            candidata = sugerir_usuario(db, r.responsable)
            sin_vinculo.append({
                "id": r.id,
                "titulo": gestion["titulo"](r),
                "responsable_texto": r.responsable,
                "tiene_correo": bool(getattr(r, "correo_responsable", None)),
                "cuenta_sugerida": {
                    "id": candidata.id, "usuario": candidata.usuario,
                    "nombre": candidata.nombre,
                } if candidata else None,
            })
        total += len(registros)
        con_cuenta += len(registros) - len(sin_vinculo)
        if sin_vinculo:
            resultado.append({
                "entidad": entidad,
                "etiqueta": gestion["etiqueta"],
                "cantidad": len(sin_vinculo),
                "registros": sin_vinculo[:50],
            })

    return {
        "grupos": resultado,
        "resumen": {
            "gestiones": total,
            "con_cuenta_vinculada": con_cuenta,
            "sin_cuenta": total - con_cuenta,
            "cobertura_pct": round(con_cuenta / total * 100, 1) if total else 0.0,
        },
        "nota": (
            "Una gestión sin cuenta vinculada no es un error: hay responsables que no tienen "
            "cuenta en el sistema. Pero es una gestión que nadie puede atender desde acá, y su "
            "recordatorio depende de un correo escrito a mano."
        ),
    }



def vincular_si_coincide(db: Session, entidad: str, registro, autor: str | None = None) -> bool:
    """
    Crea el vínculo con la cuenta cuando el responsable escrito coincide con una.

    Es la pieza que faltaba para que el selector de los formularios sirva. El selector rellena el
    nombre y el correo, pero guardar el formulario no creaba el vínculo: el registro quedaba con
    el nombre correcto y la persona seguía sin verlo en sus pendientes. El síntoma era el peor
    posible —«no tienes gestiones asignadas» a alguien que sí las tenía— porque no parecía un
    defecto, parecía que el sistema no servía.

    Se resuelve acá y no en la interfaz para que valga en los cuatro formularios a la vez, en la
    importación masiva y en cualquier otra vía que registre un responsable.

    Solo vincula si el nombre coincide con **una** cuenta activa: si coincidiera con dos, adivinar
    entre dos personas es peor que no adivinar, y queda el texto con su hueco declarado.
    """
    if entidad not in GESTIONES:
        return False

    # El identificador de la cuenta manda sobre el nombre, cuando viene.
    #
    # Buscar sólo por nombre funciona con los formularios, que rellenan los dos campos, pero
    # falla en todo lo demás: una importación que trae el identificador, una carga por API, un
    # guion de migración. El registro quedaba con su cuenta correcta y la persona no lo veía
    # en sus pendientes. Y como el nombre puede repetirse o escribirse distinto, el
    # identificador es además la vía fiable: si está, no hay nada que adivinar.
    usuario = None
    responsable_id = getattr(registro, "responsable_id", None)
    if responsable_id:
        candidato = db.get(Usuario, responsable_id)
        if candidato is not None and candidato.activo:
            usuario = candidato
    if usuario is None:
        usuario = sugerir_usuario(db, getattr(registro, "responsable", None))
    if usuario is None:
        return False

    existente = db.execute(
        select(Asignacion).where(
            Asignacion.entidad == entidad, Asignacion.entidad_id == registro.id
        )
    ).scalar_one_or_none()
    if existente is not None:
        if existente.usuario_id == usuario.id:
            return False
        existente.usuario_id = usuario.id
        existente.asignado_por = autor
        db.add(existente)
    else:
        db.add(Asignacion(
            entidad=entidad, entidad_id=registro.id, usuario_id=usuario.id,
            asignado_por=autor,
            observacion="Vinculado al guardar el formulario, por coincidencia de nombre.",
        ))

    # El correo se toma de la cuenta: es la razón de fondo del vínculo, y dejarlo tecleado
    # mantendría el fallo silencioso que esto viene a resolver.
    if hasattr(registro, "correo_responsable") and usuario.correo:
        registro.correo_responsable = usuario.correo
        db.add(registro)
    # No se pide otra escritura: esta función corre DENTRO de una, y pedirla desde ahí es un
    # error de la biblioteca. Lo añadido se escribe en el mismo ciclo.
    return True


def desvincular_si_dejo_de_coincidir(db: Session, entidad: str, registro) -> bool:
    """
    Retira el vínculo si el responsable pasó a ser alguien que no es esa cuenta.

    Sin esto, cambiar el responsable de un plan a una persona sin cuenta dejaría el plan
    apareciendo en los pendientes de quien ya no lo tiene: una lista de tareas que no son de uno
    es peor que no tener lista.
    """
    if entidad not in GESTIONES:
        return False
    vinculo = db.execute(
        select(Asignacion).where(
            Asignacion.entidad == entidad, Asignacion.entidad_id == registro.id
        )
    ).scalar_one_or_none()
    if vinculo is None:
        return False

    # El identificador de la cuenta se mira ANTES que el nombre, y por la misma razón que al
    # vincular: es el dato fiable. Comparando sólo el texto, un registro que trae únicamente
    # `responsable_id` —una importación, una carga por API— tenía el nombre vacío, no
    # coincidía con nada, y esta función borraba el vínculo que la otra acababa de crear. El
    # resultado era una cuenta correctamente asignada que no veía nada en sus pendientes.
    responsable_id = getattr(registro, "responsable_id", None)
    if responsable_id:
        if responsable_id == vinculo.usuario_id:
            return False
        db.delete(vinculo)      # cambió de persona: el vínculo viejo sobra
        return True

    texto = (getattr(registro, "responsable", "") or "").strip().lower()
    if texto and texto == (vinculo.usuario.nombre or "").strip().lower():
        return False
    db.delete(vinculo)
    return True


def sincronizar(db: Session, entidad: str, registro, autor: str | None = None) -> None:
    """
    Ajusta el vínculo al responsable que quedó guardado. Se llama tras crear o modificar.

    Primero se retira el vínculo si dejó de corresponder, y después se crea si el nombre nuevo
    coincide con una cuenta. En ese orden: al revés, cambiar de una persona con cuenta a otra
    también con cuenta dejaría el vínculo viejo.
    """
    desvincular_si_dejo_de_coincidir(db, entidad, registro)
    vincular_si_coincide(db, entidad, registro, autor)


# ─────────────────────────────────────────────────────────────────────────────
# Enganche automático
#
# Se vincula desde un enganche del ORM y no llamando a `sincronizar` en cada endpoint, porque los
# cuatro modelos se guardan desde catorce sitios distintos —formularios, importación masiva,
# reevaluaciones, cierres— y bastaría olvidar uno para que el defecto volviera en ese camino.
#
# El enganche corre después de escribir, cuando los registros nuevos ya tienen identificador: sin
# él no se puede crear la fila de asignación, que lo necesita.
# ─────────────────────────────────────────────────────────────────────────────

_sincronizando = False


def _por_modelo() -> dict:
    from app.domain.models import Control, Kri, PlanAccion, Proyecto, Riesgo, Tarea

    return {
        Riesgo: "riesgo", Control: "control", Kri: "kri",
        PlanAccion: "plan_accion", Proyecto: "proyecto", Tarea: "tarea",
    }


def _antes_de_escribir(sesion, contexto, instancias) -> None:
    """
    Anota qué se va a escribir.

    Hacen falta dos momentos y no uno. Acá se sabe **qué** cambió —las colecciones de objetos
    nuevos y modificados están llenas— pero los registros nuevos todavía no tienen identificador.
    Después de escribir el identificador existe, pero esas colecciones ya se vaciaron, así que
    mirar solo ahí no encuentra nada: fue exactamente el defecto del primer intento.
    """
    if _sincronizando:
        return
    por_modelo = _por_modelo()
    pendientes = [
        (por_modelo[type(o)], o)
        for o in list(sesion.new) + list(sesion.dirty)
        if type(o) in por_modelo
    ]
    if pendientes:
        sesion.info.setdefault("_asignaciones_pendientes", []).extend(pendientes)


def _al_terminar_escritura(sesion, contexto) -> None:
    """Sincroniza lo anotado, ahora que los registros nuevos ya tienen identificador."""
    global _sincronizando
    if _sincronizando:
        return
    pendientes = sesion.info.pop("_asignaciones_pendientes", None)
    if not pendientes:
        return

    _sincronizando = True
    try:
        for entidad, objeto in pendientes:
            if getattr(objeto, "id", None):
                sincronizar(sesion, entidad, objeto)
    finally:
        _sincronizando = False


def instalar_enganche() -> None:
    """Registra el enganche una sola vez. Lo llama el arranque de la aplicación."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session as SesionOrm

    if getattr(instalar_enganche, "_puesto", False):
        return
    event.listen(SesionOrm, "before_flush", _antes_de_escribir)
    event.listen(SesionOrm, "after_flush_postexec", _al_terminar_escritura)
    instalar_enganche._puesto = True


# ─────────────────────────────────────────────────────────────────────────────
# Jefe directo y escalamiento
#
# Un recordatorio que se repite sin llegar a nadie más no consigue nada: pasado cierto plazo, lo
# que mueve una gestión atrasada es que su jefe se entere. Los días en que eso ocurre se ajustan
# desde Administración → Parámetros, porque cuánto se espera antes de escalar es una decisión de
# la entidad y no del código.
# ─────────────────────────────────────────────────────────────────────────────


def fijar_supervisor(
    db: Session, usuario_id: int, supervisor_id: int | None,
    observacion: str | None = None,
):
    """
    Designa el jefe directo de un usuario. Con supervisor None se retira la relación.

    Se rechaza que alguien sea su propio jefe y que se formen ciclos: con «A reporta a B» y «B
    reporta a A», escalar entraría en un bucle y el aviso no saldría de esas dos personas.
    """
    from app.domain.models import Supervision

    persona = db.get(Usuario, usuario_id)
    if persona is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")

    actual = db.execute(
        select(Supervision).where(Supervision.usuario_id == usuario_id)
    ).scalar_one_or_none()

    if supervisor_id is None:
        if actual is not None:
            db.delete(actual)
            db.flush()
        return None

    if supervisor_id == usuario_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Nadie puede ser su propio jefe: escalarle su propio atraso no informa a nadie.",
        )
    jefe = db.get(Usuario, supervisor_id)
    if jefe is None or not jefe.activo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La cuenta del jefe no existe o está desactivada.",
        )

    # Se recorre la cadena hacia arriba buscando al propio usuario
    visto = {usuario_id}
    subiendo = supervisor_id
    while subiendo is not None:
        if subiendo in visto:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": "Esa relación formaría un ciclo en la línea de reporte.",
                    "detalles": [
                        f"«{jefe.nombre}» ya reporta, directa o indirectamente, a "
                        f"«{persona.nombre}».",
                        "Con un ciclo, escalar un atraso entraría en un bucle y el aviso no "
                        "saldría de ese grupo de personas.",
                    ],
                },
            )
        visto.add(subiendo)
        arriba = db.execute(
            select(Supervision.supervisor_id).where(Supervision.usuario_id == subiendo)
        ).scalar_one_or_none()
        subiendo = arriba

    if actual is None:
        actual = Supervision(usuario_id=usuario_id)
        db.add(actual)
    actual.supervisor_id = supervisor_id
    if observacion is not None:
        actual.observacion = observacion
    db.flush()
    return actual


def es_responsable(db: Session, usuario: Usuario, entidad: str, registro) -> bool:
    """
    ¿Esta persona es la responsable de este registro?

    Se resuelve por el **vínculo** con la cuenta, no comparando textos. El vínculo lo crea
    `vincular_si_coincide` cuando el responsable escrito corresponde a una cuenta, así que ya
    existe para todo lo que se registró desde los formularios.

    Como respaldo se admite la coincidencia por correo: cubre los registros cargados por
    importación masiva antes de que existiera el vínculo, donde el correo está escrito pero
    nadie pulsó el selector. No se compara por nombre —dos personas pueden llamarse igual, y
    equivocarse en quién puede escribir sobre un indicador no es un error menor—.
    """
    if registro is None:
        return False

    vinculo = db.execute(
        select(Asignacion).where(
            Asignacion.entidad == entidad,
            Asignacion.entidad_id == registro.id,
            Asignacion.usuario_id == usuario.id,
        )
    ).scalar_one_or_none()
    if vinculo is not None:
        return True

    suyo = (usuario.correo or "").strip().lower()
    del_registro = (getattr(registro, "correo_responsable", None) or "").strip().lower()
    return bool(suyo) and suyo == del_registro


def supervisor_de(db: Session, usuario_id: int) -> Usuario | None:
    """El jefe directo de un usuario, o None si no tiene uno registrado."""
    from app.domain.models import Supervision

    fila = db.execute(
        select(Supervision).where(Supervision.usuario_id == usuario_id)
    ).scalar_one_or_none()
    return fila.supervisor if fila is not None else None


def dias_de_escalamiento(db: Session) -> list[int]:
    """
    Los días después del vencimiento en que se copia al jefe.

    Se lee del parámetro en cada evaluación, no se guarda en memoria: cambiarlo desde
    Administración debe surtir efecto en la siguiente pasada del vigilante, no al reiniciar.
    """
    from app.modules.catalogos import service as cfg

    # Se desactiva con «0» y no con la celda vacía: un parámetro vacío cae al valor por omisión
    # —así funciona la lectura de parámetros en todo el sistema— así que dejarlo en blanco no
    # desactivaba nada y el escalamiento seguía ocurriendo sin que nadie entendiera por qué.
    crudo = cfg.leer(db, "escalamiento_dias", "2") or ""
    dias = []
    for parte in str(crudo).replace(";", ",").split(","):
        parte = parte.strip()
        if parte.isdigit():
            if int(parte) == 0:
                return []   # «0» en cualquier posición desactiva el escalamiento
            dias.append(int(parte))
    return sorted(set(dias))


def a_quien_escalar(db: Session, persona: Usuario | None, dias_de_atraso: int) -> dict:
    """
    Si toca escalar hoy y a quién.

    Devuelve el correo del jefe cuando el atraso coincide con uno de los días configurados. No
    escala todos los días a propósito: un aviso diario al jefe deja de leerse en una semana, y
    entonces el escalamiento no sirve para nada.
    """
    dias = dias_de_escalamiento(db)
    if not dias or dias_de_atraso not in dias:
        return {"escalar": False}

    if persona is None:
        return {
            "escalar": False,
            "motivo": "El encargado no es una cuenta del sistema, así que no hay jefe a quien "
                      "escalar. Designa una persona en lugar de un área si quieres que el aviso "
                      "escale.",
        }

    jefe = supervisor_de(db, persona.id)
    if jefe is None:
        return {
            "escalar": False,
            "motivo": f"«{persona.nombre}» no tiene jefe directo registrado, así que el aviso no "
                      "puede escalar. Se registra en Administración → Usuarios.",
        }
    if not jefe.correo:
        return {
            "escalar": False,
            "motivo": f"El jefe de «{persona.nombre}» es «{jefe.nombre}», que no tiene correo "
                      "registrado.",
        }
    return {
        "escalar": True,
        "jefe": jefe.nombre,
        "correo": jefe.correo,
        "dias": dias_de_atraso,
    }


# ─────────────────────────────────────────────────────────────────────────────
# La vista del equipo
# ─────────────────────────────────────────────────────────────────────────────


def equipo_de(db: Session, usuario_id: int, profundo: bool = False) -> list[Usuario]:
    """
    Quién reporta a esta persona.

    Por omisión, sólo los directos. Con `profundo`, toda la línea hacia abajo: un gerente con
    jefaturas intermedias vería sólo a sus jefes y no el trabajo real, que es donde están los
    atrasos.

    El recorrido lleva control de visitados aunque `fijar_supervisor` ya impida los ciclos:
    una base tocada a mano puede tenerlos, y un bucle acá colgaría la pantalla entera.
    """
    from app.domain.models import Supervision

    directos = list(db.execute(
        select(Usuario)
        .join(Supervision, Supervision.usuario_id == Usuario.id)
        .where(Supervision.supervisor_id == usuario_id, Usuario.activo.is_(True))
        .order_by(Usuario.nombre)
    ).scalars().all())

    if not profundo:
        return directos

    equipo: list[Usuario] = []
    vistos = {usuario_id}
    pendientes = list(directos)
    while pendientes:
        persona = pendientes.pop(0)
        if persona.id in vistos:
            continue
        vistos.add(persona.id)
        equipo.append(persona)
        pendientes.extend(equipo_de(db, persona.id))
    equipo.sort(key=lambda u: u.nombre)
    return equipo


def pendientes_del_equipo(
    db: Session, usuario: Usuario, profundo: bool = False
) -> dict:
    """
    Lo que tiene a su cargo cada persona que reporta a ésta.

    Se apoya en la MISMA relación de jefe directo que ya usa el escalamiento de avisos. Eso
    importa: si el sistema ya le escribe a alguien cuando su equipo se atrasa, esa persona
    tiene que poder mirarlo antes de recibir el correo. Mantener dos definiciones de «mi
    equipo» —una para escalar y otra para ver— llevaría a que un jefe reciba avisos de gente
    que no le aparece en pantalla.

    NO enseña el detalle de cada gestión, sólo el recuento por persona y lo atrasado. Un jefe
    necesita saber dónde mirar, no leer el contenido de cada plan de su equipo: para eso entra
    a la pantalla de la gestión, donde los permisos deciden qué puede ver.
    """
    equipo = equipo_de(db, usuario.id, profundo=profundo)

    personas = []
    total = atrasados = 0
    for persona in equipo:
        suyo = mis_pendientes(db, persona)
        resumen = suyo["resumen"]
        personas.append({
            "usuario_id": persona.id,
            "usuario": persona.usuario,
            "nombre": persona.nombre,
            "cargo": persona.cargo,
            "total": resumen["total"],
            "atrasados": resumen["atrasados"],
            "al_dia": resumen["al_dia"],
            # El desglose por tipo de gestión: sin esto, un 12 no dice si son doce planes o
            # doce riesgos por revisar, que son problemas distintos.
            "por_gestion": {
                g["etiqueta"]: g["cantidad"] for g in suyo["grupos"]
            },
            # Lo que vence antes, para saber por dónde empezar la conversación.
            "proximo": next(
                (
                    {"titulo": f["titulo"], "vence": f["vence"], "atrasado": f["atrasado"]}
                    for g in suyo["grupos"] for f in g["filas"]
                    if f["vence"] is not None
                ),
                None,
            ),
        })
        total += resumen["total"]
        atrasados += resumen["atrasados"]

    # Quien tiene atrasos primero, y entre iguales quien más carga lleva.
    personas.sort(key=lambda p: (-p["atrasados"], -p["total"], p["nombre"]))

    return {
        "profundo": profundo,
        "personas": personas,
        "resumen": {
            "personas": len(personas),
            "total": total,
            "atrasados": atrasados,
            "al_dia": total - atrasados,
            "sin_nada": sum(1 for p in personas if p["total"] == 0),
            "con_atraso": sum(1 for p in personas if p["atrasados"]),
        },
    }
