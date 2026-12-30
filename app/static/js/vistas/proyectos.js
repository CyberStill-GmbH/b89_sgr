/* Proyectos: la cartera de iniciativas bajo las que se ejecutan planes de acción.

   Se muestra como tablero y no como lista porque la pregunta que se le hace a una cartera es
   «¿dónde está atascado esto?», y esa pregunta se responde mirando en qué columna se acumulan
   las tarjetas. Una lista ordenada por código obliga a leerla entera para saberlo.

   El avance de cada tarjeta NO viene de un campo: lo calcula el servidor sobre los planes que
   contiene. Por eso acá no hay forma de escribirlo, y es a propósito: un proyecto al 80 % con
   sus planes al 30 % es un reporte que nadie puede sustentar ante el Comité. */

import { api, puede } from '../api.js';
import { panelTareas } from './tareas.js';
import {
  aNumeros, area, campo, cargando, chip, confirmar, cuadro, cuentasAsignables, dialogo,
  entero, entrada, fecha, hoy, lista, n, nota, notaError, bloqueError, pct, progreso, soles,
  vistaVacia, camposResponsable, dialogoForma, cerrarDialogo, mascotaVacia,
} from '../ui.js';

/* El orden de las columnas es el del ciclo de vida, no alfabético: se lee de izquierda a
   derecha como avanza el trabajo. «Cancelado» va al final y aparte, porque no es una etapa
   por la que se pase sino una salida. */
/* Entrar o salir de estos dos estados exige un motivo escrito. Son las dos únicas
   transiciones del tablero que no se hacen arrastrando sin más: cerrar dice que la entidad
   dejó de trabajar en el proyecto —y si trataba riesgos, esos riesgos quedan sin tratar—, y
   reabrir dice que el cierre anterior fue incorrecto. Las dos razones se pierden para
   siempre si nadie las escribe en el momento. */
const TERMINALES = ['Cerrado', 'Cancelado'];

const COLUMNAS = [
  { clave: 'Planificado',  tono: 'neutro' },
  { clave: 'En ejecución', tono: 'curso'  },
  { clave: 'En pausa',     tono: 'pausa'  },
  { clave: 'Cerrado',      tono: 'cierre' },
  { clave: 'Cancelado',    tono: 'baja'   },
];

/* Pide el motivo y devuelve el cuerpo del PATCH, o null si la persona se arrepintió.
   Se resuelve como promesa para que quien arrastra pueda revertir la tarjeta si cancela. */
function pedirMotivo(proyecto, destino) {
  const entrando = TERMINALES.includes(destino);
  const campoMotivo = area(entrando ? 'conclusion' : 'motivo_reapertura', {
    requerido: true,
    pista: entrando
      ? 'Ej.: Se completó el despliegue en las cuatro consolas y se verificó con el piloto.'
      : 'Ej.: Auditoría detectó que dos consolas quedaron fuera del alcance original.',
  });

  return new Promise(resolver => {
    let resuelto = false;
    dialogoForma({
      titulo: entrando
        ? `${proyecto.codigo} → ${destino}`
        : `Reabrir ${proyecto.codigo}`,
      etiquetaGuardar: entrando ? `Pasar a ${destino}` : 'Reabrir el proyecto',
      campos: [
        n('p', {
          clase: 'apunte',
          texto: entrando
            ? (destino === 'Cerrado'
                ? 'No es lo mismo cerrar porque se cumplió el objetivo que cerrar porque se '
                + 'quedó sin presupuesto. Si el proyecto trataba riesgos, quien lo revise '
                + 'después necesita saber cuál de las dos cosas pasó.'
                : 'Cancelar deja sin tratar los riesgos que el proyecto atendía. El motivo '
                + 'distingue una decisión de un abandono.')
            : `El proyecto estaba en «${proyecto.estado}». Reabrirlo dice que ese cierre fue `
            + 'incorrecto o que apareció trabajo no previsto, y queda contado en la ficha.',
        }),
        campo(entrando ? 'Motivo' : 'Por qué se reabre', campoMotivo),
      ],
      alGuardar: async datos => {
        const texto = (datos.conclusion || datos.motivo_reapertura || '').trim();
        if (texto.length < 15) {
          throw new Error('Escribe una frase, no una palabra: es lo que responde la '
                        + 'pregunta de una revisión meses después.');
        }
        resuelto = true;
        resolver({ estado: destino, ...datos });
      },
      alCerrar: () => { if (!resuelto) resolver(null); },
    });
  });
}

