/* Tablero.

   El mapa de calor es la pieza central porque es el artefacto que el analista de
   riesgos realmente usa. Los ejes muestran los factores de la escala vigente (
   1/5/10/15/26) además de las etiquetas, de modo que la aritmética de la escala
   quede a la vista: es la única forma de entender, mirando la cuadrícula, por qué
   una probabilidad alta con impacto medio ya cae en «Muy alto». */

import { api, puede } from '../api.js';
import {
  cargando, cifrero, cuadro, chip, entero, fecha, llave, n, pct, reparto, score, soles, tarjeta,
} from '../ui.js';
import { cifreroApetito } from './apetito.js';

const ORDEN_CRITICIDAD = ['Bajo', 'Moderado', 'Alto', 'Muy alto', 'Sin evaluar'];
const ORDEN_VALORACION = ['Aceptable', 'Sujeto a monitoreo', 'Inaceptable', 'Sin valorar'];

export async function vistaTablero() {
  const [resumen, mapa, metodologia] = await Promise.all([
    api.obtener('/api/riesgos/resumen'),
    api.obtener('/api/riesgos/mapa-calor'),
    api.obtener('/api/catalogos/metodologia'),
  ]);

  const tableroKri = puede('kri:ver') ? await api.obtener('/api/kris/tablero') : null;
  const planes = puede('plan:ver') ? await api.obtener('/api/planes/resumen') : null;
  const proyectos = puede('proyecto:ver')
    ? await api.obtener('/api/proyectos/resumen').catch(() => null)
    : null;
  const apetito = puede('catalogo:ver') ? await cifreroApetito() : null;
  const inventario = puede('catalogo:ver')
    ? await api.obtener('/api/catalogos/inventario').catch(() => null)
    : null;

  /* El mapa se redibuja al alternar entre inherente y residual, sin recargar la vista */
  const zonaMapa = n('div');
  let residual = false;

  async function pintarMapa(datos) {
    zonaMapa.replaceChildren(tarjetaMapa(datos || mapa, metodologia, residual, async () => {
      residual = !residual;
      zonaMapa.replaceChildren(cargando('Recalculando el mapa…'));
      try {
        await pintarMapa(await api.obtener('/api/riesgos/mapa-calor', { residual }));
      } catch {
        residual = !residual;
        await pintarMapa(mapa);
      }
    }));
  }
  await pintarMapa(mapa);

  return n('div', {}, [
    encabezado(resumen, metodologia),
    cifreros(resumen, planes, tableroKri, apetito),
    proyectos && proyectos.total ? cifrerosProyectos(proyectos) : null,
    inventario ? cifrerosInventario(inventario) : null,
    n('div', { clase: 'rejilla mapa' }, [
      zonaMapa,
      n('div', {}, [
        tarjeta('Criticidad residual',
          reparto(resumen.por_criticidad_residual, { orden: ORDEN_CRITICIDAD })),
        tarjeta('Valoración frente al apetito',
          n('div', {}, [
            reparto(resumen.por_valoracion, { orden: ORDEN_VALORACION }),
            n('p', {
              clase: 'ayuda',
              estilo: 'margin-top:12px',
              texto: `Apetito ${score(metodologia.apetito)} · tolerancia ${score(metodologia.tolerancia)}. `
                   + 'Por debajo del apetito el riesgo se asume; por encima de la tolerancia exige tratamiento.',
            }),
          ])),
        // Sin «orden» fijo: el reparto respeta el orden en que llegan las categorías
        // configuradas, que es el de la política.
        tarjeta('Riesgos por categoría', reparto(resumen.por_tipo)),
      ]),
    ]),
    tableroKri ? tarjetaIndicadores(tableroKri) : null,
    planes ? tarjetaPlanes(planes) : null,
  ]);
}

/* ── Encabezado ─────────────────────────────────────────────────────────── */

