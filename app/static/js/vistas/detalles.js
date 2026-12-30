/* Detalle de un control, un plan de acción o un evento de pérdida.

   Se abre al pulsar la fila, con todos los campos que la tabla no puede mostrar y las acciones que
   corresponden. Es un diálogo y no una pantalla propia por una razón concreta: quien revisa una
   lista quiere ver un registro y volver a la lista, y una ruta nueva obligaría a navegar y
   regresar perdiendo los filtros que tenía puestos.

   Las acciones se separan según lo que hacen, no según quién las pide:

   · **Registrar** —evaluar un control, reportar el avance de un plan, cerrar un evento— añade
     información. La ve quien tiene el nivel de registro.
   · **Modificar** cambia lo que ya está registrado. Solo la ve quien tiene escritura.

   Sin esa separación, para que alguien pudiera reportar cómo va su plan habría que darle también
   la posibilidad de cambiarle el alcance. */

import { api, puede } from '../api.js';
import { panelTareas } from './tareas.js';
import {
  cerrarDialogo, chip, cuadro, dialogo, fecha, fechaHora, n, notaError, pct, progreso, score,
  soles, tarjeta,
} from '../ui.js';

function dato(etiqueta, valor, apunte) {
  return n('div', { clase: 'dato-detalle' }, [
    n('div', { clase: 'rotulo', texto: etiqueta }),
    n('div', { texto: (valor === null || valor === undefined || valor === '') ? '—' : String(valor) }),
    apunte ? n('div', { clase: 'sub', texto: apunte }) : null,
  ]);
}

function pie(acciones) {
  return [
    n('button', { clase: 'boton', texto: 'Cerrar',
                  onClick: () => cerrarDialogo({ forzar: true }) }),
    ...acciones.filter(Boolean),
  ];
}

/* Envuelve una acción para que cierre el detalle antes de abrir su propio diálogo: dos diálogos
   apilados obligan a resolver qué pasa al cerrar el de arriba, y la respuesta nunca es obvia. */
function encadenar(fn) {
  return () => { cerrarDialogo({ forzar: true }); fn(); };
}

/* ── Control ──────────────────────────────────────────────────────────────── */

export function dialogoDetalleControl(control, acciones = {}) {
  const evaluado = control.solidez !== null && control.solidez !== undefined;

  dialogo({
    titulo: `${control.codigo} — ${control.nombre}`,
    ancho: true,
    contenido: n('div', {}, [
      evaluado
        ? n('div', { clase: 'aviso-forma dato' }, [
            n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                       texto: `Solidez ${pct(control.solidez)}`
                            + (control.efectividad ? `  ·  ${control.efectividad}` : '') }),
            n('div', { texto: `Evaluado el ${fecha(control.fecha_ultima_evaluacion)}`
                            + (control.evaluado_por ? ` por ${control.evaluado_por}` : '')
                            + (control.fecha_proxima_evaluacion
                                ? `. Próxima evaluación: ${fecha(control.fecha_proxima_evaluacion)}.`
                                : '.') }),
          ])
        : n('div', { clase: 'aviso-forma alerta' }, [
            n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                       texto: 'Sin evaluar' }),
            n('div', { texto: 'Un control sin evaluar no reduce el riesgo residual: el sistema '
                            + 'lo cuenta como si no existiera hasta que alguien lo califique.' }),
          ]),

      n('div', { clase: 'rejilla-detalle' }, [
        dato('Tipo', control.tipo),
        dato('Naturaleza', control.naturaleza),
        dato('Frecuencia', control.frecuencia),
        dato('Estado', control.activo === false ? 'Inactivo' : (control.estado || 'Vigente')),
        dato('Responsable', control.responsable, control.correo_responsable || ''),
        dato('Diseño', control.nivel_diseno ? pct(control.nivel_diseno) : null),
        dato('Ejecución', control.nivel_ejecucion ? pct(control.nivel_ejecucion) : null),
        dato('Registrado', fechaHora(control.creado_en)),
      ]),

      control.descripcion
        ? n('div', { estilo: 'margin-top:16px' }, [
            n('div', { clase: 'rotulo', texto: 'Descripción' }),
            n('p', { estilo: 'margin:3px 0 0', texto: control.descripcion }),
          ])
        : null,
      control.evidencia_esperada
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Evidencia esperada' }),
            n('p', { estilo: 'margin:3px 0 0', texto: control.evidencia_esperada }),
          ])
        : null,
    ]),
    acciones: pie([
      /* Evaluar es registrar: añade una calificación fechada. La ve quien tiene ese nivel. */
      puede('control:evaluar') && acciones.evaluar
        ? n('button', { clase: 'boton', texto: evaluado ? 'Reevaluar' : 'Evaluar',
                        onClick: encadenar(acciones.evaluar) })
        : null,
      acciones.evidencia
        ? n('button', { clase: 'boton', texto: 'Evidencia',
                        onClick: encadenar(acciones.evidencia) })
        : null,
      /* Modificar cambia lo registrado: solo con escritura. */
      puede('control:editar') && acciones.modificar
        ? n('button', { clase: 'boton principal', texto: 'Modificar',
                        onClick: encadenar(acciones.modificar) })
        : null,
    ]),
  });
}