/* Mueve un proyecto de columna. Devuelve true si el cambio quedó guardado. */
async function moverProyecto(proyecto, destino) {
  if (destino === proyecto.estado) return false;

  const cruzaTerminal =
    TERMINALES.includes(destino) || TERMINALES.includes(proyecto.estado);

  let cuerpo = { estado: destino };
  if (cruzaTerminal) {
    cuerpo = await pedirMotivo(proyecto, destino);
    if (!cuerpo) return false;   // se arrepintió: la tarjeta vuelve a su sitio
  }

  try {
    await api.ajustar(`/api/proyectos/${proyecto.id}`, cuerpo);
    nota(`${proyecto.codigo} → ${destino}.`);
    return true;
  } catch (e) {
    notaError(e);
    return false;
  }
}

function tarjetaProyecto(p, alCambiar) {
  const abiertos = (p.planes || []).filter(
    x => x.estado !== 'Cerrado' && x.estado !== 'Desestimado'
  ).length;

  const arrastrable = puede('proyecto:editar');

  return n('article', {
    clase: 'kanban-ficha' + (p.vencido ? ' vencida' : '')
         + (arrastrable ? ' movible' : ''),
    tabindex: '0',
    role: 'button',
    draggable: arrastrable ? 'true' : null,
    'data-id': String(p.id),
    onDragStart: e => {
      e.dataTransfer.setData('text/plain', String(p.id));
      e.dataTransfer.effectAllowed = 'move';
      e.currentTarget.classList.add('arrastrando');
    },
    onDragEnd: e => e.currentTarget.classList.remove('arrastrando'),
    onClick: () => dialogoDetalle(p, alCambiar),
    onKeyDown: e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); dialogoDetalle(p, alCambiar); }
    },
  }, [
    n('div', { clase: 'kanban-ficha-alto' }, [
      n('span', { clase: 'cifra', texto: p.codigo }),
      p.prioridad === 'Alta'
        ? n('span', { clase: 'chip alto', texto: 'Alta' })
        : null,
    ]),
    n('h3', { texto: p.nombre }),

    /* El avance va con su barra porque un número suelto no dice si 40 % es mucho o poco a
       estas alturas del proyecto; junto a la fecha de fin sí lo dice.

       Un proyecto sin planes NO muestra 0 %: mostraría una barra vacía que se lee como
       fracaso cuando lo que pasa es que su cartera todavía no existe. Son cosas distintas
       y la barra no sabe distinguirlas, así que en ese caso no se dibuja. */
    (p.planes || []).length
      ? n('div', { clase: 'kanban-avance' }, [
          progreso(p.avance),
          n('span', { clase: 'cifra', texto: pct(p.avance, 0) }),
        ])
      : n('div', { clase: 'kanban-sincartera', texto: 'Sin planes que medir' }),

    n('div', { clase: 'kanban-pie' }, [
      n('span', {
        texto: abiertos
          ? `${abiertos} plan${abiertos === 1 ? '' : 'es'} abierto${abiertos === 1 ? '' : 's'}`
          : (p.planes || []).length ? 'Cartera cerrada' : 'Sin planes todavía',
      }),
      p.planes_vencidos
        ? n('span', { clase: 'kanban-alerta', texto: `${p.planes_vencidos} vencido(s)` })
        : null,
    ]),

    p.fecha_fin_prevista
      ? n('div', {
          clase: 'kanban-fecha' + (p.vencido ? ' alerta' : ''),
          texto: (p.vencido ? 'Venció el ' : 'Hasta el ') + fecha(p.fecha_fin_prevista),
        })
      : null,

    p.responsable_nombre
      ? n('div', { clase: 'kanban-quien', texto: p.responsable_nombre })
      : null,
  ]);
}