function encabezado(resumen, metodologia) {
  return n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: metodologia.metodologia }),
      n('h1', { texto: 'Perfil de riesgo' }),
      n('p', {
        clase: 'apunte',
        texto: `${entero(resumen.total)} riesgo${resumen.total === 1 ? '' : 's'} vigente${resumen.total === 1 ? '' : 's'} `
             + `en la matriz de ${metodologia.entidad || 'la entidad'}.`,
      }),
    ]),
    n('div', { clase: 'acciones-vista' }, [
      n('a', { clase: 'boton', href: '#/agenda', texto: 'Ver la agenda' }),
      puede('riesgo:crear')
        ? n('a', { clase: 'boton principal', href: '#/riesgos', texto: 'Registrar un riesgo' })
        : null,
    ]),
  ]);
}

/* ── Cifras de cabecera ─────────────────────────────────────────────────── */

/* ── El inventario de catálogos ───────────────────────────────────────────────

   Cuántas áreas, procesos, subprocesos y activos hay. No es información de riesgo: es saber
   cuánto se ha inventariado, que es la pregunta de las primeras semanas y la que obligaba a
   entrar a cada pantalla a contar filas a mano.

   Cada cifra lleva a su pestaña de Administración ya abierta. */
function cifrerosInventario(inv) {
  const huecos = inv.procesos_sin_subprocesos;

  return n('div', {}, [
    n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Inventario' }),
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      cifrero(entero(inv.areas), 'Áreas', {
        tono: 'calma',
        nota: 'Estructura organizacional registrada.',
        ir: 'admin?solapa=areas',
        rotuloIr: 'Ver las áreas →',
        destino: 'Abre el catálogo de áreas',
      }),
      cifrero(entero(inv.procesos), 'Procesos', {
        tono: huecos ? 'aviso' : 'calma',
        /* El hueco que importa: un proceso sin tramos no tiene dónde valorar la criticidad ni
           a quién atribuir cada parte del trabajo. */
        nota: huecos
          ? `${entero(huecos)} sin ningún subproceso declarado.`
          : 'Todos tienen al menos un subproceso.',
        ir: 'admin?solapa=procesos',
        rotuloIr: 'Ver los procesos →',
        destino: 'Abre el mapa de procesos',
      }),
      cifrero(entero(inv.subprocesos), 'Subprocesos', {
        tono: 'calma',
        nota: 'Es donde se fija la criticidad y el responsable de cada tramo.',
        ir: 'admin?solapa=procesos',
        rotuloIr: 'Ver los procesos →',
        destino: 'Abre el mapa de procesos, con sus subprocesos',
      }),
      cifrero(entero(inv.activos), 'Activos de información', {
        tono: 'calma',
        nota: 'Sustentan los riesgos de seguridad de la información.',
        ir: 'admin?solapa=activos',
        rotuloIr: 'Ver los activos →',
        destino: 'Abre el inventario de activos de información',
      }),
    ]),
  ]);
}


/* La cartera de proyectos, para quien mira el tablero y no entra a cada pantalla.

   Las cuatro cifras llevan a la vista ya acotada a lo que cuentan: una cifra que invita a
   pulsarla y no lleva a ninguna parte hace suponer que la pantalla está rota, así que cuando
   vale cero la tarjeta se queda quieta.

   El avance de compromisos va SEPARADO del avance general a propósito. Si se promediaran,
   un proyecto podría figurar al 80 % porque se completaron ocho tareas internas mientras su
   único compromiso formal sigue en 20 %, y esa diferencia es justo la que la gerencia
   necesita ver. */
