/* Vigilancia: eventos de pérdida e indicadores.

   La base de eventos existe para dos cosas distintas: el reporte regulatorio y la
   realimentación de la matriz. La pantalla muestra las dos, y cuando la frecuencia
   observada contradice la probabilidad estimada lo dice sin que haya que buscarlo. */

import { api, puede } from '../api.js';
import { botonesRetiro } from './retiro.js';
import { dialogoDetalleEvento } from './detalles.js';
import {
  buscador, avisoFiltrado,
  aNumeros, area, campo, cargando, chip, cuadro, dialogoForma, entrada, entero, fecha, hoy,
  lista, n, nota, notaError, pct, score, soles, tarjeta,
  camposResponsable,
} from '../ui.js';
import { dialogoEvidencia, dialogoPlanDeEvento} from './tratamiento.js';
import { mapaDeCalor, pieDeMapa, tarjetaMapa } from './mapas.js';

/* Las categorías de riesgo vienen de la política de la entidad, no de una lista escrita acá.
   Se piden una vez y se guardan: el catálogo no cambia durante una sesión. */
let cacheCategoriasRiesgo = null;
async function categoriasRiesgo() {
  if (!cacheCategoriasRiesgo) {
    try {
      const t = await api.obtener('/api/catalogos/taxonomias');
      cacheCategoriasRiesgo = (t.tipos_riesgo || [])
        .map(x => ({ valor: x.codigo, texto: x.nombre }));
    } catch { cacheCategoriasRiesgo = []; }
  }
  return cacheCategoriasRiesgo;
}