function columna(def, proyectos, alCambiar) {
  const suyos = proyectos.filter(p => p.estado === def.clave);
  const porId = new Map(proyectos.map(p => [p.id, p]));

  return n('section', {
    clase: 'kanban-columna tono-' + def.tono,
    onDragOver: e => {
      if (!puede('proyecto:editar')) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      e.currentTarget.classList.add('recibiendo');
    },
    onDragLeave: e => {
      // Sólo al salir de la columna entera, no al pasar sobre una tarjeta de dentro.
      if (!e.currentTarget.contains(e.relatedTarget)) {
        e.currentTarget.classList.remove('recibiendo');
      }
    },
    onDrop: async e => {
      e.preventDefault();
      e.currentTarget.classList.remove('recibiendo');
      const proyecto = porId.get(Number(e.dataTransfer.getData('text/plain')));
      if (!proyecto) return;
      if (await moverProyecto(proyecto, def.clave)) await alCambiar();
    },
  }, [
    n('header', {}, [
      n('span', { clase: 'rotulo', texto: def.clave }),
      n('span', { clase: 'kanban-cuenta', texto: entero(suyos.length) }),
    ]),
    n('div', { clase: 'kanban-pila' },
      suyos.length
        ? suyos.map(p => tarjetaProyecto(p, alCambiar))
        /* Una columna vacía se dice con una línea y no con una tarjeta de invitación: el
           tablero se lee de un vistazo y cinco invitaciones lo llenarían de ruido. */
        : [n('p', { clase: 'kanban-nada', texto: '—' })]
    ),
  ]);
}

export async function vistaProyectos(inicial = {}) {
  const contenedor = n('div');
  const zona = n('div');
  /* El tablero enlaza acotado —«los que pasaron su fecha»— y la vista tiene que llegar así.
     Una cifra que lleva a la lista completa obliga a buscar a mano lo que la cifra ya contó. */
  const soloVencidos = inicial.solo_vencidos === 'true' || inicial.solo_vencidos === true;

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Cartera' }),
      n('h1', { texto: 'Proyectos' }),
      n('p', {
        clase: 'apunte',
        texto: 'Un proyecto agrupa los planes que se ejecutan bajo una misma iniciativa. '
             + 'No reemplaza el vínculo del plan con lo que trata: un plan puede pertenecer '
             + 'a un proyecto y seguir colgando del control cuya debilidad corrige. '
             + 'El avance no se declara, se deriva de los planes de la cartera.',
      }),
    ]),
    puede('proyecto:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Registrar un proyecto',
            onClick: () => dialogoProyecto(null, cargar),
          }),
        ])
      : null,
  ]));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    try {
      const [proyectos, resumen] = await Promise.all([
        api.obtener('/api/proyectos',
          soloVencidos ? { limite: 200, solo_vencidos: true } : { limite: 200 }),
        api.obtener('/api/proyectos/resumen'),
      ]);

      if (!proyectos.length) {
        zona.replaceChildren(vistaVacia(
          'Todavía no hay proyectos.',
          'Un proyecto agrupa los planes de una misma iniciativa —un despliegue, una '
        + 'remediación, un cumplimiento normativo— y muestra su avance conjunto.',
          puede('proyecto:crear')
            ? n('button', {
                clase: 'boton principal', texto: 'Registrar el primero',
                onClick: () => dialogoProyecto(null, cargar),
              })
            : null,
          { mascota: true },
        ));
        return;
      }

      zona.replaceChildren(
        soloVencidos
          ? n('div', { clase: 'aviso-filtro' }, [
              n('span', { texto: 'Viendo sólo los proyectos que pasaron su fecha de fin.' }),
              n('a', { href: '#/proyectos', texto: 'Ver toda la cartera' }),
            ])
          : n('span'),
        n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
          n('div', { clase: 'cifrero' }, [
            n('div', { clase: 'valor', texto: entero(resumen.en_curso) }),
            n('div', { clase: 'etiqueta rotulo', texto: 'En curso' }),
          ]),
          n('div', { clase: 'cifrero' + (resumen.vencidos ? ' alerta' : '') }, [
            n('div', { clase: 'valor', texto: entero(resumen.vencidos) }),
            n('div', { clase: 'etiqueta rotulo', texto: 'Fuera de plazo' }),
          ]),
          n('div', { clase: 'cifrero' }, [
            n('div', { clase: 'valor', texto: pct(resumen.avance_promedio, 0) }),
            n('div', { clase: 'etiqueta rotulo', texto: 'Avance medio' }),
          ]),
          n('div', { clase: 'cifrero' }, [
            n('div', { clase: 'valor', texto: entero(resumen.planes_en_cartera) }),
            n('div', { clase: 'etiqueta rotulo', texto: 'Planes en cartera' }),
          ]),
        ]),
        n('div', { clase: 'kanban' },
          COLUMNAS.map(def => columna(def, proyectos, cargar))),
      );
    } catch (e) {
      /* notaError muestra un aviso flotante y NO devuelve un nodo: pasárselo a
         replaceChildren metía la palabra «undefined» en la pantalla, que era lo único que
         se veía cuando la carga fallaba. El error va dentro de la vista, donde se está
         mirando, y además como aviso. */
      zona.replaceChildren(bloqueError(e));
      notaError(e);
    }
  }

  await cargar();
  return contenedor;
}