function cifrerosProyectos(p) {
  const compromisos = p.avance_compromisos;

  return n('div', {}, [
    n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Cartera de proyectos' }),
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      cifrero(entero(p.en_curso), 'Proyectos en curso', {
        tono: 'calma',
        nota: `${entero(p.planes_en_cartera)} planes en cartera.`,
        ir: p.en_curso ? 'proyectos' : null,
        rotuloIr: 'Ver el tablero de proyectos →',
        destino: 'Abre la cartera de iniciativas',
      }),
      cifrero(entero(p.vencidos), 'Proyectos fuera de plazo', {
        tono: p.vencidos ? 'alerta' : 'calma',
        nota: p.vencidos
          ? 'Pasaron su fecha de fin sin cerrarse ni cancelarse.'
          : 'Ninguno pasó su fecha de fin.',
        ir: p.vencidos ? 'proyectos?solo_vencidos=true' : null,
        rotuloIr: 'Ver los proyectos vencidos →',
        destino: 'Abre la cartera filtrada por los que pasaron su fecha de fin',
      }),
      cifrero(compromisos === null ? '—' : pct(compromisos, 0), 'Avance de compromisos', {
        tono: 'calma',
        nota: compromisos === null
          ? 'Todavía no hay planes de acción en ninguna cartera.'
          : `El avance general, con las tareas internas, es ${pct(p.avance_promedio, 0)}.`,
        ir: p.planes_en_cartera ? 'planes?solo_abiertos=true' : null,
        rotuloIr: 'Ver los planes de la cartera →',
        destino: 'Abre los planes de acción en curso',
      }),
      cifrero(entero(p.tareas_vencidas), 'Tareas fuera de fecha', {
        tono: p.tareas_vencidas ? 'aviso' : 'calma',
        nota: `${entero(p.tareas_pendientes)} tareas pendientes en total.`,
        ir: p.tareas_vencidas || p.tareas_pendientes ? 'proyectos' : null,
        rotuloIr: 'Ver dónde están →',
        destino: 'Abre la cartera para entrar al proyecto que las contiene',
      }),
    ]),
  ]);
}

function cifreros(resumen, planes, kris, apetito) {
  const inaceptables = resumen.por_valoracion['Inaceptable'] || 0;
  const sinControles = resumen.pendientes.sin_controles_evaluados;
  const enRojo = kris ? (kris.por_estado['Rojo'] || 0) : 0;
  const vencidos = planes ? planes.vencidos : 0;

  /* Cada cifra lleva al listado que la explica, ya acotado a lo que cuenta. Una cifra que
     invita a pulsarla y no lleva a ninguna parte es peor que una cifra sin más: el usuario
     supone que la pantalla está rota. Cuando la cifra es cero no hay a dónde ir, así que la
     tarjeta se queda quieta. */
  return n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
    cifrero(entero(inaceptables), 'Riesgos inaceptables', {
      tono: inaceptables ? 'alerta' : 'calma',
      nota: inaceptables ? 'Superan la tolerancia: requieren tratamiento.' : 'Ninguno supera la tolerancia.',
      ir: inaceptables ? 'riesgos?valoracion=Inaceptable' : null,
      rotuloIr: 'Ver los riesgos inaceptables →',
      destino: 'Abre la matriz filtrada por los riesgos que superan la tolerancia',
    }),
    cifrero(entero(sinControles), 'Sin controles evaluados', {
      tono: sinControles ? 'aviso' : 'calma',
      nota: sinControles ? 'Su riesgo residual no se puede calcular.' : 'Todos tienen residual calculado.',
      ir: sinControles ? 'riesgos?solo_sin_controles=true' : null,
      rotuloIr: 'Ver cuáles faltan →',
      destino: 'Abre la matriz filtrada por los riesgos sin ningún control evaluado',
    }),
    cifrero(entero(vencidos), 'Planes vencidos', {
      tono: vencidos ? 'alerta' : 'calma',
      nota: planes ? `${entero(planes.abiertos)} abiertos, avance medio ${pct(planes.avance_medio_abiertos, 0)}.` : '',
      /* Si no hay vencidos, la cifra es cero pero sí hay planes abiertos que mirar */
      ir: vencidos ? 'planes?solo_vencidos=true'
        : (planes && planes.abiertos ? 'planes?solo_abiertos=true' : null),
      rotuloIr: vencidos ? 'Ver los planes vencidos →' : 'Ver los planes abiertos →',
      destino: vencidos
        ? 'Abre los planes de acción cuya fecha de compromiso ya pasó'
        : 'Abre los planes de acción en curso',
    }),
    cifrero(entero(enRojo), 'Indicadores en rojo', {
      tono: enRojo ? 'alerta' : 'calma',
      nota: kris ? `${entero(kris.total)} indicadores en seguimiento.` : '',
      ir: enRojo ? 'indicadores?estado=Rojo'
        : (kris && kris.total ? 'indicadores' : null),
      rotuloIr: enRojo ? 'Ver los indicadores en rojo →' : 'Ver los indicadores →',
      destino: enRojo
        ? 'Abre los indicadores cuya última medición superó el umbral rojo'
        : 'Abre el listado de indicadores',
    }),
    // El apetito de pérdida ocupa una quinta posición cuando está declarado: es la cifra
    // que el Comité mira primero, y no tiene sentido esconderla en Administración.
    apetito,
  ]);
}

