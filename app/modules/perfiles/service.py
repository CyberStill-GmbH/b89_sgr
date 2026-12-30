"""
Detalle y aprobación de los perfiles del sistema.

Es el mismo control que la matriz de accesos, aplicado al propio SGR: qué pantallas ve cada
perfil, si puede leer o modificar, quién aprobó ese alcance y quién lo ejecutó.

## Tres cosas que este módulo responde y antes no se podían responder

**Qué alcance tiene un perfil, pantalla por pantalla.** El constructor de roles ya permitía
definirlo, pero no había una vista que lo mostrara completo para revisarlo o anexarlo a un acta.

**Quién aprobó ese alcance y quién lo ejecutó.** Son dos personas distintas a propósito: que
quien autoriza un cambio de privilegios sea quien lo aplica es lo que una revisión de accesos
busca detectar.

**Si el perfil sigue siendo el que se aprobó.** Cada aprobación guarda la instantánea de los
permisos de ese momento. Comparándola con los actuales se detecta el perfil al que alguien añadió
una pantalla después de aprobarlo, que es el hallazgo que motiva tener este registro.

## Por qué el perfil administrador queda fuera

Tiene todos los permisos por construcción, así que detallar su alcance es enumerar el sistema
completo y aprobar «todo» no dice nada. Lo que sí importa de ese perfil es **quién lo tiene**, y
eso se ve en la pantalla de usuarios.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.domain.models import AprobacionPerfil, Evidencia, Rol, Usuario

TIPOS = ("Aprobación", "Modificación", "Revisión")


def es_administrativo(rol: Rol) -> bool:
    """
    Si el rol concede la administración del sistema.

    Se identifica por lo que hace y no por su nombre, igual que en el resto del sistema: un rol
    llamado «Soporte TI» con permiso de administrar usuarios es administrativo aunque no se
    llame así.
    """
    return security.es_rol_de_administracion(list(rol.permisos or []))


def detalle(db: Session, rol: Rol) -> dict:
    """
    El alcance del perfil pantalla por pantalla, con su historial de aprobación.

    Se devuelven las pantallas en el orden en que aparecen en el menú, incluidas las que el
    perfil no ve: una revisión necesita comprobar que ciertas pantallas estén **fuera** del
    alcance, y una lista que solo muestre lo concedido no permite verificarlo.
    """
    niveles = security.pantallas_de_permisos(list(rol.permisos or []))
    pantallas = []
    for pantalla in security.PANTALLAS:
        nivel = niveles.get(pantalla["clave"], "ninguno")
        pantallas.append({
            "clave": pantalla["clave"],
            "nombre": pantalla["nombre"],
            "descripcion": pantalla["descripcion"],
            "nivel": nivel,
            "permisos_lectura": list(pantalla["lectura"]),
            "permisos_escritura": list(pantalla["escritura"]),
        })

    historial = list(db.execute(
        select(AprobacionPerfil)
        .where(AprobacionPerfil.rol_id == rol.id)
        .order_by(AprobacionPerfil.fecha_aprobacion.desc(), AprobacionPerfil.id.desc())
    ).scalars().all())

    ultima = historial[0] if historial else None
    desvio = _desvio(rol, ultima)

    return {
        "rol_id": rol.id,
        "nombre": rol.nombre,
        "descripcion": rol.descripcion,
        "del_sistema": rol.del_sistema,
        "administrativo": es_administrativo(rol),
        "usuarios": len(rol.usuarios or []),
        "pantallas": pantallas,
        "resumen": {
            "con_escritura": sum(1 for p in pantallas if p["nivel"] == "escritura"),
            "solo_lectura": sum(1 for p in pantallas if p["nivel"] == "lectura"),
            "sin_acceso": sum(1 for p in pantallas if p["nivel"] == "ninguno"),
            "total_pantallas": len(pantallas),
        },
        "aprobacion_vigente": _como_dict(db, ultima) if ultima else None,
        "historial": [_como_dict(db, x) for x in historial],
        "desvio": desvio,
    }


def _desvio(rol: Rol, ultima: AprobacionPerfil | None) -> dict:
    """
    Compara los permisos actuales con los de la última aprobación.

    Es la pregunta que hace útil este registro. Un perfil al que alguien añadió una pantalla
    después de aprobarlo se ve igual que uno intacto si no se guarda lo que se aprobó.
    """
    actuales = set(rol.permisos or [])
    if ultima is None:
        return {
            "sin_aprobacion": True,
            "coincide": False,
            "añadidos": [],
            "retirados": [],
            "lectura": (
                "El perfil no tiene ninguna aprobación registrada. No es que se haya "
                "modificado: es que nunca se documentó quién autorizó su alcance."
            ),
        }

    aprobados = set(ultima.permisos_aprobados or [])
    añadidos = sorted(actuales - aprobados)
    retirados = sorted(aprobados - actuales)
    coincide = not añadidos and not retirados

    if coincide:
        lectura = (
            f"El alcance actual es el aprobado el {ultima.fecha_aprobacion:%d/%m/%Y} por "
            f"{ultima.aprobado_por}."
        )
    else:
        partes = []
        if añadidos:
            partes.append(f"se añadieron {len(añadidos)} permiso(s)")
        if retirados:
            partes.append(f"se retiraron {len(retirados)}")
        lectura = (
            f"El alcance cambió después de la aprobación del "
            f"{ultima.fecha_aprobacion:%d/%m/%Y}: " + " y ".join(partes)
            + ". Registra la modificación con quién la autorizó, o devuelve el perfil a lo "
            "aprobado."
        )

    return {
        "sin_aprobacion": False,
        "coincide": coincide,
        "añadidos": añadidos,
        "retirados": retirados,
        "lectura": lectura,
    }


def _como_dict(db: Session, registro: AprobacionPerfil) -> dict:
    tiene = db.execute(
        select(Evidencia.id).where(
            Evidencia.entidad == "aprobacion_perfil",
            Evidencia.entidad_id == registro.id,
        ).limit(1)
    ).scalar_one_or_none()
    return {
        "id": registro.id,
        "tipo": registro.tipo,
        "aprobado_por": registro.aprobado_por,
        "fecha_aprobacion": registro.fecha_aprobacion,
        "ejecutado_por": registro.ejecutado_por,
        "fecha_ejecucion": registro.fecha_ejecucion,
        "referencia": registro.referencia,
        "observaciones": registro.observaciones,
        "permisos_aprobados": list(registro.permisos_aprobados or []),
        "registrado_por": registro.registrado_por,
        "registrado_en": registro.creado_en,
        "tiene_evidencia": tiene is not None,
        # Que quien aprueba y quien ejecuta sean la misma persona es un hallazgo de segregación
        # de funciones, así que se señala en lugar de dejarlo a la vista de quien compare.
        "misma_persona_aprueba_y_ejecuta": bool(
            registro.ejecutado_por
            and registro.aprobado_por.strip().lower() == registro.ejecutado_por.strip().lower()
        ),
    }


def registrar_aprobacion(db: Session, rol: Rol, datos: dict, autor: Usuario) -> AprobacionPerfil:
    """
    Anota la aprobación del alcance actual del perfil.

    La instantánea se toma **en este momento**, de los permisos vigentes: es lo que se está
    aprobando. Si el rol cambia después, la comparación lo detectará.
    """
    if es_administrativo(rol):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": f"El perfil «{rol.nombre}» concede la administración del sistema.",
                "detalles": [
                    "Un perfil administrativo tiene todos los permisos por construcción, así "
                    "que aprobar «todo» no documenta nada.",
                    "Lo que conviene controlar de ese perfil es quién lo tiene, y eso se ve en "
                    "la pantalla de usuarios.",
                ],
            },
        )

    if datos["tipo"] not in TIPOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El tipo debe ser uno de: {', '.join(TIPOS)}.",
        )
    if datos["fecha_aprobacion"] > date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de aprobación no puede ser futura.",
        )
    if datos.get("fecha_ejecucion") and datos["fecha_ejecucion"] < datos["fecha_aprobacion"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "La ejecución no puede ser anterior a la aprobación.",
                "detalles": [
                    "Si el cambio se aplicó antes de autorizarlo, eso es lo que hay que "
                    "documentar en las observaciones: es un hallazgo, no una fecha que corregir.",
                ],
            },
        )

    registro = AprobacionPerfil(
        rol_id=rol.id,
        tipo=datos["tipo"],
        aprobado_por=datos["aprobado_por"].strip(),
        fecha_aprobacion=datos["fecha_aprobacion"],
        ejecutado_por=(datos.get("ejecutado_por") or "").strip() or None,
        fecha_ejecucion=datos.get("fecha_ejecucion"),
        referencia=datos.get("referencia"),
        observaciones=datos.get("observaciones"),
        permisos_aprobados=sorted(rol.permisos or []),
        registrado_por=autor.usuario,
    )
    db.add(registro)
    db.flush()
    return registro


def panorama(db: Session) -> dict:
    """
    Todos los perfiles con su estado de aprobación, para ver de una vez dónde están los huecos.

    Es la vista que pide una revisión: no el detalle de un perfil, sino cuáles no tienen
    aprobación y cuáles cambiaron después de aprobarse.
    """
    roles = list(db.execute(select(Rol).order_by(Rol.nombre)).scalars().all())
    filas = []
    for rol in roles:
        administrativo = es_administrativo(rol)
        if administrativo:
            filas.append({
                "rol_id": rol.id, "nombre": rol.nombre, "administrativo": True,
                "del_sistema": rol.del_sistema, "usuarios": len(rol.usuarios or []),
                "con_escritura": None, "estado": "No aplica",
                "lectura": "Perfil administrativo: tiene todos los permisos por construcción.",
                "tiene_evidencia": None, "fecha_aprobacion": None, "aprobado_por": None,
            })
            continue

        d = detalle(db, rol)
        vigente = d["aprobacion_vigente"]
        if d["desvio"]["sin_aprobacion"]:
            estado = "Sin aprobación"
        elif not d["desvio"]["coincide"]:
            estado = "Cambió tras aprobarse"
        else:
            estado = "Conforme"
        filas.append({
            "rol_id": rol.id,
            "nombre": rol.nombre,
            "administrativo": False,
            "del_sistema": rol.del_sistema,
            "usuarios": d["usuarios"],
            "con_escritura": d["resumen"]["con_escritura"],
            "solo_lectura": d["resumen"]["solo_lectura"],
            "estado": estado,
            "lectura": d["desvio"]["lectura"],
            "tiene_evidencia": vigente["tiene_evidencia"] if vigente else False,
            "fecha_aprobacion": vigente["fecha_aprobacion"] if vigente else None,
            "aprobado_por": vigente["aprobado_por"] if vigente else None,
            "misma_persona": vigente["misma_persona_aprueba_y_ejecuta"] if vigente else False,
        })

    revisables = [f for f in filas if not f["administrativo"]]
    return {
        "perfiles": filas,
        "resumen": {
            "total": len(filas),
            "administrativos": sum(1 for f in filas if f["administrativo"]),
            "revisables": len(revisables),
            "conformes": sum(1 for f in revisables if f["estado"] == "Conforme"),
            "sin_aprobacion": sum(1 for f in revisables if f["estado"] == "Sin aprobación"),
            "cambiaron_tras_aprobarse": sum(
                1 for f in revisables if f["estado"] == "Cambió tras aprobarse"),
            "sin_evidencia": sum(
                1 for f in revisables
                if f["estado"] != "Sin aprobación" and not f["tiene_evidencia"]),
            "misma_persona_aprueba_y_ejecuta": sum(
                1 for f in revisables if f.get("misma_persona")),
        },
    }