/* ── Detalle: los datos, los riesgos que trata y la cartera ────────────────── */

export async function dialogoDetalle(proyecto, alCambiar) {
  const puedeEditar = puede('proyecto:editar');
  const zona = n('div');

  async function pintar() {
    zona.replaceChildren(cargando());
    let d;
    try {
      d = await api.obtener(`/api/proyectos/${proyecto.id}`);
    } catch (e) { zona.replaceChildren(bloqueError(e)); return; }

    const partes = [];

    if (d.objetivo) {
      partes.push(n('div', { clase: 'apunte', estilo: 'margin-bottom:14px' },
        [n('span', { texto: d.objetivo })]));
    }

    partes.push(n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: pct(d.avance, 0) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Avance de la cartera' }),
      ]),
      n('div', { clase: 'cifrero' + (d.planes_vencidos ? ' alerta' : '') }, [
        n('div', { clase: 'valor', texto: entero(d.planes_vencidos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Planes vencidos' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: d.fecha_fin_prevista ? fecha(d.fecha_fin_prevista) : '—' }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Fin previsto' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor',
          texto: d.tiene_presupuesto ? soles(d.presupuesto || 0) : 'Sin aprobar' }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Presupuesto' }),
      ]),
    ]));

    if (d.reaperturas) {
      partes.push(n('p', { clase: 'apunte',
        texto: `Este proyecto se reabrió ${d.reaperturas} vez(ces). El motivo de cada `
             + 'reapertura está en la pista de auditoría.' }));
    }
    if (d.conclusion) {
      partes.push(campo(`Motivo de «${d.estado}»`,
        n('p', { clase: 'apunte', estilo: 'margin:0', texto: d.conclusion })));
    }

    /* ── Riesgos que trata ────────────────────────────────────────────────── */
    partes.push(n('h3', { clase: 'rotulo', estilo: 'margin:18px 0 8px',
                          texto: 'Riesgos que trata' }));
    partes.push(d.riesgos.length
      ? n('div', { clase: 'fila-chips' },
          d.riesgos.map(r => chip(`${r.codigo} — ${r.nombre}`)))
      : n('p', { clase: 'apunte', estilo: 'margin:0',
                 texto: 'Ninguno señalado. Sin esto no se puede responder qué riesgos '
                      + 'quedan sin tratar si el proyecto se cancela.' }));

    /* ── La cartera ───────────────────────────────────────────────────────── */
    partes.push(n('div', {
      estilo: 'display:flex;align-items:center;justify-content:space-between;margin:20px 0 8px',
    }, [
      n('h3', { clase: 'rotulo', estilo: 'margin:0', texto: 'Planes de la cartera' }),
      puedeEditar
        ? n('button', {
            clase: 'boton menudo', texto: 'Sumar planes',
            onClick: () => dialogoSumarPlanes(d, async () => { await pintar(); await alCambiar(); }),
          })
        : null,
    ]));

    partes.push(d.planes.length
      ? cuadro([
          { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
          { titulo: 'Acción', celda: x => x.accion },
          { titulo: 'Estado', celda: x => chip(x.estado, x.vencido ? 'alto' : '') },
          { titulo: 'Avance', clase: 'cifra derecha', celda: x => pct(x.avance, 0) },
          { titulo: 'Compromiso', clase: 'cifra', celda: x => fecha(x.fecha_compromiso) },
          ...(puedeEditar ? [{
            titulo: '', clase: 'derecha',
            celda: x => n('button', {
              clase: 'boton menudo', texto: 'Retirar',
              onClick: async e => {
                e.stopPropagation();
                const sigue = await confirmar({
                  titulo: `Retirar ${x.codigo} de la cartera`,
                  mensaje: 'El plan NO se borra ni se cierra: sigue vigente y sigue colgando '
                         + 'de lo que trata.\n\nSólo deja de contar en el avance de este '
                         + 'proyecto.',
                  etiqueta: 'Retirar de la cartera',
                });
                if (!sigue) return;
                try {
                  await api.borrar(`/api/proyectos/${d.id}/planes/${x.id}`);
                  nota(`${x.codigo} salió de la cartera.`);
                  await pintar(); await alCambiar();
                } catch (err) { notaError(err); }
              },
            }),
          }] : []),
        ], d.planes, { paginar: false })
      : n('p', { clase: 'apunte', estilo: 'margin:0',
                 texto: 'La cartera está vacía. Un proyecto sin planes no tiene avance que '
                      + 'medir: lo que mueve la aguja son los planes que contiene.' }));

    /* Remi aparece cuando el proyecto llegó al final: no es un adorno de cada pantalla, es la
       única señal visual de que ya no queda nada abierto. */
    if (d.planes.length && d.avance >= 100 && !d.planes_vencidos) {
      partes.push(n('div', { clase: 'vacio', estilo: 'margin:20px auto 0' }, [
        mascotaVacia('remi'),
        n('div', { clase: 'titular', texto: 'Toda la cartera está cerrada.' }),
        n('div', { clase: 'apunte',
          texto: d.estado === 'Cerrado'
            ? 'El proyecto ya está cerrado con su motivo registrado.'
            : 'Si el objetivo se cumplió, ciérralo con su motivo para que deje de figurar '
            + 'entre los proyectos en curso.' }),
      ]));
    }

    /* Las tareas sueltas del proyecto: trabajo real de la iniciativa que no llegó a ser un
       compromiso formal. Van DESPUÉS de la cartera de planes, en ese orden, porque el
       compromiso pesa más que la gestión interna y la pantalla debe leerse así. */
    partes.push(n('h3', { clase: 'rotulo', estilo: 'margin:20px 0 8px',
                          texto: 'Tareas del proyecto' }));
    partes.push(panelTareas({ proyecto_id: d.id }, {
      editable: puedeEditar,
      alCambiar: async () => { await pintar(); await alCambiar(); },
    }));

    zona.replaceChildren(...partes.filter(Boolean));
  }

  await pintar();

  const acciones = [
    n('button', { clase: 'boton', texto: 'Cerrar', onClick: () => cerrarDialogo() }),
  ];
  /* Eliminar es del administrador y sólo para un proyecto creado por error. Va separado y a
     la izquierda, lejos del botón que se pulsa por costumbre. */
  if (puede('proyecto:eliminar')) {
    acciones.unshift(n('button', {
      clase: 'boton peligro', texto: 'Eliminar',
      onClick: () => eliminarProyecto(proyecto, alCambiar),
    }));
  }
  if (puedeEditar) {
    acciones.push(n('button', {
      clase: 'boton principal', texto: 'Editar',
      onClick: () => dialogoProyecto(proyecto, alCambiar),
    }));
  }

  dialogo({
    titulo: `${proyecto.codigo} — ${proyecto.nombre}`,
    ancho: true, contenido: zona, acciones,
  });
}


