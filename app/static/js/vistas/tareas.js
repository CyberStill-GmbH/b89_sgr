/* Panel de tareas. Se usa igual dentro de un plan de acción y dentro de un proyecto: lo único
   que cambia es de quién cuelgan.

   Por qué la tarea se marca desde acá y no desde un formulario: marcar «hecha» es el gesto más
   frecuente del módulo —varias veces por semana, por persona— y obligar a abrir un diálogo
   para eso hace que la gente deje de registrarlo, con lo que el avance del plan vuelve a ser
   una cifra tecleada de memoria, que es justo lo que este diseño elimina. */

import { api, puede } from '../api.js';
import {
  aNumeros, campo, camposResponsable, cargando, chip, confirmar, cuadro, cuentasAsignables,
  bloqueError, dialogoForma, entrada, area, entero, fecha, lista, n, nota, notaError, pct,
  vistaVacia,
} from '../ui.js';

const ESTADOS = ['Pendiente', 'En curso', 'Hecha', 'Cancelada'];

/* `padre` es { plan_id } o { proyecto_id }. `alCambiar` se llama cuando algo se movió, para
   que quien contiene el panel refresque su avance —que acaba de cambiar—. */
export function panelTareas(padre, opciones = {}) {
  const puedeEditar = opciones.editable !== false;
  const zona = n('div');

  async function pintar() {
    zona.replaceChildren(cargando());
    let tareas;
    try {
      tareas = await api.obtener('/api/tareas', padre);
    } catch (e) { zona.replaceChildren(n('div', { clase: 'nota falla' }, [
      n('span', { texto: (e && e.message) || 'No se pudieron cargar las tareas.' })])); return; }

    const vivas = tareas.filter(t => t.estado !== 'Cancelada');
    const hechas = vivas.filter(t => t.estado === 'Hecha').length;

    const partes = [
      n('div', { clase: 'tareas-alto' }, [
        n('span', {
          clase: 'rotulo',
          texto: vivas.length
            ? `Tareas — ${hechas} de ${vivas.length} hechas (${pct(vivas.length ? hechas * 100 / vivas.length : 0, 0)})`
            : 'Tareas',
        }),
        puedeEditar
          ? n('div', { estilo: 'display:flex;gap:6px' }, [
              n('button', {
                clase: 'boton menudo', texto: 'Añadir tarea',
                onClick: () => dialogoTarea(null, padre, refrescar),
              }),
              n('button', {
                clase: 'boton menudo', texto: 'Repetitiva…',
                onClick: () => dialogoPeriodica(padre, refrescar),
              }),
            ])
          : null,
      ]),
    ];

    if (!tareas.length) {
      partes.push(n('p', { clase: 'apunte', estilo: 'margin:0' }, [
        n('span', {
          texto: padre.plan_id
            ? 'Sin tareas. Mientras no las haya, el avance de este plan se reporta a mano. '
            + 'En cuanto añadas la primera, el porcentaje pasa a salir de cuántas están hechas.'
            : 'Sin tareas sueltas. Son el trabajo del proyecto que no llegó a ser un '
            + 'compromiso formal ante nadie.',
        }),
      ]));
    } else {
      partes.push(n('ul', { clase: 'lista-tareas' }, tareas.map(t => filaTarea(t, refrescar, puedeEditar))));
    }

    zona.replaceChildren(...partes.filter(Boolean));
  }

  async function refrescar() {
    await pintar();
    if (opciones.alCambiar) await opciones.alCambiar();
  }

  function filaTarea(t, alCambiar, editable) {
    const resuelta = t.estado === 'Hecha' || t.estado === 'Cancelada';

    const casilla = n('input', {
      type: 'checkbox',
      checked: t.estado === 'Hecha' ? 'checked' : null,
      disabled: !editable || t.estado === 'Cancelada' ? '' : null,
      'aria-label': `Marcar «${t.titulo}» como hecha`,
    });
    casilla.addEventListener('change', async () => {
      const destino = casilla.checked ? 'Hecha' : 'Pendiente';
      casilla.disabled = true;
      try {
        await api.ajustar(`/api/tareas/${t.id}`, { estado: destino });
        await alCambiar();
      } catch (e) {
        // La casilla vuelve a su sitio: dejarla marcada haría creer que se guardó.
        casilla.checked = !casilla.checked;
        casilla.disabled = false;
        notaError(e);
      }
    });

    return n('li', {
      clase: 'tarea' + (resuelta ? ' resuelta' : '') + (t.vencida ? ' vencida' : ''),
    }, [
      casilla,
      n('div', { clase: 'tarea-cuerpo' }, [
        n('div', { clase: 'tarea-titulo', texto: t.titulo }),
        n('div', { clase: 'tarea-datos' }, [
          t.responsable_nombre ? n('span', { texto: t.responsable_nombre }) : null,
          t.fecha_limite
            ? n('span', {
                clase: t.vencida ? 'alerta' : '',
                texto: (t.vencida ? 'Venció el ' : 'Hasta el ') + fecha(t.fecha_limite),
              })
            : null,
          t.estado === 'Cancelada' ? chip('Cancelada') : null,
          /* El distintivo se ve ANTES de intentar marcarla: descubrir que hacía falta un
             archivo justo al marcar es el momento más molesto para enterarse. */
          t.requiere_evidencia ? chip('Requiere evidencia', 'aviso') : null,
          /* La etiqueta del periodo distingue «la revisión de marzo» de «la de abril» en una
             lista donde, si no, se verían como la misma tarea repetida. */
          t.periodo ? chip('Ciclo ' + t.periodo) : null,
        ].filter(Boolean)),
      ]),
      editable
        ? n('div', { clase: 'tarea-acciones' }, [
            n('button', {
              clase: 'boton menudo', texto: 'Editar',
              onClick: () => dialogoTarea(t, padre, alCambiar),
            }),
            n('button', {
              clase: 'boton menudo peligro', texto: 'Quitar',
              onClick: async () => {
                const sigue = await confirmar({
                  titulo: 'Quitar la tarea',
                  mensaje: `«${t.titulo}» se borra de la lista.\n\nEl avance del plan se `
                         + 'recalcula sin ella.',
                  etiqueta: 'Quitar',
                });
                if (!sigue) return;
                try {
                  await api.borrar(`/api/tareas/${t.id}`);
                  await alCambiar();
                } catch (e) { notaError(e); }
              },
            }),
          ])
        : null,
    ].filter(Boolean));
  }

  pintar();
  return zona;
}


