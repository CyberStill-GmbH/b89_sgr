/* Reportes y exportación.

   La descarga se hace con un enlace directo y no con fetch, para que el navegador
   maneje el archivo como cualquier descarga: barra de progreso, carpeta habitual y
   nombre propuesto por el servidor. Envolverla en JavaScript solo agregaría formas
   nuevas de fallar. */

import { api, puede } from '../api.js';
import {
  campo, chip, cuadro, entero, entrada, fecha, fechaHora, n, pct, reparto, score, soles,
  tarjeta,
} from '../ui.js';

const ORDEN_CRITICIDAD = ['Bajo', 'Moderado', 'Alto', 'Muy alto', 'Sin evaluar'];

export async function vistaReportes() {
  const [catalogo, informe] = await Promise.all([
    api.obtener('/api/reportes/catalogo'),
    api.obtener('/api/reportes/informe-comite'),
  ]);

  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Reportes' }),
        n('h1', { texto: 'Exportación e informe' }),
        n('p', {
          clase: 'apunte',
          texto: 'Cada libro deja constancia de la calibración con la que se generó, porque la '
               + 'misma matriz produce criticidades distintas según la escala vigente.',
        }),
      ]),
      puede('reporte:exportar')
        ? n('div', { clase: 'acciones-vista' }, [
            n('a', {
              clase: 'boton principal',
              href: '/api/reportes/consolidado.xlsx',
              texto: 'Descargar el consolidado',
            }),
          ])
        : null,
    ]),

    tarjetaInforme(informe),
    await tarjetaGerencial(),
    tarjetaConsolidado(catalogo),
    tarjetaIndividuales(catalogo),
  ]);
}

/* ── Informe para el Comité ─────────────────────────────────────────────── */

function tarjetaInforme(informe) {
  const d = informe.requieren_decision;
  const p = informe.perfil;

  const pendientes = [
    ['Riesgos inaceptables', d.riesgos_inaceptables.length,
     'Superan la tolerancia: exigen tratamiento.'],
    ['Sin controles evaluados', d.riesgos_sin_controles_evaluados.length,
     'Su riesgo residual no se puede calcular.'],
    ['Planes vencidos', d.planes_vencidos.length,
     `${entero(d.planes_reprogramados)} plan(es) fueron reprogramados.`],
    ['Indicadores en rojo', d.indicadores_en_rojo.length,
     `${entero(d.indicadores_sin_medir)} sin medición del periodo.`],
    ['Eventos sin causa raíz', d.eventos_sin_causa_raiz.length,
     'Queda el importe pero no el aprendizaje.'],
    ['Riesgos sin aprobar', d.riesgos_sin_aprobar,
     'Su valoración no pasó por el Comité.'],
  ];

  const bloques = [];

  if (d.riesgos_inaceptables.length) {
    bloques.push(tarjeta('Riesgos que superan la tolerancia', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: r => r.codigo },
      { titulo: 'Riesgo', celda: r => r.nombre },
      { titulo: 'Score residual', clase: 'cifra derecha', celda: r => score(r.score_residual) },
      { titulo: 'Criticidad', clase: 'centro', celda: r => chip(r.criticidad_residual) },
      { titulo: 'Exposición S/', clase: 'cifra derecha', celda: r => soles(r.exposicion_residual) },
      { titulo: 'Estrategia', celda: r => r.estrategia || 'Sin definir' },
      { titulo: 'Responsable', celda: r => r.responsable || '—' },
    ], d.riesgos_inaceptables), null, true));
  }

  if (d.planes_vencidos.length) {
    bloques.push(tarjeta('Planes vencidos', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: p => p.codigo },
      { titulo: 'Acción', celda: p => p.accion },
      { titulo: 'Responsable', celda: p => p.responsable || '—' },
      { titulo: 'Vencía', clase: 'cifra', celda: p => fecha(p.fecha_compromiso) },
      { titulo: 'Atraso', clase: 'cifra derecha', celda: p => `${entero(p.dias_de_atraso)} d` },
      { titulo: 'Avance', clase: 'cifra derecha', celda: p => pct(p.avance, 0) },
      { titulo: 'Reprogramaciones', clase: 'cifra centro', celda: p => entero(p.reprogramaciones) },
    ], d.planes_vencidos), null, true));
  }

  return n('div', {}, [
    tarjeta('Informe para el Comité de Riesgos', n('div', {}, [
      n('p', {
        clase: 'ayuda',
        estilo: 'margin:0 0 14px',
        texto: `${informe.entidad} · emitido el ${fechaHora(informe.emitido)}. `
             + `Escala ${informe.calibracion.escala_criticidad}, factor de mitigación `
             + `${informe.calibracion.factor_mitigacion}, apetito ${informe.calibracion.apetito} `
             + `y tolerancia ${informe.calibracion.tolerancia}.`,
      }),
      n('div', { clase: 'rejilla c3' }, pendientes.map(([etiqueta, valor, apunte]) =>
        n('div', { clase: 'cifrero ' + (valor ? 'alerta' : 'calma') }, [
          n('div', { clase: 'valor', texto: entero(valor) }),
          n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
          n('div', { clase: 'nota', texto: apunte }),
        ]))),
      n('div', { clase: 'rejilla c3', estilo: 'margin-top:18px' }, [
        n('div', {}, [
          n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Criticidad residual' }),
          reparto(p.por_criticidad_residual, { orden: ORDEN_CRITICIDAD }),
        ]),
        n('div', {}, [
          n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Valoración' }),
          reparto(p.por_valoracion, {
            orden: ['Aceptable', 'Sujeto a monitoreo', 'Inaceptable', 'Sin valorar'],
          }),
        ]),
        n('div', {}, [
          n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Exposición económica' }),
          n('dl', { clase: 'fichero' }, [
            n('dt', { texto: 'Inherente' }),
            n('dd', { clase: 'cifra', texto: soles(p.exposicion.inherente) }),
            n('dt', { texto: 'Residual' }),
            n('dd', { clase: 'cifra', texto: soles(p.exposicion.residual) }),
            n('dt', { texto: 'Reducción' }),
            n('dd', {
              clase: 'cifra',
              texto: soles(p.exposicion.inherente - p.exposicion.residual),
            }),
            n('dt', { texto: 'Pérdida registrada' }),
            n('dd', { clase: 'cifra', texto: soles(informe.perdidas.perdida_neta) }),
            n('dt', { texto: 'Pérdida evitada' }),
            n('dd', {
              clase: 'cifra',
              texto: soles(informe.perdidas.perdida_evitada_por_controles),
            }),
          ]),
        ]),
      ]),
    ])),
    ...bloques,
  ]);
}