async function eliminarProyecto(proyecto, alCambiar) {
  const sigue = await confirmar({
    titulo: `Eliminar ${proyecto.codigo}`,
    mensaje: 'Esto BORRA el proyecto de la base. No es la forma normal de retirarlo: para '
           + 'eso está «Cancelado», que conserva el registro, su motivo y su rastro.\n\n'
           + 'Elimínalo sólo si se creó por error —un duplicado, un nombre mal escrito— y no '
           + 'debería figurar en el historial de la entidad.',
    etiqueta: 'Eliminar definitivamente',
    peligro: true,
  });
  if (!sigue) return;
  try {
    await api.borrar(`/api/proyectos/${proyecto.id}`);
    nota(`${proyecto.codigo} eliminado.`);
    cerrarDialogo();
    await alCambiar();
  } catch (e) { notaError(e); }
}


/* ── Sumar planes sueltos a la cartera ──────────────────────────────────────

   Se puede armar la cartera desde los dos lados a propósito. Desde el plan, cuando quien lo
   registra ya sabe a qué iniciativa pertenece. Y desde acá, que es el caso real más frecuente:
   la iniciativa nace después, sobre trabajo que ya estaba repartido en planes sueltos, y
   obligar a entrar en cada uno es cómo un proyecto termina con media cartera fuera. */