/* ══════════════════════════════════════════════════════════════════════════
   EVENTOS DE PÉRDIDA
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaEventos() {
  const filtros = { tipo_evento: '', severidad: '', estado: '', solo_sin_causa_raiz: '' };
  const contenedor = n('div');
  const zona = n('div');
  const [categorias, resumen] = await Promise.all([
    api.obtener('/api/eventos/categorias'),
    api.obtener('/api/eventos/resumen'),
  ]);

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Vigilancia · Basilea II / SBS' }),
      n('h1', { texto: 'Eventos de pérdida' }),
      n('p', {
        clase: 'apunte',
        texto: 'Lo que efectivamente ocurrió. La severidad no se declara: el sistema la deriva '
             + 'de la pérdida neta con los mismos rangos que la matriz.',
      }),
    ]),
    puede('evento:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Registrar un evento',
            onClick: () => dialogoEvento(categorias, cargar),
          }),
        ])
      : null,
  ]));

  const t = resumen.totales;
  contenedor.appendChild(n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
    n('div', { clase: 'cifrero' }, [
      n('div', { clase: 'valor', texto: entero(t.eventos) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Eventos registrados' }),
    ]),
    n('div', { clase: 'cifrero' }, [
      n('div', { clase: 'valor', texto: soles(t.perdida_neta).replace('S/ ', '') }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Pérdida neta S/' }),
      n('div', { clase: 'nota', texto: `Bruta ${soles(t.perdida_bruta)}, recuperado ${soles(t.recuperacion)}` }),
    ]),
    n('div', { clase: 'cifrero calma' }, [
      n('div', { clase: 'valor', texto: soles(t.perdida_evitada_por_controles).replace('S/ ', '') }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Pérdida evitada S/' }),
      n('div', { clase: 'nota', texto: 'Lo que los controles impidieron perder.' }),
    ]),
    n('div', { clase: 'cifrero' + (resumen.pendientes.sin_causa_raiz ? ' aviso' : '') }, [
      n('div', { clase: 'valor', texto: entero(resumen.pendientes.sin_causa_raiz) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Sin causa raíz' }),
      n('div', { clase: 'nota', texto: `${entero(resumen.pendientes.sin_reportar_sbs)} sin reportar a la SBS` }),
    ]),
  ]));

  if (resumen.por_categoria_basilea.length) {
    contenedor.appendChild(tarjeta('Pérdidas por categoría de evento', cuadro([
      { titulo: 'Categoría', celda: c => c.categoria },
      { titulo: 'Eventos', clase: 'cifra derecha', celda: c => entero(c.eventos) },
      { titulo: 'Pérdida neta', clase: 'cifra derecha', celda: c => soles(c.perdida_neta) },
    ], resumen.por_categoria_basilea), null, true));
  }

  const barra = n('div', { clase: 'filtros' }, [
    campo('Categoría', lista('tipo_evento', categorias.categorias_basilea, '', { vacio: 'Todas' })),
    campo('Severidad', lista('severidad', categorias.severidades, '', { vacio: 'Todas' })),
    campo('Estado', lista('estado', categorias.estados, '', { vacio: 'Todos' })),
    campo('Pendientes', lista('pendiente',
      [{ valor: 'si', texto: 'Sin causa raíz' }], '', { vacio: 'Todos' })),
  ]);
  barra.querySelectorAll('select').forEach(s => s.addEventListener('change', () => {
    if (s.name === 'pendiente') filtros.solo_sin_causa_raiz = s.value === 'si';
    else filtros[s.name] = s.value;
    cargar();
  }));

  contenedor.appendChild(tarjeta(null, barra));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    const eventos = await api.obtener('/api/eventos', filtros);
    zona.replaceChildren(tarjeta(
      `${entero(eventos.length)} evento${eventos.length === 1 ? '' : 's'}`,
      buscador({
        filas: eventos,
        pista: 'Buscar por código, evento, categoría o riesgo…',
        filtros: [
          { etiqueta: 'Categoría', valor: e => e.tipo_evento },
          { etiqueta: 'Severidad', valor: e => e.severidad,
            orden: ['Crítica', 'Alta', 'Media', 'Baja'] },
          { etiqueta: 'Estado', valor: e => e.estado,
            orden: ['Registrado', 'En análisis', 'Cerrado'] },
          { etiqueta: 'Causa raíz', orden: ['Registrada', 'Pendiente'],
            valor: e => e.causa_raiz ? 'Registrada' : 'Pendiente' },
          { etiqueta: 'Factor', valor: e => e.factor_ro },
        ],
        texto: e => [e.codigo, e.titulo, e.descripcion, e.tipo, e.tipo_evento, e.factor_ro,
                     e.estado, e.severidad, e.causa_raiz, e.leccion_aprendida,
                     e.reportado_por].join(' '),
        pintar: visibles => cuadro([
        { titulo: 'Código', clase: 'codigo', celda: e => e.codigo },
        { titulo: 'Evento', celda: e => n('div', {}, [
            n('div', { texto: e.titulo }),
            n('span', { clase: 'sub', texto: e.tipo_evento || 'Sin clasificar' }),
          ]) },
        { titulo: 'Ocurrencia', clase: 'cifra', celda: e => fecha(e.fecha_ocurrencia) },
        { titulo: 'Bruta', clase: 'cifra derecha', celda: e => soles(e.perdida_bruta) },
        { titulo: 'Recuperado', clase: 'cifra derecha', celda: e => soles(e.recuperacion) },
        { titulo: 'Neta', clase: 'cifra derecha', celda: e => soles(e.perdida_neta) },
        { titulo: 'Severidad', clase: 'centro', celda: e => chip(e.severidad) },
        { titulo: 'Causa raíz', clase: 'centro',
          celda: e => e.causa_raiz ? chip('Registrada', 'verde') : chip('Pendiente', 'ambar') },
        { titulo: 'Estado', celda: e => e.estado },
        { titulo: '', clase: 'derecha', celda: e => n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
            e.riesgo_id ? n('a', { clase: 'boton menudo', href: `#/riesgos/${e.riesgo_id}`, texto: 'Riesgo' }) : null,
            /* El plan se crea DESDE el evento, que es donde empieza el flujo real: ocurre
               algo, se analiza la causa raíz, y de ahí nace la acción correctiva. Obligar a
               ir a Planes y buscar el evento en un desplegable de cuarenta es hacer el
               camino al revés. */
            puede('plan:crear')
              ? n('button', { clase: 'boton menudo', texto: 'Plan de acción',
                              title: 'Registrar el plan que corrige lo que causó este evento',
                              onClick: ev => {
                                ev.stopPropagation();
                                dialogoPlanDeEvento(e, cargar);
                              } })
              : null,
            puede('evento:cerrar') && e.estado !== 'Cerrado'
              ? n('button', { clase: 'boton menudo', texto: 'Cerrar',
                              onClick: ev => {
                                ev.stopPropagation();
                                dialogoCerrarEvento(e, cargar);
                              } })
              : null,
            n('button', { clase: 'boton menudo', texto: 'Evidencia',
                          onClick: ev => {
                            ev.stopPropagation();
                            dialogoEvidencia('evento_riesgo', e, cargar);
                          } }),
            ...botonesRetiro('evento', e, cargar),
          ]) },
      ], visibles, {
        alPulsar: e => dialogoDetalleEvento(e, {
          evidencia: () => dialogoEvidencia('evento_riesgo', e, cargar),
          cerrar: () => dialogoCerrarEvento(e, cargar),
          /* No se conecta «modificar»: el diálogo de eventos que existe CREA uno nuevo, y
             pasarle un evento existente registraría otro en lugar de corregirlo. Es mejor que el
             botón no aparezca que que haga algo distinto de lo que dice. */
        }),
        vacio: 'Ningún evento coincide con los filtros.',
        invitacion: 'Registrar los eventos es lo que permite comparar la matriz con la realidad.',
      }),
      }), null, true));
  }

  await cargar();
  return contenedor;
}