/* ── Plan de acción ───────────────────────────────────────────────────────── */

export function dialogoDetallePlan(plan, acciones = {}) {
  const atrasado = plan.dias_restantes !== undefined && plan.dias_restantes !== null
    && plan.dias_restantes < 0 && plan.estado !== 'Cerrado';

  /* Las tareas del plan. Mientras no haya ninguna, el avance se reporta a mano; en cuanto
     existe la primera, el porcentaje sale de cuántas están hechas y el reporte manual se
     bloquea. El panel lo dice, para que el cambio no sorprenda a nadie. */
  const tareas = panelTareas({ plan_id: plan.id }, {
    editable: puede('plan:editar') && plan.estado !== 'Cerrado',
    alCambiar: acciones.refrescar,
  });

  dialogo({
    titulo: `${plan.codigo} — plan de acción`,
    ancho: true,
    contenido: n('div', {}, [
      n('div', { clase: atrasado ? 'aviso-forma alerta' : 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:6px',
                   texto: `${plan.estado || 'En curso'} · ${plan.avance || 0} % de avance` }),
        progreso(plan.avance || 0),
        atrasado
          ? n('div', { estilo: 'margin-top:6px',
                       texto: `El compromiso venció el ${fecha(plan.fecha_compromiso)}.` })
          : null,
      ]),

      n('div', { clase: 'rejilla-detalle' }, [
        dato('Origen', plan.origen),
        dato('Prioridad', plan.prioridad),
        dato('Responsable', plan.responsable, plan.correo_responsable || ''),
        dato('Inicio', plan.fecha_inicio ? fecha(plan.fecha_inicio) : null),
        dato('Compromiso', fecha(plan.fecha_compromiso)),
        dato('Cierre real', plan.fecha_cierre_real ? fecha(plan.fecha_cierre_real) : null),
        dato('Reprogramaciones', plan.replanteos ?? 0,
             plan.replanteos ? 'Cada reprogramación queda registrada' : ''),
        dato('Validado por', plan.validado_por,
             plan.fecha_validacion ? `El ${fecha(plan.fecha_validacion)}` : ''),
      ]),

      n('div', { estilo: 'margin-top:16px' }, [
        n('div', { clase: 'rotulo', texto: 'Acción comprometida' }),
        n('p', { estilo: 'margin:3px 0 0', texto: plan.accion || '—' }),
      ]),
      plan.conclusion
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Conclusión al cerrar' }),
            n('p', { estilo: 'margin:3px 0 0', texto: plan.conclusion }),
          ])
        : null,

      n('div', { estilo: 'margin-top:18px' }, [tareas]),
    ]),
    acciones: pie([
      /* Reportar el avance es registrar: tiene su propio permiso desde que se separó de la
         edición, así que quien solo registra puede decir cómo va su plan sin poder cambiarlo. */
      puede('plan:avanzar') && acciones.avance && plan.estado !== 'Cerrado'
        ? n('button', { clase: 'boton', texto: 'Reportar avance',
                        onClick: encadenar(acciones.avance) })
        : null,
      acciones.evidencia
        ? n('button', { clase: 'boton', texto: 'Evidencia',
                        onClick: encadenar(acciones.evidencia) })
        : null,
      puede('plan:validar') && acciones.cerrar
        && (plan.avance || 0) >= 100 && plan.estado !== 'Cerrado'
        ? n('button', { clase: 'boton', texto: 'Cerrar el plan',
                        onClick: encadenar(acciones.cerrar) })
        : null,
      puede('plan:editar') && acciones.modificar
        ? n('button', { clase: 'boton principal', texto: 'Modificar',
                        onClick: encadenar(acciones.modificar) })
        : null,
    ]),
  });
}