/* ── Reporte gerencial en Word ──────────────────────────────────────────── */

async function tarjetaGerencial() {
  const catalogo = await api.obtener('/api/reportes/gerencial/secciones');
  const puedeExportar = puede('reporte:exportar');

  const hoy = new Date();
  const hace3 = new Date(hoy);
  hace3.setMonth(hace3.getMonth() - 3);
  const iso = f => f.toISOString().slice(0, 10);

  const elegidas = new Set(catalogo.secciones.map(s => s.clave));

  const campoDesde = entrada('desde', { tipo: 'date', valor: iso(hace3) });
  const campoHasta = entrada('hasta', { tipo: 'date', valor: iso(hoy) });
  const campoTitulo = entrada('titulo', { pista: 'Se deriva de las secciones elegidas' });

  const enlace = n('a', { clase: 'boton principal', texto: 'Descargar en Word' });

  function refrescar() {
    const params = new URLSearchParams({
      secciones: [...elegidas].join(','),
      desde: campoDesde.value,
      hasta: campoHasta.value,
    });
    if (campoTitulo.value.trim()) params.set('titulo', campoTitulo.value.trim());
    enlace.href = `/api/reportes/gerencial.docx?${params}`;
    enlace.classList.toggle('deshabilitado', elegidas.size === 0);
    resumen.textContent = elegidas.size
      ? `${elegidas.size} de ${catalogo.secciones.length} secciones · del `
        + `${campoDesde.value} al ${campoHasta.value}`
      : 'Elige al menos una sección.';
  }

  const resumen = n('div', { clase: 'ayuda', estilo: 'margin-top:10px' });

  const casillas = n('div', { clase: 'casillas', estilo: 'max-height:none' },
    catalogo.secciones.map(seccion => {
      const casilla = n('input', { type: 'checkbox', checked: true });
      casilla.addEventListener('change', () => {
        if (casilla.checked) elegidas.add(seccion.clave);
        else elegidas.delete(seccion.clave);
        refrescar();
      });
      return n('label', { clase: 'casilla' }, [
        casilla,
        n('span', {}, [
          n('span', { texto: seccion.nombre }),
          n('span', { clase: 'sub',
                      texto: seccion.acotada_al_periodo
                        ? 'Reporta lo ocurrido dentro del periodo'
                        : 'Describe el estado al cierre del periodo' }),
        ]),
      ]);
    }));

  const atajos = n('div', { estilo: 'display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px' },
    [
      ['Todo', catalogo.secciones.map(s => s.clave)],
      ['Solo indicadores', ['resumen', 'indicadores']],
      ['Solo controles', ['resumen', 'controles']],
      ['Solo planes', ['resumen', 'planes']],
      ['Solo eventos', ['resumen', 'eventos']],
      ['Para el Comité', ['resumen', 'perfil', 'apetito', 'planes', 'indicadores']],
    ].map(([etiqueta, claves]) => n('button', {
      clase: 'boton menudo', texto: etiqueta,
      onClick: () => {
        elegidas.clear();
        claves.forEach(k => elegidas.add(k));
        [...casillas.children].forEach((label, indice) => {
          label.querySelector('input').checked =
            elegidas.has(catalogo.secciones[indice].clave);
        });
        refrescar();
      },
    })));

  [campoDesde, campoHasta, campoTitulo].forEach(campoControl =>
    campoControl.addEventListener('change', refrescar));
  campoTitulo.addEventListener('input', refrescar);

  refrescar();

  return tarjeta('Reporte gerencial en Word', n('div', {}, [
    n('p', { estilo: 'margin:0 0 12px',
             texto: 'Documento con texto explicativo además de los cuadros, para revisarlo y '
                  + 'darle la forma definitiva antes de presentarlo. El texto se redacta a '
                  + 'partir de las cifras reales: si no hay planes vencidos lo dice, y si un '
                  + 'indicador se deterioró lo señala con sus valores.' }),
    n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Atajos' }),
    atajos,
    n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px', texto: 'Secciones' }),
    casillas,
    n('div', { clase: 'fila c3', estilo: 'margin-top:14px' }, [
      campo('Periodo desde', campoDesde),
      campo('Periodo hasta', campoHasta),
      campo('Título', campoTitulo),
    ]),
    resumen,
    puedeExportar
      ? n('div', { estilo: 'margin-top:12px' }, [enlace])
      : n('p', { clase: 'ayuda', texto: 'Tu perfil no incluye el permiso de exportación.' }),
    n('p', { clase: 'ayuda', estilo: 'margin-top:10px', texto: catalogo.nota }),
  ]));
}