async function dialogoEvento(categorias, alTerminar) {
  const riesgos = await api.obtener('/api/riesgos', { limite: 500 });

  dialogoForma({
    titulo: 'Registrar un evento de pérdida',
    ancho: true,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'Si asocias el evento a un riesgo, hereda su clasificación y el sistema compara '
             + 'la frecuencia observada con la probabilidad estimada.',
      }),
      campo('Título', entrada('titulo', { requerido: true }),
        'Qué ocurrió, en una línea.'),
      campo('Descripción', area('descripcion')),
      campo('Riesgo asociado', lista('riesgo_id',
        riesgos.map(r => ({ valor: r.id, texto: `${r.codigo} — ${r.nombre}` })), '',
        { vacio: 'Sin asociar' })),
      n('div', { clase: 'fila c2' }, [
        campo('Categoría de evento', lista('tipo_evento', categorias.categorias_basilea, '',
          { vacio: 'Heredar del riesgo' })),
        campo('Factor de riesgo', lista('factor_ro', categorias.factores_ro, '',
          { vacio: 'Heredar del riesgo' })),
      ]),
      n('div', { clase: 'fila c3' }, [
        campo('Ocurrencia', entrada('fecha_ocurrencia', { tipo: 'date', max: hoy() })),
        campo('Descubrimiento', entrada('fecha_descubrimiento', { tipo: 'date', max: hoy() })),
        campo('Contabilización', entrada('fecha_contabilizacion', { tipo: 'date' })),
      ]),
      n('div', { clase: 'fila c3' }, [
        campo('Pérdida bruta S/', entrada('perdida_bruta', {
          tipo: 'number', paso: '0.01', min: 0, valor: 0 })),
        campo('Recuperación S/', entrada('recuperacion', {
          tipo: 'number', paso: '0.01', min: 0, valor: 0 })),
        campo('Pérdida evitada S/', entrada('perdida_potencial', {
          tipo: 'number', paso: '0.01', min: 0, valor: 0 })),
      ]),
      campo('Causa raíz', area('causa_raiz'),
        'Puede quedar pendiente, pero el cierre del evento la exige.'),
    ],
    etiquetaGuardar: 'Registrar evento',
    alGuardar: async datos => {
      aNumeros(datos, ['riesgo_id', 'perdida_bruta', 'recuperacion', 'perdida_potencial']);
      const r = await api.crear('/api/eventos', datos);
      nota(`Evento ${r.evento.codigo} registrado. Pérdida neta ${soles(r.evento.perdida_neta)}, `
         + `severidad ${r.evento.severidad}.`);
      for (const alerta of r.alertas_de_matriz) nota(alerta, 'ojo', 13);
      if (alTerminar) await alTerminar();
    },
  });
}