export async function dialogoTarea(tarea, padre, alTerminar) {
  const esNueva = !tarea;
  const cuentas = await cuentasAsignables();
  const exige = n('input', {
    type: 'checkbox', name: 'requiere_evidencia',
    checked: tarea?.requiere_evidencia ? 'checked' : null,
  });

  dialogoForma({
    titulo: esNueva ? 'Añadir una tarea' : 'Editar la tarea',
    etiquetaGuardar: esNueva ? 'Añadir' : 'Guardar',
    campos: [
      campo('Qué hay que hacer', entrada('titulo', {
        requerido: true, valor: tarea?.titulo || '',
        pista: 'Ej.: Levantar el inventario de consolas',
      })),
      campo('Detalle', area('descripcion', { valor: tarea?.descripcion || '' })),
      /* El responsable sale del directorio de cuentas, como en riesgos, controles, planes y
         proyectos. Escrito a mano quedaba fuera del vínculo con la cuenta, y entonces la
         persona no veía su tarea en «Mis pendientes» ni recibía los avisos: el nombre estaba
         bien escrito y no servía para nada. */
      campo('Responsable', camposResponsable(
        tarea ? { responsable: tarea.responsable_nombre, responsable_id: tarea.responsable_id }
              : {},
        cuentas,
      )),
      campo('Fecha límite', entrada('fecha_limite', {
        tipo: 'date', valor: tarea?.fecha_limite || '' })),
      esNueva ? null : campo('Estado', lista('estado', ESTADOS, tarea.estado, { vacio: false })),
      campo('Respaldo', n('label', { clase: 'opcion-casilla sencilla' }, [
        exige,
        n('span', { texto: 'Esta tarea requiere evidencia para darse por hecha' }),
      ]),
        'Enciéndelo sólo cuando el cierre tenga que quedar sustentado. Exigir un archivo para '
      + 'todo enseña a subir cualquier cosa con tal de avanzar, y entonces la evidencia deja '
      + 'de probar nada.'),
    ].filter(Boolean),
    alGuardar: async datos => {
      datos.requiere_evidencia = exige.checked;
      aNumeros(datos, ['responsable_id']);
      if (datos.fecha_limite === '') delete datos.fecha_limite;
      if (datos.descripcion === '') delete datos.descripcion;
      if (datos.responsable === '') delete datos.responsable;
      if (esNueva) {
        await api.crear('/api/tareas', { ...datos, ...padre });
        nota('Tarea añadida.');
      } else {
        await api.ajustar(`/api/tareas/${tarea.id}`, datos);
        nota('Tarea actualizada.');
      }
      if (alTerminar) await alTerminar();
    },
  });
}