/* ── Descargas ──────────────────────────────────────────────────────────── */

function tarjetaConsolidado(catalogo) {
  const c = catalogo.consolidado;
  return tarjeta(c.titulo, n('div', {}, [
    n('p', { estilo: 'margin:0 0 12px', texto: c.descripcion }),
    n('p', {
      clase: 'ayuda',
      estilo: 'margin:0 0 14px',
      texto: 'El resumen del libro está hecho con fórmulas sobre la hoja Matriz: si filtras o '
           + 'corriges una fila, los conteos se actualizan solos.',
    }),
    puede('reporte:exportar')
      ? n('a', {
          clase: 'boton principal',
          href: '/api/reportes/consolidado.xlsx',
          texto: 'Descargar en Excel',
        })
      : n('p', { clase: 'ayuda', texto: 'Tu perfil no incluye el permiso de exportación.' }),
  ]));
}

function tarjetaIndividuales(catalogo) {
  const exportar = puede('reporte:exportar');

  return tarjeta('Reportes individuales', cuadro([
    { titulo: 'Reporte', celda: r => n('div', {}, [
        n('div', { texto: r.titulo }),
        n('span', { clase: 'sub', texto: r.descripcion }),
      ]) },
    { titulo: '', clase: 'derecha', celda: r => exportar
        ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
            n('a', {
              clase: 'boton menudo',
              href: `/api/reportes/${r.nombre}.xlsx`,
              texto: 'Excel',
            }),
            n('a', {
              clase: 'boton menudo',
              href: `/api/reportes/${r.nombre}.csv`,
              texto: 'CSV',
            }),
          ])
        : '—' },
  ], catalogo.individuales), null, true);
}