function dialogoCerrarEvento(evento, alTerminar) {
  dialogoForma({
    titulo: `Cerrar ${evento.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'Cerrar un evento sin causa raíz es la forma más común de perder el valor de la '
             + 'base: queda el importe pero no el aprendizaje.',
      }),
      campo('Causa raíz', area('causa_raiz', { requerido: true }),
        'Por qué ocurrió, no qué ocurrió. Mínimo quince caracteres.'),
      campo('Lección aprendida', area('leccion_aprendida')),
    ],
    etiquetaGuardar: 'Cerrar evento',
    alGuardar: async datos => {
      await api.crear(`/api/eventos/${evento.id}/cerrar`, datos);
      nota(`Evento ${evento.codigo} cerrado.`);
      if (alTerminar) await alTerminar();
    },
  });
}

/* ══════════════════════════════════════════════════════════════════════════
   INDICADORES
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaIndicadores(inicial = {}) {
  const contenedor = n('div');
  const zona = n('div');
  const filtros = { tipo: '', estado: '', solo_vencidos: '' };
  /* Los filtros que traiga la dirección se aplican encima: es lo que permite que una cifra
     del tablero lleve al listado ya acotado a lo que esa cifra cuenta. */
  for (const [clave, valor] of Object.entries(inicial)) {
    if (clave in filtros) filtros[clave] = valor;
  }

  const tablero = await api.obtener('/api/kris/tablero');

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Vigilancia · alerta temprana' }),
      n('h1', { texto: 'Indicadores' }),
      n('p', {
        clase: 'apunte',
        texto: 'Un indicador sirve si tiene umbrales accionables y se mide cuando toca. '
             + 'El sistema verifica que los umbrales sean coherentes con el sentido del indicador.',
      }),
    ]),
    puede('kri:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Definir un indicador',
            onClick: () => dialogoIndicador(null, cargar),
          }),
        ])
      : null,
  ]));
  /* Si llegó acotado desde el tablero, se dice con qué criterio y se ofrece quitarlo. */
  const acotado = Object.keys(inicial).filter(k => k in filtros && inicial[k]);
  if (acotado.length) {
    const nombres = {
      estado: `semáforo en ${String(filtros.estado).toLowerCase()}`,
      solo_vencidos: 'indicadores con medición atrasada',
      tipo: `tipo «${filtros.tipo}»`,
    };
    contenedor.appendChild(avisoFiltrado(
      acotado.map(k => nombres[k] || k).join(' y '),
      () => { location.hash = '#/indicadores'; },
    ));
  }


  const e = tablero.por_estado;
  contenedor.appendChild(n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
    n('div', { clase: 'cifrero calma' }, [
      n('div', { clase: 'valor', texto: entero(e['Verde'] || 0) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'En verde' }),
    ]),
    n('div', { clase: 'cifrero aviso' }, [
      n('div', { clase: 'valor', texto: entero(e['Ámbar'] || 0) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'En ámbar' }),
    ]),
    n('div', { clase: 'cifrero alerta' }, [
      n('div', { clase: 'valor', texto: entero(e['Rojo'] || 0) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'En rojo' }),
      n('div', { clase: 'nota', texto: 'Requieren plan de acción.' }),
    ]),
    n('div', { clase: 'cifrero' + (tablero.mediciones_vencidas.length ? ' aviso' : '') }, [
      n('div', { clase: 'valor', texto: entero(tablero.mediciones_vencidas.length) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Sin medir' }),
      n('div', { clase: 'nota', texto: 'La medición del periodo está atrasada.' }),
    ]),
  ]));

  contenedor.appendChild(await mapaDeIndicadores());

  const barra = n('div', { clase: 'filtros' }, [
    campo('Categoría', lista('tipo', await categoriasRiesgo(), '', { vacio: 'Todas' })),
    campo('Estado', lista('estado', ['Verde', 'Ámbar', 'Rojo', 'Sin medición'], '', { vacio: 'Todos' })),
    campo('Pendientes', lista('pendiente',
      [{ valor: 'si', texto: 'Medición atrasada' }], '', { vacio: 'Todos' })),
  ]);
  barra.querySelectorAll('select').forEach(s => s.addEventListener('change', () => {
    if (s.name === 'pendiente') filtros.solo_vencidos = s.value === 'si';
    else filtros[s.name] = s.value;
    cargar();
  }));

  contenedor.appendChild(tarjeta(null, barra));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    const kris = await api.obtener('/api/kris', filtros);
    zona.replaceChildren(tarjeta(
      `${entero(kris.length)} indicador${kris.length === 1 ? '' : 'es'}`,
      buscador({
        filas: kris,
        pista: 'Buscar por código, indicador, responsable o riesgo…',
        filtros: [
          { etiqueta: 'Semáforo', valor: k => k.estado_actual,
            orden: ['Rojo', 'Ámbar', 'Verde', 'Sin medición'] },
          { etiqueta: 'Tendencia', valor: k => k.tendencia,
            orden: ['Deteriora', 'Estable', 'Mejora', 'Sin tendencia'] },
          { etiqueta: 'Frecuencia', valor: k => k.frecuencia },
          { etiqueta: 'Medición', orden: ['Vencida', 'Al día'],
            valor: k => k.medicion_vencida ? 'Vencida' : 'Al día' },
          { etiqueta: 'Responsable', valor: k => k.responsable },
        ],
        texto: k => [k.codigo, k.nombre, k.descripcion, k.unidad, k.frecuencia, k.tipo,
                     k.responsable, k.correo_responsable, k.estado_actual, k.tendencia,
                     k.fuente_datos, k.formula, k.periodo_actual].join(' '),
        pintar: visibles => cuadro([
        { titulo: 'Código', clase: 'codigo', celda: k => k.codigo },
        { titulo: 'Indicador', clase: 'ancho', celda: k => n('div', {}, [
            n('div', { estilo: 'font-weight:600', title: k.descripcion || '',
                       texto: k.nombre }),
            /* La descripción NO va como texto en la fila: con ocho columnas más, la del
               indicador se estrangula y un párrafo la convierte en una tira vertical de
               cuatro palabras por línea. Va como título emergente —se lee al posar el
               cursor— y completa en la ficha. */
            n('span', { clase: 'sub', title: k.descripcion || '',
                        texto: `${k.tipo} · ${k.frecuencia} · ${k.sentido}` }),
          ]) },
        { titulo: 'Valor', clase: 'cifra derecha',
          celda: k => k.valor_actual === null ? '—' : `${score(k.valor_actual)} ${k.unidad}` },
        { titulo: 'Periodo', clase: 'cifra', celda: k => k.periodo_actual || '—' },
        { titulo: 'V / Á / R', clase: 'cifra derecha',
          celda: k => `${score(k.umbral_verde)} / ${score(k.umbral_ambar)} / ${score(k.umbral_rojo)}` },
        { titulo: 'Estado', clase: 'centro', celda: k => chip(k.estado_actual) },
        { titulo: 'Tendencia', celda: k => k.tendencia === 'Deteriora'
            ? chip('Deteriora', 'rojo')
            : k.tendencia === 'Mejora' ? chip('Mejora', 'verde') : k.tendencia },
        { titulo: 'Próxima medición', clase: 'cifra', celda: k => n('span', {}, [
            document.createTextNode(fecha(k.fecha_proxima_medicion) + ' '),
            k.medicion_vencida ? chip('Atrasada', 'rojo') : null,
          ]) },
        { titulo: '', clase: 'derecha', celda: k => n('div', {
            estilo: 'display:flex;gap:6px;justify-content:flex-end',
            /* La fila entera abre la ficha del indicador, así que los botones detienen la
               propagación: pulsar «Desestimar» no debe además navegar a otra pantalla. */
            onClick: ev => ev.stopPropagation(),
          }, [
            k.puedo_medir
              ? n('button', { clase: 'boton menudo', texto: 'Medir',
                              onClick: () => dialogoMedir(k, cargar) })
              : null,
            ...botonesRetiro('kri', k, cargar),
          ]) },
      ], visibles, {
        alPulsar: k => { location.hash = `#/indicadores/${k.id}`; },
        vacio: 'Ningún indicador coincide con los filtros.',
        invitacion: 'Define indicadores para detectar el deterioro antes de que ocurra la pérdida.',
      }),
      }), null, true));
  }

  await cargar();
  return contenedor;
}