/* ── El módulo: todas las tareas, fuera de su padre ─────────────────────────

   Hacía falta una pantalla propia. Mientras las tareas sólo se veían entrando al plan o al
   proyecto que las contiene, quedaban invisibles justo para quien más las necesita: alguien
   que tiene ocho tareas repartidas en tres proyectos y ningún permiso sobre la matriz. Esa
   persona tenía que recorrer proyectos ajenos para encontrar lo suyo. */

export async function vistaTareas(inicial = {}) {
  const contenedor = n('div');
  const zona = n('div');
  const puedeEditar = puede('tarea:editar');

  const filtros = {
    mias: inicial.mias === 'true' || inicial.mias === true,
    solo_vencidas: inicial.solo_vencidas === 'true' || inicial.solo_vencidas === true,
    solo_abiertas: inicial.solo_abiertas !== 'false',
    estado: inicial.estado || '',
    texto: '',
  };

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Ejecución' }),
      n('h1', { texto: 'Tareas' }),
      n('p', {
        clase: 'apunte',
        texto: 'Las unidades de ejecución de los planes de acción y los proyectos. Una tarea '
             + 'vale hecha o no hecha, y es lo que mueve el avance del plan que la contiene.',
      }),
    ]),
  ]));

  const barra = n('div', { clase: 'barra-filtros' });
  const buscar = entrada('buscar', { pista: 'Buscar en el título o el detalle' });
  buscar.removeAttribute('name');
  let temporizador = null;
  buscar.addEventListener('input', () => {
    clearTimeout(temporizador);
    temporizador = setTimeout(() => { filtros.texto = buscar.value; cargar(); }, 260);
  });

  function alternador(clave, etiqueta) {
    const b = n('button', {
      clase: 'boton menudo' + (filtros[clave] ? ' activo' : ''),
      texto: etiqueta,
      onClick: () => { filtros[clave] = !filtros[clave]; cargar(); },
    });
    return b;
  }

  function pintarBarra() {
    barra.replaceChildren(
      buscar,
      alternador('mias', 'Sólo las mías'),
      alternador('solo_vencidas', 'Sólo vencidas'),
      alternador('solo_abiertas', 'Sólo abiertas'),
    );
  }

  contenedor.appendChild(barra);
  contenedor.appendChild(zona);

  async function cargar() {
    pintarBarra();
    zona.replaceChildren(cargando());
    let tareas; let resumen;
    try {
      const consulta = { limite: 500 };
      for (const [k, v] of Object.entries(filtros)) if (v) consulta[k] = v;
      [tareas, resumen] = await Promise.all([
        api.obtener('/api/tareas', consulta),
        api.obtener('/api/tareas/resumen'),
      ]);
    } catch (e) { zona.replaceChildren(bloqueError(e)); return; }

    if (!tareas.length) {
      zona.replaceChildren(vistaVacia(
        filtros.mias || filtros.solo_vencidas || filtros.texto
          ? 'Ninguna tarea coincide con lo que buscas.'
          : 'Todavía no hay tareas.',
        filtros.mias || filtros.solo_vencidas || filtros.texto
          ? 'Prueba quitando algún filtro.'
          : 'Las tareas se añaden desde un plan de acción o desde un proyecto: son su forma '
          + 'de ejecutarse.',
        null,
        // Con filtros puestos el vacío es una búsqueda sin resultados, y ahí la mascota
        // celebraría algo que salió mal. Sin filtros, es el vacío inicial.
        (filtros.mias || filtros.solo_vencidas || filtros.texto) ? {} : { mascota: true },
      ));
      return;
    }

    zona.replaceChildren(
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: entero(resumen.abiertas) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Abiertas' }),
        ]),
        n('div', { clase: 'cifrero' + (resumen.vencidas ? ' alerta' : '') }, [
          n('div', { clase: 'valor', texto: entero(resumen.vencidas) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Vencidas' }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: entero(resumen.mias) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'A mi cargo' }),
        ]),
        n('div', { clase: 'cifrero' + (resumen.sin_responsable ? ' aviso' : '') }, [
          n('div', { clase: 'valor', texto: entero(resumen.sin_responsable) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Sin responsable' }),
        ]),
      ]),
      cuadro([
        { titulo: 'Tarea', celda: t => n('div', {}, [
            n('div', { texto: t.titulo }),
            t.requiere_evidencia
              ? n('span', { clase: 'sub', texto: 'Requiere evidencia para darse por hecha' })
              : null,
          ].filter(Boolean)) },
        { titulo: 'Pertenece a', clase: 'codigo',
          orden: t => t.padre_codigo || '',
          celda: t => n('div', {}, [
            n('div', { texto: t.padre_codigo || '—' }),
            n('span', { clase: 'sub', texto: t.padre_tipo || '' }),
          ]) },
        { titulo: 'Responsable', celda: t => t.responsable_nombre || '—' },
        { titulo: 'Fecha límite', clase: 'cifra',
          orden: t => t.fecha_limite || '9999-12-31',
          celda: t => t.fecha_limite
            ? n('span', { clase: t.vencida ? 'alerta' : '', texto: fecha(t.fecha_limite) })
            : '—' },
        { titulo: 'Estado', celda: t => chip(t.estado, t.vencida ? 'alto' : '') },
        ...(puedeEditar ? [{
          titulo: '', clase: 'derecha', ordenable: false,
          celda: t => n('button', {
            clase: 'boton menudo',
            texto: t.estado === 'Hecha' ? 'Reabrir' : 'Marcar hecha',
            onClick: async e => {
              e.stopPropagation();
              try {
                await api.ajustar(`/api/tareas/${t.id}`,
                  { estado: t.estado === 'Hecha' ? 'Pendiente' : 'Hecha' });
                await cargar();
              } catch (err) { notaError(err); }
            },
          }),
        }] : []),
      ], tareas, {
        alPulsar: puedeEditar
          ? t => dialogoTarea(t, t.plan_id ? { plan_id: t.plan_id }
                                           : { proyecto_id: t.proyecto_id }, cargar)
          : null,
      }),
    );
  }

  await cargar();
  return contenedor;
}