async function dialogoSumarPlanes(proyecto, alTerminar) {
  let disponibles;
  try {
    disponibles = await api.obtener(`/api/proyectos/${proyecto.id}/planes-disponibles`);
  } catch (e) { notaError(e); return; }

  if (!disponibles.length) {
    dialogo({
      titulo: 'No hay planes sueltos',
      contenido: n('p', { clase: 'apunte', estilo: 'margin:0',
        texto: 'Todos los planes abiertos ya pertenecen a algún proyecto. Un plan sólo puede '
             + 'estar en una cartera: si estuviera en dos, su avance contaría dos veces.' }),
      acciones: [n('button', { clase: 'boton', texto: 'Cerrar', onClick: () => cerrarDialogo() })],
    });
    return;
  }

  const elegidos = new Set();
  const filas = disponibles.map(x => {
    const casilla = n('input', { type: 'checkbox', value: String(x.id) });
    casilla.addEventListener('change', () => {
      if (casilla.checked) elegidos.add(x.id); else elegidos.delete(x.id);
    });
    return n('label', { clase: 'opcion-casilla' }, [
      casilla,
      n('div', {}, [
        n('div', {}, [
          n('span', { clase: 'cifra', texto: x.codigo }),
          n('span', { texto: '  ' + x.accion }),
        ]),
        n('span', { clase: 'sub',
          texto: `${x.estado} · ${pct(x.avance, 0)} · compromiso ${fecha(x.fecha_compromiso)}`
               + (x.responsable_nombre ? ` · ${x.responsable_nombre}` : '') }),
      ]),
    ]);
  });

  dialogoForma({
    titulo: `Sumar planes a ${proyecto.codigo}`,
    ancho: true,
    etiquetaGuardar: 'Sumar a la cartera',
    campos: [
      n('p', { clase: 'apunte',
        texto: 'Sólo aparecen los planes abiertos que no pertenecen a ningún proyecto. '
             + 'Sumarlos no cambia lo que cada plan trata: sigue colgando de su control o su '
             + 'riesgo.' }),
      n('div', { clase: 'lista-casillas' }, filas),
    ],
    alGuardar: async () => {
      if (!elegidos.size) throw new Error('Elige al menos un plan.');
      await api.crear(`/api/proyectos/${proyecto.id}/planes`, { planes: [...elegidos] });
      nota(`${elegidos.size} plan(es) sumados a ${proyecto.codigo}.`);
      if (alTerminar) await alTerminar();
    },
  });
}


/* ── Alta y edición ─────────────────────────────────────────────────────────

   El estado se elige acá y no arrastrando la tarjeta cuando cruza un estado terminal: mover
   algo a «Cerrado» con el ratón no deja constancia de por qué se cerró, y el servidor además
   lo rechaza si quedan planes abiertos. Ese rechazo necesita explicarse en un diálogo, no
   deshacer una animación. */