/* ── Mapa de calor de indicadores ────────────────────────────────────────── */

async function mapaDeIndicadores() {
  const datos = await api.obtener('/api/kris/mapa-calor');

  const rejilla = mapaDeCalor({
    filas: datos.semaforos.map(s => ({ nivel: s.nivel, etiqueta: s.etiqueta })),
    columnas: datos.tendencias.map(t => ({ nivel: t.nivel, etiqueta: t.etiqueta })),
    esquina: { vertical: 'Semáforo', horizontal: '↓  Tendencia →' },
    celdas: datos.celdas.map(c => ({
      fila: c.semaforo,
      columna: c.tendencia,
      fichas: c.indicadores.map(k => ({
        codigo: k.codigo.replace(/^KRI-/, ''),
        titulo: `${k.codigo} — ${k.nombre} · ${score(k.valor_actual)} ${k.unidad} · `
              + `${k.estado}, ${k.tendencia.toLowerCase()}`
              + (k.medicion_vencida ? ' · medición atrasada' : ''),
        id: k.id,
      })),
    })),
    /* Preocupación = qué tan mal está más qué tan mal va. Un verde que se deteriora
       (fila 1, columna 3) pesa tanto como un ámbar estable: es la alerta temprana. */
    tono: (semaforo, tendencia) => {
      if (semaforo === 4) return null;                    // sin medición: sin tinte
      const preocupacion = semaforo + (tendencia === 3 ? 2 : tendencia === 2 ? 1 : 0);
      if (preocupacion >= 5) return 'Muy alto';
      if (preocupacion >= 4) return 'Alto';
      if (preocupacion >= 3) return 'Moderado';
      return 'Bajo';
    },
    alPulsarFicha: ficha => { location.hash = `#/indicadores/${ficha.id}`; },
  });

  return tarjetaMapa(
    'Mapa de calor · dónde está y hacia dónde va',
    rejilla,
    datos.lectura,
    pieDeMapa(datos.total_ubicados, 0, ''),
  );
}