/* ── Evento de pérdida ────────────────────────────────────────────────────── */

export function dialogoDetalleEvento(evento, acciones = {}) {
  dialogo({
    titulo: `${evento.codigo} — ${evento.titulo}`,
    ancho: true,
    contenido: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: `Pérdida neta ${soles(evento.perdida_neta || 0)}`
                        + (evento.severidad ? `  ·  ${evento.severidad}` : '') }),
        n('div', { texto: `Bruta ${soles(evento.perdida_bruta || 0)}`
                        + `, recuperado ${soles(evento.recuperacion || 0)}`
                        + (evento.perdida_potencial
                            ? `, evitado ${soles(evento.perdida_potencial)}` : '')
                        + '.' }),
      ]),

      n('div', { clase: 'rejilla-detalle' }, [
        dato('Estado', evento.estado),
        dato('Tipo de evento', evento.tipo_evento),
        dato('Factor', evento.factor_ro),
        dato('Ocurrencia', fecha(evento.fecha_ocurrencia)),
        dato('Descubrimiento', evento.fecha_descubrimiento
          ? fecha(evento.fecha_descubrimiento) : null,
          'La diferencia con la ocurrencia mide cuánto tardó en detectarse'),
        dato('Contabilización', evento.fecha_contabilizacion
          ? fecha(evento.fecha_contabilizacion) : null),
        dato('Cierre', evento.fecha_cierre ? fecha(evento.fecha_cierre) : null),
        dato('Reportado a la SBS', evento.reportado_sbs ? 'Sí' : 'No'),
        dato('Reportado por', evento.reportado_por),
      ]),

      evento.descripcion
        ? n('div', { estilo: 'margin-top:16px' }, [
            n('div', { clase: 'rotulo', texto: 'Qué ocurrió' }),
            n('p', { estilo: 'margin:3px 0 0', texto: evento.descripcion }),
          ])
        : null,
      evento.causa_raiz
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Causa raíz' }),
            n('p', { estilo: 'margin:3px 0 0', texto: evento.causa_raiz }),
          ])
        : n('p', { clase: 'aviso-forma alerta', estilo: 'margin-top:14px',
                   texto: 'Sin causa raíz registrada. Un evento sin causa no permite corregir '
                        + 'nada: es el dato que convierte una pérdida en aprendizaje.' }),
      evento.leccion_aprendida
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Lección aprendida' }),
            n('p', { estilo: 'margin:3px 0 0', texto: evento.leccion_aprendida }),
          ])
        : null,
    ]),
    acciones: pie([
      acciones.evidencia
        ? n('button', { clase: 'boton', texto: 'Evidencia',
                        onClick: encadenar(acciones.evidencia) })
        : null,
      puede('evento:cerrar') && acciones.cerrar && evento.estado !== 'Cerrado'
        ? n('button', { clase: 'boton', texto: 'Cerrar el evento',
                        onClick: encadenar(acciones.cerrar) })
        : null,
      puede('evento:editar') && acciones.modificar
        ? n('button', { clase: 'boton principal', texto: 'Modificar',
                        onClick: encadenar(acciones.modificar) })
        : null,
    ]),
  });
}