export async function dialogoProyecto(proyecto, alTerminar) {
  const esNuevo = !proyecto;

  /* Los riesgos se piden SIN tragarse el error: una lista vacía porque la matriz está vacía y
     una lista vacía porque la petición falló se ven igual, y son problemas distintos. */
  let riesgos = [];
  let falloRiesgos = null;
  try {
    riesgos = await api.obtener('/api/riesgos', { limite: 500 });
  } catch (e) { falloRiesgos = e; }

  const cuentas = await cuentasAsignables();

  /* ── Riesgos que trata: casillas con buscador, no un desplegable múltiple ──
     El «mantén pulsado Ctrl» de un <select multiple> es un control que casi nadie descubre, y
     un clic desafortunado borra toda la selección sin avisar. */
  const elegidos = new Set((proyecto?.riesgos || []).map(r => r.id));
  const contenedorRiesgos = n('div', { clase: 'lista-casillas' });

  function pintarRiesgos(filtro = '') {
    const texto = filtro.trim().toLowerCase();
    const visibles = riesgos.filter(r =>
      !texto || `${r.codigo} ${r.nombre}`.toLowerCase().includes(texto));
    contenedorRiesgos.replaceChildren(...(visibles.length
      ? visibles.map(r => {
          const casilla = n('input', {
            type: 'checkbox', value: String(r.id),
            checked: elegidos.has(r.id) ? 'checked' : null,
          });
          casilla.addEventListener('change', () => {
            if (casilla.checked) elegidos.add(r.id); else elegidos.delete(r.id);
          });
          return n('label', { clase: 'opcion-casilla' }, [
            casilla,
            n('div', {}, [
              n('div', {}, [
                n('span', { clase: 'cifra', texto: r.codigo }),
                n('span', { texto: '  ' + r.nombre }),
              ]),
              r.nivel_residual
                ? n('span', { clase: 'sub', texto: 'Residual: ' + r.nivel_residual })
                : null,
            ]),
          ]);
        })
      : [n('p', { clase: 'apunte', estilo: 'margin:8px 4px',
                  texto: 'Ningún riesgo coincide con esa búsqueda.' })]));
  }

  const buscarRiesgo = entrada('buscar_riesgo', { pista: 'Filtrar por código o nombre' });
  buscarRiesgo.removeAttribute('name');   // control de interfaz, no dato del formulario
  buscarRiesgo.addEventListener('input', () => pintarRiesgos(buscarRiesgo.value));
  pintarRiesgos();

  /* Vacío por vacío y vacío por error NO se cuentan igual. */
  const bloqueRiesgos = falloRiesgos
    ? bloqueError(falloRiesgos)
    : (riesgos.length
        ? n('div', {}, [buscarRiesgo, contenedorRiesgos])
        : n('p', { clase: 'apunte', estilo: 'margin:0' }, [
            n('span', { texto: 'Todavía no hay riesgos registrados en la matriz. ' }),
            n('a', { href: '#/riesgos', texto: 'Registra el primero' }),
            n('span', { texto: ' y vuelve: un proyecto puede existir sin señalar riesgos, '
                             + 'pero entonces nadie puede responder qué queda sin tratar si '
                             + 'se cancela.' }),
          ]));

  /* ── Patrocinador: de la lista de cuentas, con salida a texto libre ──────── */
  const patNombre = entrada('patrocinador', {
    valor: proyecto?.patrocinador_nombre || '', maximo: 300 });
  const patCuenta = n('input', {
    type: 'hidden', name: 'patrocinador_id', value: proyecto?.patrocinador_id || '' });
  const coincide = proyecto?.patrocinador_id
    ? cuentas.find(u => String(u.id) === String(proyecto.patrocinador_id))
    : cuentas.find(u => u.nombre.trim().toLowerCase()
                        === (proyecto?.patrocinador_nombre || '').trim().toLowerCase());
  const patSelector = lista('patrocinador_cuenta',
    cuentas.map(u => ({ valor: String(u.id), texto: u.nombre })),
    coincide ? String(coincide.id) : '',
    { vacio: 'Otra persona — la escribo a mano' });
  patSelector.removeAttribute('name');
  function aplicarPatrocinador() {
    const elegida = cuentas.find(u => String(u.id) === patSelector.value);
    patCuenta.value = elegida ? String(elegida.id) : '';
    if (elegida) {
      patNombre.value = elegida.nombre;
      patNombre.readOnly = true;
      patNombre.classList.add('heredado');
    } else {
      patNombre.readOnly = false;
      patNombre.classList.remove('heredado');
    }
  }
  patSelector.addEventListener('change', aplicarPatrocinador);
  aplicarPatrocinador();

  /* ── Presupuesto: primero si lo tiene, y sólo entonces cuánto ─────────────
     Un importe vacío no distingue «no tiene presupuesto» de «nadie lo llenó», y en un reporte
     al Comité esa ambigüedad la resuelve quien lo lea, casi siempre mal. */
  const tienePresupuesto = lista('tiene_presupuesto',
    [{ valor: 'si', texto: 'Sí, tiene presupuesto aprobado' },
     { valor: 'no', texto: 'No tiene presupuesto aprobado' }],
    proyecto?.tiene_presupuesto ? 'si' : 'no', { vacio: false, requerido: true });

  const campoMonto = campo('Monto aprobado',
    n('div', { clase: 'fila c2' }, [
      entrada('presupuesto', { tipo: 'number', valor: proyecto?.presupuesto ?? '' }),
      lista('moneda', ['PEN', 'USD', 'EUR'], proyecto?.moneda || 'PEN', { vacio: false }),
    ]));
  function aplicarPresupuesto() {
    campoMonto.hidden = tienePresupuesto.value !== 'si';
  }
  tienePresupuesto.addEventListener('change', aplicarPresupuesto);
  aplicarPresupuesto();

  dialogoForma({
    titulo: esNuevo ? 'Registrar un proyecto' : `Editar ${proyecto.codigo}`,
    ancho: true,
    etiquetaGuardar: esNuevo ? 'Registrar proyecto' : 'Guardar cambios',
    campos: [
      campo('Nombre', entrada('nombre', {
        requerido: true, valor: proyecto?.nombre || '',
        pista: 'Ej.: Despliegue de MFA en consolas críticas',
      })),
      campo('Objetivo', area('objetivo', { valor: proyecto?.objetivo || '' }),
        'Qué justifica el proyecto dentro del sistema de riesgos. Es lo que se responde '
      + 'cuando el Comité pregunta por qué la entidad gasta en esto.'),
      campo('Descripción', area('descripcion', { valor: proyecto?.descripcion || '' })),

      campo('Riesgos que trata', bloqueRiesgos,
        'Opcional, pero es lo que permite responder qué riesgos quedan sin tratar si el '
      + 'proyecto se cancela.'),

      n('div', { clase: 'fila c2' }, [
        campo('Estado', lista('estado', COLUMNAS.map(c => c.clave),
          proyecto?.estado || 'Planificado', { vacio: false, requerido: true })),
        campo('Prioridad', lista('prioridad', ['Alta', 'Media', 'Baja'],
          proyecto?.prioridad || 'Media', { vacio: false })),
      ]),

      n('div', { clase: 'fila c2' }, [camposResponsable(proyecto || {})]),

      campo('Patrocinador', n('div', {}, [patSelector, patNombre, patCuenta]),
        'Quien responde ante el Directorio. Casi nunca es el mismo que ejecuta, y separarlos '
      + 'evita que el proyecto quede sin doliente cuando cambia el jefe.'),

      n('div', { clase: 'fila c2' }, [
        campo('Inicio', entrada('fecha_inicio', {
          tipo: 'date', valor: proyecto?.fecha_inicio || hoy() })),
        campo('Fin previsto', entrada('fecha_fin_prevista', {
          tipo: 'date', valor: proyecto?.fecha_fin_prevista || '' })),
      ]),

      campo('¿Este proyecto lleva presupuesto aprobado?', tienePresupuesto),
      campoMonto,
    ],
    alGuardar: async datos => {
      datos.tiene_presupuesto = datos.tiene_presupuesto === 'si';
      if (!datos.tiene_presupuesto) delete datos.presupuesto;
      delete datos.buscar_riesgo;
      aNumeros(datos, ['responsable_id', 'patrocinador_id', 'presupuesto']);
      datos.riesgos = [...elegidos];
      for (const clave of ['fecha_fin_prevista', 'patrocinador', 'objetivo', 'descripcion']) {
        if (datos[clave] === '') delete datos[clave];
      }
      if (esNuevo) {
        const creado = await api.crear('/api/proyectos', datos);
        nota(`Proyecto ${creado.codigo} registrado.`);
      } else {
        await api.ajustar(`/api/proyectos/${proyecto.id}`, datos);
        nota(`${proyecto.codigo} actualizado.`);
      }
      if (alTerminar) await alTerminar();
    },
  });
}