/* ── Ficha de un indicador ──────────────────────────────────────────────── */

/* Corregir el valor de una medición.

   No permite mover el periodo ni la fecha: eso convertiría la corrección en un borrado y un
   alta encubiertos, y el historial dejaría de contar lo que pasó. Solo el valor y su
   comentario. */
function dialogoCorregirMedicion(kri, medicion, alTerminar) {
  dialogoForma({
    titulo: `Corregir la medición de ${medicion.periodo}`,
    campos: [
      n('p', { clase: 'aviso-forma dato',
               texto: `${kri.codigo} · registrada el ${fecha(medicion.fecha)}`
                    + `${medicion.registrado_por ? ` por ${medicion.registrado_por}` : ''}. `
                    + `Valor actual: ${score(medicion.valor)} ${kri.unidad} (${medicion.estado}).` }),
      campo('Valor corregido', entrada('valor', {
        tipo: 'number', paso: 'any', valor: medicion.valor, requerido: true }),
        `En ${kri.unidad}. El semáforo se recalcula solo.`),
      campo('Comentario', area('comentario', { valor: medicion.comentario || '' }),
        'El del periodo. Déjalo como está si no cambia.'),
      campo('Motivo de la corrección', area('motivo', { requerido: true }),
        'Mínimo diez caracteres. No se guarda en la medición: queda en la pista de '
      + 'auditoría, donde nadie puede editarlo después.'),
    ],
    etiquetaGuardar: 'Corregir',
    alGuardar: async datos => {
      aNumeros(datos, ['valor']);
      const r = await api.ajustar(
        `/api/kris/${kri.id}/medicion/${medicion.id}`, datos);
      nota(r.mensaje, 'hecho', 10);
      if (alTerminar) await alTerminar();
    },
  });
}


export async function vistaIndicador(id) {
  const contenedor = n('div');

  async function pintar() {
    const [kri, serie] = await Promise.all([
      api.obtener(`/api/kris/${id}`),
      api.obtener(`/api/kris/${id}/serie`),
    ]);

    const acciones = [n('a', { clase: 'boton', href: '#/indicadores', texto: '← Indicadores' })];
    if (puede('kri:editar')) acciones.push(n('button', {
      clase: 'boton', texto: 'Modificar', onClick: () => dialogoIndicador(kri, pintar),
    }));
    /* El servidor dice si esta persona puede medir ESTE indicador: tener «kri:medir» no
       basta, hay que responder por él. Ofrecer el botón a quien va a recibir un 403 es la
       peor forma de comunicar un permiso. */
    if (kri.puedo_medir) acciones.push(n('button', {
      clase: 'boton principal', texto: 'Registrar medición',
      onClick: () => dialogoMedir(kri, pintar),
    }));

    contenedor.replaceChildren(
      n('div', { clase: 'encabezado-vista' }, [
        n('div', {}, [
          n('div', { clase: 'rotulo', texto: `${kri.codigo} · ${kri.tipo} · ${kri.frecuencia}` }),
          n('h1', { texto: kri.nombre }),
          /* La fórmula y la descripción responden preguntas distintas —cómo se calcula y qué
             vigila— así que se muestran las dos. Antes una tapaba a la otra: un indicador con
             fórmula registrada ocultaba su descripción sin que nadie lo notara. */
          n('p', { clase: 'apunte',
                   texto: kri.formula || 'Sin fórmula registrada.' }),
          kri.descripcion
            ? n('p', { clase: 'sub', estilo: 'max-width:70ch;margin-top:2px',
                       texto: kri.descripcion })
            : null,
        ]),
        n('div', { clase: 'acciones-vista' }, acciones),
      ]),

      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: kri.valor_actual === null ? '—' : score(kri.valor_actual) }),
          n('div', { clase: 'etiqueta rotulo', texto: `Valor actual · ${kri.unidad}` }),
          n('div', { estilo: 'margin-top:6px' }, [chip(kri.estado_actual)]),
          n('div', { clase: 'nota', texto: kri.periodo_actual ? `Periodo ${kri.periodo_actual}` : '' }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', estilo: 'font-size:19px', texto: kri.tendencia }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Tendencia' }),
          n('div', { clase: 'nota',
                     texto: `Sentido ${kri.sentido}: ${kri.sentido === 'ascendente'
                       ? 'un valor más alto es peor' : 'un valor más bajo es peor'}.` }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', estilo: 'font-size:17px',
                     texto: `${score(kri.umbral_verde)} · ${score(kri.umbral_ambar)} · ${score(kri.umbral_rojo)}` }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Umbrales verde · ámbar · rojo' }),
        ]),
        n('div', { clase: 'cifrero' + (kri.medicion_vencida ? ' aviso' : '') }, [
          n('div', { clase: 'valor', estilo: 'font-size:19px', texto: fecha(kri.fecha_proxima_medicion) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Próxima medición' }),
          n('div', { clase: 'nota', texto: `${entero(kri.total_mediciones)} mediciones registradas` }),
        ]),
      ]),

      tarjeta('Serie de mediciones', grafico(serie)),

      tarjeta('Mediciones', cuadro([
        { titulo: 'Periodo', clase: 'cifra', celda: m => m.periodo },
        { titulo: 'Fecha', clase: 'cifra', celda: m => fecha(m.fecha) },
        { titulo: 'Valor', clase: 'cifra derecha', celda: m => `${score(m.valor)} ${kri.unidad}` },
        { titulo: 'Estado', clase: 'centro', celda: m => chip(m.estado) },
        { titulo: 'Comentario', celda: m => m.comentario || '—' },
        /* Corregir una medición ya asentada es del Administrador, no de quien la registra.
           Una serie histórica que cualquiera puede reescribir no sustenta nada ante una
           revisión, y es justo lo que un indicador tiene que sostener. */
        { titulo: '', clase: 'derecha', celda: m => puede('config:administrar')
            ? n('button', { clase: 'boton menudo', texto: 'Corregir',
                            title: 'Corregir el valor de esta medición',
                            onClick: ev => {
                              ev.stopPropagation();
                              dialogoCorregirMedicion(kri, m, pintar);
                            } })
            : '' },
      ], [...serie.mediciones].reverse(), {
        vacio: 'Este indicador no tiene mediciones.',
        invitacion: 'Registra la primera medición para que empiece a semaforizar.',
      }), null, true),
    );
  }

  await pintar();
  return contenedor;
}