/* ══════════════════════════════════════════════════════════════════════════
   MAPA DE CALOR
   ══════════════════════════════════════════════════════════════════════════ */

function tarjetaMapa(mapa, metodologia, residual, alAlternar) {
  const probabilidad = [...metodologia.escala_probabilidad].reverse(); // mayor arriba
  const impacto = metodologia.escala_impacto;
  const porCelda = new Map(mapa.celdas.map(c => [`${c.probabilidad}-${c.impacto}`, c]));

  const rejilla = n('div', { clase: 'mapa' });

  // Esquina superior izquierda: leyenda de los ejes
  rejilla.appendChild(n('div', { clase: 'esquina' }, [
    n('div', { clase: 'rotulo', estilo: 'text-align:right;line-height:1.3' }, [
      n('span', { texto: 'Probabilidad' }),
      n('br'),
      n('span', { texto: '↓  Impacto →' }),
    ]),
  ]));

  // Cabecera: factores de impacto
  for (const i of impacto) {
    rejilla.appendChild(n('div', { clase: 'eje-x' }, [
      n('span', { clase: 'factor', texto: String(i.factor) }),
      n('span', { clase: 'nivel', texto: i.etiqueta }),
    ]));
  }

  // Filas
  let retardo = 0;
  for (const p of probabilidad) {
    rejilla.appendChild(n('div', { clase: 'eje-y' }, [
      n('span', { clase: 'factor', texto: String(p.factor) }),
      n('span', { clase: 'nivel', texto: p.etiqueta }),
    ]));

    for (const i of impacto) {
      const celda = porCelda.get(`${p.nivel}-${i.nivel}`);
      const valor = p.factor * i.factor;
      const nivel = criticidadDe(valor, metodologia.umbrales_vigentes);

      rejilla.appendChild(n('div', {
        clase: `celda n-${llave(nivel)}`,
        estilo: `animation-delay:${retardo}ms`,
        title: `${p.etiqueta} × ${i.etiqueta} = ${p.factor} × ${i.factor} = ${valor} · ${nivel}`,
      }, [
        n('span', { clase: 'score cifra', texto: String(valor) }),
        celda ? n('div', { clase: 'fichas' }, celda.riesgos.map(r =>
          n('button', {
            clase: 'ficha',
            title: `${r.codigo} — ${r.nombre}`,
            texto: r.codigo.replace(/^R-/, ''),
            onClick: () => irAlRiesgo(r.codigo),
          }))) : null,
      ]));
      retardo += 12;
    }
  }

  const leyenda = n('div', {
    estilo: 'display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:14px',
  }, [
    n('span', { clase: 'rotulo', texto: 'Criticidad' }),
    ...['Bajo', 'Moderado', 'Alto', 'Muy alto'].map(x => chip(x)),
  ]);

  const explicacion = n('p', {
    clase: 'ayuda',
    estilo: 'margin-top:10px',
    texto: residual
      ? 'Cada riesgo está ubicado por su probabilidad después de controles, redondeada al '
      + 'nivel de la escala que le corresponde. Comparar este mapa con el inherente muestra '
      + 'cuánto mueve el sistema de control a la matriz, y dónde no la mueve nada.'
      : 'Las cifras de los ejes son los factores de la escala vigente y el número de cada '
      + 'celda es su '
      + 'producto. Como la escala es geométrica, la severidad crece rápido: la fila de '
      + 'probabilidad alta ya supera el umbral de 80 en casi todo su recorrido.',
  });

  const conmutador = n('div', { estilo: 'display:flex;gap:6px' }, [
    n('button', {
      clase: 'boton menudo' + (residual ? '' : ' principal'), texto: 'Inherente',
      onClick: () => { if (residual) alAlternar(); },
    }),
    n('button', {
      clase: 'boton menudo' + (residual ? ' principal' : ''), texto: 'Residual',
      title: 'Ubica cada riesgo por su probabilidad después de controles',
      onClick: () => { if (!residual) alAlternar(); },
    }),
  ]);

  return tarjeta(
    `Mapa de calor · riesgo ${residual ? 'residual' : 'inherente'}`,
    [rejilla, leyenda, explicacion],
    n('div', { estilo: 'display:flex;gap:12px;align-items:center;flex-wrap:wrap' }, [
      n('span', { clase: 'rotulo', texto: `${entero(mapa.total_ubicados)} ubicados` }),
      conmutador,
    ]),
  );
}