/* ── Definir una tarea repetitiva ───────────────────────────────────────────

   Lo que se define acá es la PLANTILLA, no el trabajo. El sistema crea la ocurrencia de cada
   periodo cuando ese periodo abre, y cada una se marca por separado con su propia evidencia.
   Por eso el diálogo pide frecuencia y ventana, no fecha límite: la fecha de cada ocurrencia
   se calcula desde el inicio de su periodo. */

export async function dialogoPeriodica(padre, alTerminar) {
  const cuentas = await cuentasAsignables();
  const exige = n('input', { type: 'checkbox', name: 'requiere_evidencia' });

  dialogoForma({
    titulo: 'Definir una tarea repetitiva',
    ancho: true,
    etiquetaGuardar: 'Definir y generar los ciclos abiertos',
    campos: [
      n('p', { clase: 'apunte' }, [
        n('span', {
          texto: 'Se define una vez y el sistema crea la tarea de cada periodo cuando ese '
               + 'periodo abre. Cada ocurrencia se marca por separado, con su propia fecha y '
               + 'su propia evidencia, así que marcar la de este mes no marca la del '
               + 'siguiente.',
        }),
      ]),
      campo('Qué hay que hacer cada ciclo', entrada('titulo', {
        requerido: true, pista: 'Ej.: Revisar los accesos de la consola de pagos' })),
      campo('Detalle', area('descripcion', {})),
      n('div', { clase: 'fila c2' }, [
        campo('Cada cuánto', lista('frecuencia',
          ['Mensual', 'Trimestral', 'Semestral', 'Anual'], 'Mensual',
          { vacio: false, requerido: true })),
        campo('Días de plazo dentro del ciclo', entrada('dias_de_plazo', {
          tipo: 'number', valor: '10' }),
          'Desde que abre el periodo. Sin esto, cada ocurrencia vencería el día 1 y nacería '
        + 'atrasada.'),
      ]),
      campo('Responsable', camposResponsable({}, cuentas)),
      n('div', { clase: 'fila c2' }, [
        campo('Desde', entrada('desde', { tipo: 'date', requerido: true })),
        campo('Hasta', entrada('hasta', { tipo: 'date' }),
          'Cuándo deja de repetirse. Si se repite indefinidamente, casi siempre no es una '
        + 'tarea sino un CONTROL, y el sistema ya los gestiona con su propia frecuencia y su '
        + 'evaluación de diseño y ejecución.'),
      ]),
      campo('Respaldo', n('label', { clase: 'opcion-casilla sencilla' }, [
        exige,
        n('span', { texto: 'Cada ciclo requiere evidencia para darse por hecho' }),
      ])),
    ],
    alGuardar: async datos => {
      datos.requiere_evidencia = exige.checked;
      aNumeros(datos, ['responsable_id', 'dias_de_plazo']);
      for (const clave of ['hasta', 'descripcion', 'responsable']) {
        if (datos[clave] === '') delete datos[clave];
      }
      const creada = await api.crear('/api/tareas/periodicas', { ...datos, ...padre });
      nota(`Definida. Se generaron ${creada.ciclos_abiertos} ciclo(s) ya abiertos.`);
      if (alTerminar) await alTerminar();
    },
  });
}