function grafico(serie) {
  if (!serie.mediciones.length) {
    return n('p', { clase: 'ayuda', texto: 'Sin mediciones para graficar.' });
  }
  const valores = serie.mediciones.map(m => m.valor);
  const umbrales = [serie.umbrales.verde, serie.umbrales.ambar, serie.umbrales.rojo];
  const maximo = Math.max(...valores, ...umbrales) || 1;

  return n('div', {}, [
    n('div', { clase: 'serie' }, serie.mediciones.map(m => n('div', {
      clase: `punto ${m.estado === 'Ámbar' ? 'ambar' : m.estado.toLowerCase()}`,
      title: `${m.periodo}: ${score(m.valor)} — ${m.estado}`,
    }, [
      n('i', { estilo: `height:${Math.max(3, (m.valor / maximo) * 100)}%` }),
    ]))),
    n('div', { clase: 'serie-pie' }, [
      n('span', { texto: serie.mediciones[0].periodo }),
      n('span', { texto: `máximo del gráfico ${score(maximo)} ${serie.unidad}` }),
      n('span', { texto: serie.mediciones[serie.mediciones.length - 1].periodo }),
    ]),
  ]);
}

/* ── Alta y medición ────────────────────────────────────────────────────── */

async function dialogoIndicador(kri, alTerminar) {
  const esNuevo = !kri;
  const riesgos = await api.obtener('/api/riesgos', { limite: 500 });
  const cats = await categoriasRiesgo();

  dialogoForma({
    titulo: esNuevo ? 'Definir un indicador' : `Modificar ${kri.codigo}`,
    ancho: true,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'En un indicador ascendente (más alto es peor) el orden debe ser verde ≤ ámbar ≤ rojo. '
             + 'En uno descendente se invierte. Un umbral mal ordenado semaforiza al revés, '
             + 'así que el sistema lo rechaza al guardar.',
      }),
      /* Nombre y descripción son cosas distintas y el formulario solo ofrecía la primera, así
         que la explicación entera acababa dentro del nombre: en la lista se leían párrafos de
         trescientos caracteres donde debía haber una etiqueta, y el tablero quedaba ilegible. */
      campo('Nombre', entrada('nombre', { valor: kri && kri.nombre, requerido: true }),
        'Corto y reconocible: «Descuadres de caja por mes». El detalle va abajo.'),
      campo('Descripción', area('descripcion', {
        valor: kri && kri.descripcion, filas: 3 }),
        'Qué mide, qué vigila y por qué importa. Sin límite de caracteres; aparece en la '
      + 'ficha del indicador, no en los listados.'),
      campo('Fórmula', entrada('formula', { valor: kri && kri.formula }),
        'Cómo se calcula la métrica, por ejemplo «incidentes Sev.1 / mes».'),
      n('div', { clase: 'fila c3' }, [
        campo('Categoría', lista('tipo', cats, kri ? kri.tipo : (cats[0] || {}).valor,
          { vacio: false })),
        campo('Unidad', entrada('unidad', { valor: kri ? kri.unidad : '%' })),
        campo('Frecuencia', lista('frecuencia',
          ['Diaria', 'Semanal', 'Mensual', 'Trimestral', 'Semestral', 'Anual'],
          kri ? kri.frecuencia : 'Mensual', { vacio: false })),
      ]),
      campo('Sentido', lista('sentido', [
        { valor: 'ascendente', texto: 'Ascendente — un valor más alto es peor' },
        { valor: 'descendente', texto: 'Descendente — un valor más bajo es peor' },
      ], kri ? kri.sentido : 'ascendente', { vacio: false })),
      n('div', { clase: 'fila c3' }, [
        campo('Umbral verde', entrada('umbral_verde', {
          tipo: 'number', paso: 'any', valor: kri && kri.umbral_verde, requerido: true })),
        campo('Umbral ámbar', entrada('umbral_ambar', {
          tipo: 'number', paso: 'any', valor: kri && kri.umbral_ambar, requerido: true })),
        campo('Umbral rojo', entrada('umbral_rojo', {
          tipo: 'number', paso: 'any', valor: kri && kri.umbral_rojo, requerido: true })),
      ]),
      campo('Riesgo asociado', lista('riesgo_id',
        riesgos.map(r => ({ valor: r.id, texto: `${r.codigo} — ${r.nombre}` })),
        kri && kri.riesgo_id, { vacio: 'Sin asociar' })),
      n('div', { clase: 'fila c2' }, [
        // El indicador guarda su responsable como texto: sin vínculo con la cuenta.
        camposResponsable(kri || {}, [], { conCuenta: false }),
      ]),
      campo('Fuente de datos', entrada('fuente_datos', { valor: kri && kri.fuente_datos })),
    ],
    etiquetaGuardar: esNuevo ? 'Definir indicador' : 'Guardar cambios',
    alGuardar: async datos => {
      aNumeros(datos, ['umbral_verde', 'umbral_ambar', 'umbral_rojo', 'riesgo_id']);
      if (esNuevo) {
        const creado = await api.crear('/api/kris', datos);
        nota(`Indicador ${creado.codigo} definido. Registra su primera medición.`);
      } else {
        await api.ajustar(`/api/kris/${kri.id}`, datos);
        nota('Indicador actualizado.');
      }
      if (alTerminar) await alTerminar();
    },
  });
}