function criticidadDe(valor, umbrales) {
  const u = umbrales || { moderado: 10, alto: 20, muy_alto: 80 };
  if (valor > u.muy_alto) return 'Muy alto';
  if (valor > u.alto) return 'Alto';
  if (valor > u.moderado) return 'Moderado';
  return 'Bajo';
}

async function irAlRiesgo(codigo) {
  try {
    const riesgo = await api.obtener('/api/riesgos/codigo/' + encodeURIComponent(codigo));
    location.hash = `#/riesgos/${riesgo.id}`;
  } catch { location.hash = '#/riesgos'; }
}

/* ── Indicadores en alerta ──────────────────────────────────────────────── */

function tarjetaIndicadores(tablero) {
  if (!tablero.en_alerta.length && !tablero.mediciones_vencidas.length) {
    return tarjeta('Indicadores', n('p', {
      clase: 'ayuda',
      texto: `Los ${entero(tablero.total)} indicadores están en verde y al día.`,
    }), n('a', { clase: 'boton menudo', href: '#/indicadores', texto: 'Ver todos' }));
  }

  return tarjeta('Indicadores que requieren atención', cuadro([
    { titulo: 'Código', clase: 'codigo', celda: k => k.codigo },
    { titulo: 'Indicador', celda: k => k.nombre },
    { titulo: 'Valor', clase: 'cifra derecha',
      celda: k => `${score(k.valor_actual)} ${k.unidad}` },
    { titulo: 'Umbrales', clase: 'cifra derecha',
      celda: k => `${score(k.umbral_ambar)} / ${score(k.umbral_rojo)}` },
    { titulo: 'Estado', clase: 'centro', celda: k => chip(k.estado) },
    { titulo: 'Tendencia', celda: k => k.tendencia },
    { titulo: 'Responsable', celda: k => k.responsable || '—' },
  ], tablero.en_alerta, {
    alPulsar: k => { location.hash = `#/indicadores/${k.id}`; },
  }), n('a', { clase: 'boton menudo', href: '#/indicadores', texto: 'Ver todos' }), true);
}

/* ── Planes por vencer ──────────────────────────────────────────────────── */

function tarjetaPlanes(planes) {
  if (!planes.por_vencer.length) {
    return tarjeta('Planes de acción', n('p', {
      clase: 'ayuda',
      texto: planes.abiertos
        ? `${entero(planes.abiertos)} plan(es) abiertos, ninguno vence en los próximos días.`
        : 'No hay planes de acción abiertos.',
    }), n('a', { clase: 'boton menudo', href: '#/planes', texto: 'Ver todos' }));
  }

  return tarjeta('Planes por vencer', cuadro([
    { titulo: 'Código', clase: 'codigo', celda: p => p.codigo },
    { titulo: 'Acción', celda: p => p.accion },
    { titulo: 'Responsable', celda: p => p.responsable || '—' },
    { titulo: 'Compromiso', clase: 'cifra', celda: p => fecha(p.fecha_compromiso) },
    { titulo: 'Faltan', clase: 'cifra derecha',
      celda: p => `${entero(p.dias_restantes)} d` },
    { titulo: 'Avance', clase: 'cifra derecha', celda: p => pct(p.avance, 0) },
  ], planes.por_vencer, {
    /* El plan no tiene pantalla propia: su contexto es la ficha del riesgo que trata, donde
       aparece con sus avances y junto al control que corrige. Si el plan no cuelga de ningún
       riesgo, se abre el listado de planes acotado a los abiertos. */
    alPulsar: p => {
      location.hash = p.riesgo_id ? `#/riesgos/${p.riesgo_id}` : '#/planes?solo_abiertos=true';
    },
  }), n('a', { clase: 'boton menudo', href: '#/planes', texto: 'Ver todos' }), true);
}