function dialogoMedir(kri, alTerminar) {
  dialogoForma({
    titulo: `Medir ${kri.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: `${kri.nombre}. Umbrales ${score(kri.umbral_verde)} / ${score(kri.umbral_ambar)} / `
             + `${score(kri.umbral_rojo)} ${kri.unidad}, sentido ${kri.sentido}.`,
      }),
      campo('Valor medido', entrada('valor', {
        tipo: 'number', paso: 'any', requerido: true }), `Expresado en ${kri.unidad}.`),
      campo('Fecha de la medición', entrada('fecha', { tipo: 'date', valor: hoy(), max: hoy() }),
        'El periodo se deriva de esta fecha y de la frecuencia del indicador.'),
      campo('Comentario', area('comentario')),
      campo('Si el periodo ya tiene medición', lista('sobrescribir',
        [{ valor: 'true', texto: 'Corregirla' }], 'false', { vacio: 'Avisarme' })),
    ],
    etiquetaGuardar: 'Registrar medición',
    alGuardar: async datos => {
      aNumeros(datos, ['valor']);
      datos.sobrescribir = datos.sobrescribir === 'true';
      const r = await api.crear(`/api/kris/${kri.id}/medicion`, datos);
      nota(`${kri.codigo} periodo ${r.medicion.periodo}: ${score(r.medicion.valor)} ${kri.unidad} `
         + `→ ${r.medicion.estado}.`, r.medicion.estado === 'Rojo' ? 'falla' : 'hecho');
      if (r.accion_requerida) nota(r.accion_requerida, 'ojo', 11);
      if (alTerminar) await alTerminar();
    },
  });
}
