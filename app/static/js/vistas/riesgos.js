/* Matriz de riesgos: listado con filtros de trabajo y ficha de detalle.

   La ficha reúne en una pantalla lo que el analista necesita para decidir:
   la valoración inherente, los controles que la mitigan, el residual que
   resulta, los planes abiertos y las veces que el riesgo se materializó. */

import { api, puede } from '../api.js';

import { botonesRetiro } from './retiro.js';
import {
  avisoFiltrado,
  aNumeros, area, campo, camposResponsable, cargando, cerrarDialogo, chip, confirmar, cuadro,
  cuentasAsignables, dialogoForma, entrada,
  entero, fecha, lista, n, nota, notaError, pct, pestanas, progreso, score, soles, tarjeta,
} from '../ui.js';
import {
  formaControl, dialogoEvaluarControl, dialogoEvidencia, dialogoPlan, dialogoPlanDeControl,
  dialogoAvance,
} from './tratamiento.js';
import { tarjetaEvidencias } from './evidencias.js';

let taxonomias = null;

/* El perfil de una categoría decide qué campos se piden, no su código.
   Mientras las taxonomías no hayan llegado, devuelve null y quien pregunta no asume nada. */
export function perfilDe(tipo) {
  if (!taxonomias || !taxonomias.tipos_riesgo) return null;
  const encontrado = taxonomias.tipos_riesgo.find(x => x.codigo === tipo);
  return encontrado ? encontrado.perfil : null;
}
async function tax() {
  if (!taxonomias) taxonomias = await api.obtener('/api/catalogos/taxonomias');
  return taxonomias;
}

/* ══════════════════════════════════════════════════════════════════════════
   LISTADO
   ══════════════════════════════════════════════════════════════════════════ */

const filtros = { tipo: '', criticidad: '', valoracion: '', estado: '', texto: '',
                  solo_sin_controles: '' };

export async function vistaRiesgos(inicial = {}) {
  const t = await tax();
  const contenedor = n('div');
  const zona = n('div');

  /* La pantalla puede llegar acotada desde una cifra del tablero. Solo se sobrescriben los
     filtros si la dirección trae alguno: si no, se conservan los que el usuario había puesto,
     para no perderlos al volver de una ficha. */
  const desdeDireccion = Object.keys(inicial).filter(k => k in filtros || k === 'solo_sin_controles');
  if (desdeDireccion.length) {
    for (const clave of Object.keys(filtros)) filtros[clave] = '';
    filtros.solo_sin_controles = '';
    for (const clave of desdeDireccion) filtros[clave] = inicial[clave];
  }

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Matriz de riesgos' }),
      n('h1', { texto: 'Riesgos' }),
      n('p', {
        clase: 'apunte',
        texto: 'Seguridad de la información, continuidad del negocio y riesgo operacional. '
             + 'Pulsa una fila para abrir la ficha del riesgo.',
      }),
    ]),
    puede('riesgo:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Registrar un riesgo',
            onClick: () => dialogoRiesgo(t, null, cargar),
          }),
        ])
      : null,
  ]));
  /* Si la pantalla llegó acotada desde una cifra del tablero, se dice con qué criterio y se
     ofrece quitarlo. Sin esto, el usuario ve una lista corta sin saber por qué. */
  if (desdeDireccion.length) {
    const nombres = {
      valoracion: `valoración «${filtros.valoracion}»`,
      criticidad: `criticidad «${filtros.criticidad}»`,
      solo_sin_controles: 'riesgos sin ningún control evaluado',
      tipo: `tipo «${filtros.tipo}»`,
      estado: `estado «${filtros.estado}»`,
    };
    contenedor.appendChild(avisoFiltrado(
      desdeDireccion.map(k => nombres[k] || k).join(' y '),
      () => { location.hash = '#/riesgos'; },
    ));
  }


  const barra = n('div', { clase: 'filtros' }, [
    campo('Tipo', lista('tipo', t.tipos_riesgo.map(x => ({ valor: x.codigo, texto: x.nombre })),
      filtros.tipo, { vacio: 'Todos' })),
    campo('Criticidad residual', lista('criticidad',
      ['Bajo', 'Moderado', 'Alto', 'Muy alto'], filtros.criticidad, { vacio: 'Todas' })),
    campo('Valoración', lista('valoracion',
      ['Aceptable', 'Sujeto a monitoreo', 'Inaceptable'], filtros.valoracion, { vacio: 'Todas' })),
    campo('Estado', lista('estado', t.estados_riesgo, filtros.estado, { vacio: 'Todos' })),
    campo('Buscar', entrada('texto', { valor: filtros.texto, pista: 'Código, nombre o causa' })),
    n('button', { clase: 'boton', texto: 'Limpiar', onClick: limpiar }),
  ]);

  barra.querySelectorAll('select').forEach(s => s.addEventListener('change', () => {
    filtros[s.name] = s.value; cargar();
  }));
  const buscador = barra.querySelector('input[name=texto]');
  let reloj = null;
  buscador.addEventListener('input', () => {
    clearTimeout(reloj);
    reloj = setTimeout(() => { filtros.texto = buscador.value.trim(); cargar(); }, 320);
  });

  function limpiar() {
    Object.keys(filtros).forEach(k => filtros[k] = '');
    barra.querySelectorAll('select').forEach(s => s.value = '');
    buscador.value = '';
    cargar();
  }

  contenedor.appendChild(tarjeta(null, barra));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    const riesgos = await api.obtener('/api/riesgos', filtros);
    zona.replaceChildren(tarjeta(
      `${entero(riesgos.length)} riesgo${riesgos.length === 1 ? '' : 's'}`,
      cuadroRiesgos(riesgos, t, cargar),
      null, true));
  }

  await cargar();
  return contenedor;
}

/* Recibe la taxonomía y la recarga para poder ofrecer «Modificar» en cada fila: sin ellas
   habría que abrir la ficha para corregir un dedazo. */
function cuadroRiesgos(riesgos, t, cargar) {
  return cuadro([
    { titulo: 'Código', clase: 'codigo', celda: r => r.codigo },
    { titulo: 'Tipo', clase: 'centro', celda: r => chip(r.tipo, 'marca') },
    { titulo: 'Riesgo', celda: r => n('div', {}, [
        n('div', { texto: r.nombre }),
        n('span', { clase: 'sub', texto: [r.factor_ro, r.dimension_si].filter(Boolean).join(' · ') }),
      ]) },
    { titulo: 'P', clase: 'cifra centro', celda: r => r.nivel_probabilidad },
    { titulo: 'I', clase: 'cifra centro', celda: r => r.nivel_impacto },
    { titulo: 'Inherente', clase: 'cifra derecha', celda: r => score(r.score_inherente) },
    { titulo: 'Controles', clase: 'centro',
      celda: r => r.solidez_controles === null
        ? chip('Sin evaluar', 'neutro')
        : n('span', { clase: 'cifra', texto: pct(r.solidez_controles) }) },
    { titulo: 'Residual', clase: 'cifra derecha', celda: r => score(r.score_residual) },
    { titulo: 'Criticidad', clase: 'centro',
      celda: r => chip(r.criticidad_residual || 'Sin evaluar') },
    { titulo: 'Valoración', clase: 'centro', celda: r => chip(r.valoracion || 'Sin valorar') },
    { titulo: 'Estado', celda: r => r.estado },
    /* Modificar desde la lista, sin tener que abrir la ficha. Detiene la propagación porque la
       fila entera navega al detalle: sin eso, pulsar el botón abriría la ficha y el diálogo a la
       vez. Desestimar sigue estando en la ficha, que es donde corresponde: retirar un riesgo de
       la gestión merece haber visto sus controles y sus planes antes. */
    { titulo: '', clase: 'derecha', celda: r => puede('riesgo:editar')
        ? n('button', {
            clase: 'boton menudo', texto: 'Modificar',
            onClick: evento => {
              evento.stopPropagation();
              dialogoRiesgo(t, r, cargar);
            },
          })
        : '' },
  ], riesgos, {
    alPulsar: r => { location.hash = `#/riesgos/${r.id}`; },
    vacio: 'Ningún riesgo coincide con los filtros.',
    invitacion: 'Ajusta los filtros o registra un riesgo nuevo.',
  });
}

/* ══════════════════════════════════════════════════════════════════════════
   ALTA Y EDICIÓN
   ══════════════════════════════════════════════════════════════════════════ */

export async function dialogoRiesgo(t, riesgo, alTerminar) {
  const catalogos = await api.obtener('/api/procesos');
  const areas = await api.obtener('/api/areas');
  const activos = await api.obtener('/api/activos');
  const cuentas = await cuentasAsignables();
  const esNuevo = !riesgo;

  const escalaP = t.escala_probabilidad.map(e => ({
    valor: e.nivel, texto: `${e.nivel} · ${e.etiqueta} — ${e.criterio} (factor ${e.factor})`,
  }));
  const escalaI = t.escala_impacto.map(e => ({
    valor: e.nivel, texto: `${e.nivel} · ${e.etiqueta} — ${e.criterio} (factor ${e.factor})`,
  }));

  const selectorTipo = lista('tipo', t.tipos_riesgo.map(x => ({ valor: x.codigo, texto: x.nombre })),
    riesgo ? riesgo.tipo : (t.tipos_riesgo[0] || {}).codigo, { vacio: false, requerido: true });

  const campoFactor = campo('Factor de riesgo',
    lista('factor_ro', t.factores_ro, riesgo && riesgo.factor_ro, { vacio: 'Sin definir' }),
    'Obligatorio en las categorías de perfil operacional.');
  const campoEvento = campo('Categoría de evento de pérdida',
    lista('tipo_evento', t.tipos_evento, riesgo && riesgo.tipo_evento, { vacio: 'Sin definir' }),
    'Las siete categorías de Basilea. Obligatoria en las categorías de perfil operacional.');
  const selectorDimension = lista('dimension_si', t.dimensiones_si,
    riesgo && riesgo.dimension_si, { vacio: 'Sin definir' });
  const campoDimension = campo('Dimensión afectada', selectorDimension,
    'Obligatoria en riesgo de seguridad de la información. El impacto se leerá de esta '
  + 'dimensión en el activo afectado.');

  /* Los activos se eligen con casillas y no con una lista desplegable porque un riesgo
     puede afectar a varios, y el impacto sale del más expuesto de todos. */
  const elegidos = new Set((riesgo && riesgo.activos || []).map(a => a.id));
  const avisoImpacto = n('div', { clase: 'ayuda', estilo: 'margin-top:8px' });

  function refrescarSugerencia() {
    const dimension = selectorDimension.value;
    const valorados = [...elegidos]
      .map(id => activos.find(a => a.id === id))
      .filter(Boolean)
      .map(a => ({
        codigo: a.codigo,
        valor: dimension === 'Confidencialidad' ? a.confidencialidad
             : dimension === 'Integridad' ? a.integridad
             : dimension === 'Disponibilidad' ? a.disponibilidad
             : Math.max(a.confidencialidad, a.integridad, a.disponibilidad),
      }));
    if (!valorados.length || !dimension) {
      avisoImpacto.textContent = 'Elige la dimensión y el activo afectado para ver el '
                               + 'impacto que sugiere el inventario.';
      return;
    }
    const mayor = valorados.reduce((a, b) => (b.valor > a.valor ? b : a));
    avisoImpacto.textContent =
      `El inventario sugiere impacto ${mayor.valor}: es la ${dimension.toLowerCase()} que `
    + `${mayor.codigo} tiene valorada en ${mayor.valor}, el más expuesto de los `
    + `${valorados.length} activos elegidos.`;
  }

  const listaActivos = n('div', { clase: 'casillas' },
    activos.length
      ? activos.map(a => {
          const casilla = n('input', {
            type: 'checkbox', value: String(a.id), checked: elegidos.has(a.id),
          });
          casilla.addEventListener('change', () => {
            if (casilla.checked) elegidos.add(a.id); else elegidos.delete(a.id);
            refrescarSugerencia();
          });
          return n('label', { clase: 'casilla' }, [
            casilla,
            n('span', {}, [
              n('span', { clase: 'codigo', texto: a.codigo }),
              n('span', { texto: ` ${a.nombre}` }),
              n('span', { clase: 'sub',
                          texto: `C${a.confidencialidad} I${a.integridad} `
                               + `D${a.disponibilidad} · criticidad ${a.criticidad}` }),
            ]),
          ]);
        })
      : [n('p', { clase: 'aviso-forma alerta',
                  texto: 'No hay activos de información registrados. Un riesgo de seguridad '
                       + 'necesita al menos uno, porque su impacto se ancla en el activo. '
                       + 'Regístralos en Administración → Activos de información.' })]);

  /* ── Proceso y subproceso ─────────────────────────────────────────────────
     Los subprocesos se filtran por el proceso elegido. Ofrecer los de toda la entidad
     obligaría a buscar entre decenas los cuatro que aplican, y es de donde salen los riesgos
     atribuidos al tramo equivocado.

     Se puede dejar en blanco: hay riesgos que son del proceso entero y no de un tramo. */
  const lProceso = lista('proceso_id',
    catalogos.map(p => ({ valor: p.id, texto: `${p.codigo} — ${p.nombre}` })),
    riesgo && riesgo.proceso_id, { vacio: 'Sin asignar' });

  const lSubproceso = lista('subproceso_id', [], riesgo && riesgo.subproceso_id,
                            { vacio: 'No aplica · es del proceso entero' });

  function refrescarSubprocesos() {
    const proceso = catalogos.find(p => String(p.id) === String(lProceso.value));
    const vivos = ((proceso && proceso.subprocesos) || []).filter(s => s.activo);
    const elegido = lSubproceso.value;

    lSubproceso.replaceChildren();
    lSubproceso.appendChild(n('option', { value: '',
                                          texto: 'No aplica · es del proceso entero' }));
    for (const s of vivos) {
      lSubproceso.appendChild(n('option', {
        value: String(s.id), texto: `${s.codigo} — ${s.nombre}` }));
    }
    // Se conserva la elección si el subproceso sigue perteneciendo al proceso.
    lSubproceso.value = vivos.some(s => String(s.id) === String(elegido)) ? elegido : '';
    campoSubproceso.hidden = !lProceso.value;
    avisoSinTramos.hidden = !(lProceso.value && !vivos.length);
  }

  const avisoSinTramos = n('p', { clase: 'ayuda', texto:
    'Este proceso todavía no tiene subprocesos declarados. Se pueden agregar en '
  + 'Administración → Procesos → Subprocesos.' });

  const campoProceso = campo('Proceso', lProceso);
  const campoSubproceso = campo('Subproceso', n('div', {}, [lSubproceso, avisoSinTramos]),
    'Déjalo en «No aplica» si el riesgo es del proceso entero y no de un tramo concreto.');

  lProceso.addEventListener('change', refrescarSubprocesos);
  refrescarSubprocesos();

  const campoActivos = campo('Activos de información afectados',
    n('div', {}, [listaActivos, avisoImpacto]),
    'Obligatorio en riesgo de seguridad. Puede afectar a varios: el impacto sale del más '
  + 'expuesto en la dimensión comprometida.');

  selectorDimension.addEventListener('change', refrescarSugerencia);

  /* El importe es propio del riesgo operacional y de continuidad: un riesgo de seguridad
     se valora por el daño al activo, y ofrecer las dos cosas invitaría a valorar dos veces
     con criterios distintos. */
  const campoImporte = campo('Impacto estimado en soles',
    entrada('impacto_soles', {
      tipo: 'number', paso: '0.01', min: 0,
      valor: riesgo && riesgo.impacto_soles,
    }),
    'Permite calcular la exposición económica. No aplica a riesgo de seguridad de la '
  + 'información.');

  /* La memoria de cálculo del importe. Opcional: hay riesgos cuyo monto es evidente y otros
     que salen de una estimación con supuestos. Un importe sin explicación es un número que
     nadie puede defender seis meses después, y es lo primero que pregunta una revisión. */
  const campoSustento = campo('¿Cómo se llegó a ese monto?',
    area('sustento_impacto', {
      filas: 3,
      valor: riesgo && riesgo.sustento_impacto,
      pista: 'Ej.: 120 operaciones/mes × S/ 850 de ticket medio × 3 días de indisponibilidad, '
           + 'según el histórico de 2025.',
    }),
    'Opcional. Supuestos, fuentes y cálculo. Queda con el riesgo, no en un archivo aparte.');

  function ajustarPorTipo() {
    // En modo edición el selector de tipo no se muestra (el tipo no se cambia),
    // así que la visibilidad se decide con el tipo que ya tiene el riesgo.
    const tipo = esNuevo ? selectorTipo.value : riesgo.tipo;
    const perfil = perfilDe(tipo);
    const operacional = perfil === 'operacional';
    const informacion = perfil === 'informacion';
    campoFactor.style.display = operacional ? '' : 'none';
    campoEvento.style.display = operacional ? '' : 'none';
    campoDimension.style.display = informacion ? '' : 'none';
    campoActivos.style.display = informacion ? '' : 'none';
    campoImporte.style.display = informacion ? 'none' : '';
    // El sustento acompaña al importe: si no hay monto, no hay monto que explicar.
    campoSustento.style.display = informacion ? 'none' : '';
    if (informacion) refrescarSugerencia();
  }
  selectorTipo.addEventListener('change', ajustarPorTipo);
  setTimeout(ajustarPorTipo, 0);

  dialogoForma({
    titulo: esNuevo ? 'Registrar un riesgo' : `Modificar ${riesgo.codigo}`,
    ancho: true,
    etiquetaGuardar: esNuevo ? 'Registrar riesgo' : 'Guardar cambios',
    campos: [
      esNuevo ? n('p', {
        clase: 'aviso-forma dato',
        texto: 'El código se genera solo, según la categoría: R-OPE-001, R-SIC-001, R-REP-001.',
      }) : null,

      n('div', { clase: 'fila c2' }, [
        esNuevo ? campo('Tipo de riesgo', selectorTipo) : null,
        campoProceso,
      ]),

      campoSubproceso,

      campo('Nombre del riesgo',
        entrada('nombre', { valor: riesgo && riesgo.nombre, requerido: true }),
        'Redáctalo como un evento que puede ocurrir, no como una debilidad.'),

      n('div', { clase: 'fila c2' }, [
        campo('Causa', area('causa', { valor: riesgo && riesgo.causa })),
        campo('Consecuencia', area('consecuencia', { valor: riesgo && riesgo.consecuencia })),
      ]),

      campoFactor, campoEvento, campoDimension, campoActivos,

      campo('Área', lista('area_id', areas.map(a => ({ valor: a.id, texto: a.nombre })),
        riesgo && riesgo.area_id, { vacio: 'Sin asignar' })),

      camposResponsable(riesgo || {}, cuentas),

      n('hr', { estilo: 'border:0;border-top:1px solid var(--linea-sua);margin:18px 0' }),
      n('div', { clase: 'rotulo', estilo: 'margin-bottom:10px', texto: 'Valoración inherente' }),

      campo('Probabilidad', lista('nivel_probabilidad', escalaP,
        riesgo ? riesgo.nivel_probabilidad : 3, { vacio: false, requerido: true })),
      campo('Impacto', lista('nivel_impacto', escalaI,
        riesgo ? riesgo.nivel_impacto : 3, { vacio: false, requerido: true })),
      campoImporte,
      campoSustento,

      n('div', { clase: 'fila c2' }, [
        campo('Estrategia de tratamiento',
          lista('estrategia', t.estrategias, riesgo && riesgo.estrategia, { vacio: 'Sin definir' })),
        !esNuevo ? campo('Estado', lista('estado', t.estados_riesgo, riesgo.estado, { vacio: false })) : null,
      ]),

      campo('Justificación de la estrategia',
        area('justificacion_estrategia', { valor: riesgo && riesgo.justificacion_estrategia })),
    ],
    alGuardar: async datos => {
      aNumeros(datos, ['nivel_probabilidad', 'nivel_impacto', 'impacto_soles',
                       'proceso_id', 'subproceso_id', 'area_id']);
      aNumeros(datos, ['responsable_id']);
      const tipo = esNuevo ? datos.tipo : riesgo.tipo;
      if (perfilDe(tipo) === 'informacion') {
        datos.activos = [...elegidos];
        delete datos.impacto_soles;
        delete datos.sustento_impacto;
      } else {
        delete datos.activos;
      }
      if (esNuevo) {
        const creado = await api.crear('/api/riesgos', datos);
        nota(`Riesgo ${creado.codigo} registrado. Inherente ${score(creado.score_inherente)} `
           + `(${creado.criticidad_inherente}).`);
        location.hash = `#/riesgos/${creado.id}`;
      } else {
        await api.ajustar(`/api/riesgos/${riesgo.id}`, datos);
        nota('Riesgo actualizado.');
        if (alTerminar) await alTerminar();
      }
    },
  });
}

/* ══════════════════════════════════════════════════════════════════════════
   FICHA DE DETALLE
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaRiesgo(id) {
  const t = await tax();
  const contenedor = n('div');

  async function pintar() {
    const riesgo = await api.obtener(`/api/riesgos/${id}`);
    contenedor.replaceChildren(
      encabezadoRiesgo(riesgo, t, pintar),
      cifrerosRiesgo(riesgo),
      pestanas([
        { clave: 'valoracion', titulo: 'Valoración', dibujar: () => panelValoracion(riesgo) },
        { clave: 'controles', titulo: `Controles (${riesgo.controles.length})`,
          dibujar: () => panelControles(riesgo, pintar) },
        { clave: 'planes', titulo: `Planes (${riesgo.planes.length})`,
          dibujar: () => panelPlanes(riesgo, pintar) },
        { clave: 'eventos', titulo: 'Materialización',
          dibujar: () => panelEventos(riesgo) },
        { clave: 'seguimiento', titulo: 'Seguimiento',
          dibujar: () => panelSeguimiento(riesgo, pintar) },
        { clave: 'evidencia', titulo: 'Evidencia',
          dibujar: () => panelEvidenciaDelRiesgo(riesgo) },
        { clave: 'historia', titulo: 'Historia', dibujar: () => panelHistoria(riesgo) },
      ]),
    );
  }

  await pintar();
  return contenedor;
}

function encabezadoRiesgo(riesgo, t, recargar) {
  const acciones = [n('a', { clase: 'boton', href: '#/riesgos', texto: '← Matriz' })];

  if (puede('riesgo:editar')) {
    acciones.push(n('button', {
      clase: 'boton', texto: 'Reevaluar',
      onClick: () => dialogoReevaluar(riesgo, recargar),
    }));
    acciones.push(n('button', {
      clase: 'boton', texto: 'Modificar',
      onClick: () => dialogoRiesgo(t, riesgo, recargar),
    }));
  }
  if (puede('riesgo:aprobar') && !riesgo.fecha_aprobacion) {
    acciones.push(n('button', {
      clase: 'boton principal', texto: 'Aprobar valoración',
      onClick: () => dialogoAprobar(riesgo, recargar),
    }));
  }
  /* Desestimar y eliminar van al final y con menor peso visual: son las acciones que retiran
     el riesgo de la gestión, y no deben competir con las que se usan todos los días. Si el
     riesgo ya está desestimado, en su lugar aparece «Devolver a la gestión». */
  for (const boton of botonesRetiro('riesgo', riesgo, recargar)) {
    acciones.push(boton);
  }

  return n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: `${riesgo.codigo} · ${riesgo.tipo} · ${riesgo.estado}` }),
      n('h1', {}, [
        document.createTextNode(riesgo.nombre + ' '),
        riesgo.activo === false ? chip('Desestimado', 'neutro') : null,
      ]),
      n('p', { clase: 'apunte', texto: riesgo.causa
        ? `Causa: ${riesgo.causa}` + (riesgo.consecuencia ? ` · Consecuencia: ${riesgo.consecuencia}` : '')
        : 'Sin causa ni consecuencia registradas.' }),
    ]),
    n('div', { clase: 'acciones-vista' }, acciones),
  ]);
}

function cifrerosRiesgo(r) {
  const bloque = (etiqueta, valor, criticidad, nota) => n('div', { clase: 'cifrero' }, [
    n('div', { clase: 'valor', texto: score(valor) }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
    n('div', { estilo: 'margin-top:6px' }, [chip(criticidad || 'Sin evaluar')]),
    nota ? n('div', { clase: 'nota', texto: nota }) : null,
  ]);

  return n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
    bloque('Riesgo inherente', r.score_inherente, r.criticidad_inherente,
      `${r.nivel_probabilidad} × ${r.nivel_impacto} en la escala vigente`),
    n('div', { clase: 'cifrero' }, [
      n('div', { clase: 'valor', texto: r.solidez_controles === null ? '—' : pct(r.solidez_controles) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Solidez de controles' }),
      n('div', { estilo: 'margin-top:6px' }, [chip(r.efectividad || 'Sin evaluar')]),
      n('div', { clase: 'nota', texto: `${r.controles ? r.controles.length : 0} control(es) registrados` }),
    ]),
    bloque('Riesgo residual', r.score_residual, r.criticidad_residual,
      r.score_residual === null ? 'Requiere controles evaluados' : 'Después de controles'),
    perfilDe(r.tipo) === 'informacion'
      ? n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', estilo: 'font-size:17px',
                     texto: r.dimension_si || '—' }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Dimensión comprometida' }),
          n('div', { estilo: 'margin-top:6px' }, [chip(r.valoracion || 'Sin valorar')]),
          n('div', { clase: 'nota',
                     texto: (r.activos || []).length
                       ? `Anclado en ${(r.activos || []).map(a => a.codigo).join(', ')}`
                       : 'Sin activo afectado' }),
        ])
      : n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: r.exposicion_residual !== null
            ? soles(r.exposicion_residual).replace('S/ ', '') : '—' }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Exposición residual S/' }),
          n('div', { estilo: 'margin-top:6px' }, [chip(r.valoracion || 'Sin valorar')]),
          n('div', { clase: 'nota', texto: r.exposicion_inherente !== null
            ? `Inherente ${soles(r.exposicion_inherente)}`
            : 'Sin impacto estimado en soles' }),
        ]),
  ]);
}

function bloqueActivos(r) {
  if (perfilDe(r.tipo) !== 'informacion') return null;
  const sug = r.impacto_por_activo;

  return tarjeta('Impacto anclado en el activo afectado', n('div', {}, [
    n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
             texto: 'Un riesgo de seguridad de la información no se valora en dinero: su '
                  + 'impacto se lee de la valoración que el inventario da al activo '
                  + 'afectado, en la dimensión que el riesgo compromete.' }),
    sug
      ? n('div', { clase: 'aviso-forma ' + (sug.coincide ? 'dato' : 'alerta') }, [
          n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                     texto: sug.coincide
                       ? `Impacto ${sug.nivel_registrado} · coincide con el inventario`
                       : `Impacto ${sug.nivel_registrado} registrado · el inventario `
                       + `sugiere ${sug.nivel_sugerido}` }),
          n('div', { texto: sug.explicacion }),
        ])
      : n('div', { clase: 'aviso-forma alerta',
                   texto: 'Este riesgo no tiene activo afectado, así que su impacto no está '
                        + 'anclado en nada. Modifícalo para indicarlo.' }),
    cuadro([
      { titulo: 'Código', clase: 'codigo', celda: a => a.codigo },
      { titulo: 'Activo', celda: a => a.nombre },
      { titulo: 'C', clase: 'cifra centro', celda: a => a.confidencialidad },
      { titulo: 'I', clase: 'cifra centro', celda: a => a.integridad },
      { titulo: 'D', clase: 'cifra centro', celda: a => a.disponibilidad },
      { titulo: 'Criticidad', clase: 'centro', celda: a => chip(a.criticidad) },
      { titulo: `Valor en ${(r.dimension_si || '').toLowerCase()}`, clase: 'cifra derecha',
        celda: a => {
          const d = (sug && sug.activos || []).find(x => x.codigo === a.codigo);
          return d ? String(d.valoracion) : '—';
        } },
    ], r.activos || [], {
      vacio: 'Sin activos afectados.',
    }),
  ]));
}

function panelValoracion(r) {
  const ficha = (titulo, pares) => tarjeta(titulo, n('dl', { clase: 'fichero' },
    pares.flatMap(([k, v]) => [
      n('dt', { texto: k }),
      n('dd', {}, [typeof v === 'string' || typeof v === 'number'
        ? document.createTextNode(String(v)) : (v || document.createTextNode('—'))]),
    ])));

  return n('div', {}, [
    bloqueActivos(r),
    n('div', { clase: 'rejilla c2' }, [
    ficha('Clasificación', [
      ['Código', n('span', { clase: 'codigo', texto: r.codigo })],
      ['Tipo', r.tipo],
      ['Factor de riesgo', r.factor_ro || '—'],
      ['Categoría de evento', r.tipo_evento || '—'],
      ['Dimensión afectada', r.dimension_si || '—'],
      ['Proceso', r.proceso_nombre || '—'],
      /* El tramo, cuando lo hay. «Todo el proceso» y no «—» porque no es un dato que falte:
         es una decisión que alguien tomó al registrarlo. */
      ['Subproceso', r.subproceso_nombre || 'Todo el proceso'],
      ['Responsable', r.responsable_nombre || r.responsable || '—'],
      ['Correo', r.responsable_correo || r.correo_responsable || '—'],
    ]),
    ficha('Tratamiento y ciclo', [
      ['Estrategia', r.estrategia || 'Sin definir'],
      ['Justificación', r.justificacion_estrategia || '—'],
      ['Estado', r.estado],
      ['Identificado', fecha(r.fecha_identificacion)],
      ['Última evaluación', fecha(r.fecha_ultima_evaluacion)],
      ['Próxima evaluación', n('span', {}, [
        document.createTextNode(fecha(r.fecha_proxima_evaluacion) + ' '),
        r.fecha_proxima_evaluacion && r.fecha_proxima_evaluacion < new Date().toISOString().slice(0, 10)
          ? chip('Atrasada', 'rojo') : null,
      ])],
      ['Aprobado por', r.aprobado_por
        ? `${r.aprobado_por} · ${fecha(r.fecha_aprobacion)}` : 'Pendiente de aprobación'],
    ]),
    ]),
  ]);
}

/* ── Controles del riesgo ───────────────────────────────────────────────── */

function panelControles(riesgo, recargar) {
  const acciones = puede('control:crear')
    ? n('button', {
        clase: 'boton principal menudo', texto: 'Agregar control',
        onClick: () => formaControl(riesgo, null, recargar),
      })
    : null;

  const cuerpo = cuadro([
    { titulo: 'Código', clase: 'codigo', celda: c => c.codigo },
    { titulo: 'Control', celda: c => n('div', {}, [
        n('div', { texto: c.nombre }),
        n('span', { clase: 'sub', texto: `${c.tipo} · ${c.naturaleza} · ${c.frecuencia}` }),
      ]) },
    { titulo: 'Responsable', celda: c => c.responsable_nombre || c.responsable || '—' },
    { titulo: 'Diseño', clase: 'cifra derecha', celda: c => score(c.nivel_diseno) },
    { titulo: 'Ejecución', clase: 'cifra derecha', celda: c => score(c.nivel_ejecucion) },
    { titulo: 'Solidez', clase: 'cifra derecha', celda: c => score(c.solidez) },
    { titulo: 'Efectividad', clase: 'centro', celda: c => chip(c.efectividad || 'Sin evaluar') },
    { titulo: 'Evaluado', clase: 'cifra', celda: c => fecha(c.fecha_ultima_evaluacion) },
    { titulo: '', clase: 'derecha', celda: c => n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
        puede('control:evaluar') ? n('button', {
          clase: 'boton menudo', texto: c.solidez === null ? 'Evaluar' : 'Reevaluar',
          onClick: e => { e.stopPropagation(); dialogoEvaluarControl(c, riesgo, recargar); },
        }) : null,
        n('button', {
          clase: 'boton menudo', texto: 'Evidencia',
          onClick: e => { e.stopPropagation(); dialogoEvidencia('control', c, recargar); },
        }),
        puede('plan:crear') ? n('button', {
          clase: 'boton menudo', texto: 'Plan',
          title: 'Registrar un plan que corrija la debilidad de este control',
          onClick: e => { e.stopPropagation(); dialogoPlanDeControl(c, recargar); },
        }) : null,
        puede('control:desestimar') ? n('button', {
          clase: 'boton menudo peligro', texto: 'Dar de baja',
          onClick: async e => {
            e.stopPropagation();
            if (!await confirmar({
              titulo: `Dar de baja ${c.codigo}`,
              mensaje: 'El control sale del cálculo y el riesgo residual se recalcula. '
                     + 'Su historial se conserva.',
              etiqueta: 'Dar de baja', peligro: true,
            })) return;
            try {
              const r = await api.borrar(`/api/controles/${c.id}`);
              nota(`Residual de ${r.riesgo}: ${score(r.score_residual_antes)} → ${score(r.score_residual_ahora)}.`, 'ojo');
              await recargar();
            } catch (error) { notaError(error); }
          },
        }) : null,
      ]) },
  ], riesgo.controles, {
    vacio: 'Este riesgo no tiene controles registrados.',
    invitacion: 'Sin controles evaluados, el riesgo residual no se puede calcular.',
    accion: acciones,
  });

  return tarjeta('Controles que mitigan el riesgo', cuerpo, acciones, true);
}

/* ── Planes del riesgo ──────────────────────────────────────────────────── */

function panelPlanes(riesgo, recargar) {
  /* Un plan corrige la debilidad de un control concreto. Si el riesgo ya tiene controles,
     el alta se hace sobre uno de ellos; si no tiene ninguno, el plan será justamente
     crear el primero, y en ese caso se cuelga del riesgo. */
  const conControles = (riesgo.controles || []).length > 0;
  const acciones = puede('plan:crear')
    ? n('button', {
        clase: 'boton principal menudo',
        texto: conControles ? 'Agregar plan' : 'Plan para crear un control',
        onClick: () => {
          if (!conControles) return dialogoPlan(riesgo, null, recargar);
          elegirControlParaPlan(riesgo, recargar);
        },
      })
    : null;

  const cuerpo = cuadro([
    { titulo: 'Código', clase: 'codigo', celda: p => p.codigo },
    { titulo: 'Acción', celda: p => p.accion },
    { titulo: 'Corrige', clase: 'codigo',
      celda: p => p.control_id
        ? (riesgo.controles.find(c => c.id === p.control_id) || {}).codigo || '—'
        : n('span', { clase: 'chip neutro', title: 'El plan crea un control nuevo',
                      texto: 'control nuevo' }) },
    { titulo: 'Prioridad', clase: 'centro', celda: p => chip(p.prioridad) },
    { titulo: 'Responsable', celda: p => p.responsable_nombre || p.responsable || '—' },
    { titulo: 'Compromiso', clase: 'cifra', celda: p => fecha(p.fecha_compromiso) },
    { titulo: 'Avance', celda: p => n('div', {}, [
        progreso(p.avance, p.vencido ? 'vencido' : (p.avance >= 100 ? 'listo' : '')),
        n('span', { clase: 'sub cifra', texto: pct(p.avance, 0) }),
      ]) },
    { titulo: 'Estado', clase: 'centro',
      celda: p => chip(p.estado, p.estado === 'Vencido' ? 'rojo'
        : p.estado === 'Cerrado' ? 'verde' : 'neutro') },
    { titulo: '', clase: 'derecha', celda: p => n('div', {
        estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
        puede('plan:editar') && !['Cerrado', 'Cancelado'].includes(p.estado)
          ? n('button', {
              clase: 'boton menudo', texto: 'Avance',
              onClick: e => { e.stopPropagation(); dialogoAvance(p, recargar); },
            })
          : null,
        n('button', {
          clase: 'boton menudo', texto: 'Evidencia',
          onClick: e => { e.stopPropagation(); dialogoEvidencia('plan_accion', p, recargar); },
        }),
      ]) },
  ], riesgo.planes, {
    vacio: 'Este riesgo no tiene planes de acción.',
    invitacion: riesgo.valoracion === 'Inaceptable'
      ? 'Su valoración es Inaceptable: corresponde formular un plan de tratamiento.'
      : 'Registra un plan si decides reducir el riesgo.',
    accion: acciones,
  });

  return tarjeta('Planes de acción', cuerpo, acciones, true);
}

/* Pregunta sobre qué control se registra el plan, cuando el riesgo tiene más de uno */
function elegirControlParaPlan(riesgo, recargar) {
  const controles = riesgo.controles || [];
  if (controles.length === 1) return dialogoPlanDeControl(controles[0], recargar);

  const selector = lista('control_id',
    controles.map(c => ({
      valor: c.id,
      texto: `${c.codigo} — ${c.nombre} · ${c.efectividad || 'sin evaluar'}`,
    })), '', { vacio: false, requerido: true });

  dialogoForma({
    titulo: `Plan de acción en ${riesgo.codigo}`,
    campos: [
      n('p', { clase: 'aviso-forma dato',
               texto: 'Un plan corrige la debilidad de un control concreto. Elige cuál de los '
                    + 'controles de este riesgo vas a reforzar.' }),
      campo('Control que se refuerza', selector),
      n('p', { clase: 'ayuda',
               texto: 'Si la acción consiste en crear un control nuevo, usa el botón «Agregar '
                    + 'control» de la pestaña de controles y luego registra el plan sobre él.' }),
    ],
    etiquetaGuardar: 'Continuar',
    alGuardar: async datos => {
      const control = controles.find(c => String(c.id) === String(datos.control_id));
      /* Se fuerza: la elección ya se recogió y el paso siguiente abre otro diálogo, así que
         preguntar «¿descartar los cambios?» aquí no tendría sentido. */
      cerrarDialogo({ forzar: true });
      dialogoPlanDeControl(control, recargar);
    },
  });
}

/* ── Materialización ────────────────────────────────────────────────────── */

async function panelEventos(riesgo) {
  if (!puede('evento:ver')) {
    return tarjeta(null, n('p', { clase: 'ayuda', texto: 'Tu perfil no incluye acceso a los eventos de pérdida.' }));
  }
  const historial = await api.obtener(`/api/eventos/riesgo/${riesgo.id}/historial`);
  const a = historial.acumulado;

  const alertas = historial.alertas.length
    ? n('div', { clase: 'aviso-forma alerta' }, [
        n('div', { texto: 'La evidencia empírica no coincide con la valoración vigente:' }),
        n('ul', {}, historial.alertas.map(x => n('li', { texto: x }))),
      ])
    : null;

  return n('div', {}, [
    alertas,
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(a.eventos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Veces que se materializó' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: soles(a.perdida_neta).replace('S/ ', '') }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Pérdida neta acumulada S/' }),
        n('div', { clase: 'nota', texto: `Bruta ${soles(a.perdida_bruta)}, recuperado ${soles(a.recuperacion)}` }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: riesgo.impacto_soles ? soles(riesgo.impacto_soles).replace('S/ ', '') : '—' }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Impacto estimado S/' }),
        /* La memoria de cálculo, junto a la cifra que explica. Ponerla en otra pestaña
           equivaldría a no tenerla: nadie la buscaría al mirar el importe. */
        riesgo.sustento_impacto
          ? n('div', { clase: 'nota', estilo: 'white-space:pre-wrap',
                       texto: riesgo.sustento_impacto })
          : null,
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', estilo: 'font-size:19px', texto: fecha(a.ultima_ocurrencia) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Última ocurrencia' }),
      ]),
    ]),
    tarjeta('Eventos registrados', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: e => e.codigo },
      { titulo: 'Evento', celda: e => e.titulo },
      { titulo: 'Ocurrencia', clase: 'cifra', celda: e => fecha(e.fecha_ocurrencia) },
      { titulo: 'Pérdida neta', clase: 'cifra derecha', celda: e => soles(e.perdida_neta) },
      { titulo: 'Severidad', clase: 'centro', celda: e => chip(e.severidad) },
      { titulo: 'Estado', celda: e => e.estado },
    ], historial.eventos, {
      vacio: 'Este riesgo no se ha materializado.',
      invitacion: 'Cuando ocurra un evento, regístralo en Eventos de pérdida.',
    }), null, true),
  ]);
}

/* ── Seguimiento ────────────────────────────────────────────────────────── */

async function panelSeguimiento(riesgo, recargar) {
  if (!puede('seguimiento:ver')) {
    return tarjeta(null, n('p', { clase: 'ayuda', texto: 'Tu perfil no incluye acceso al seguimiento.' }));
  }
  const evolucion = await api.obtener(`/api/seguimiento/riesgo/${riesgo.id}/evolucion`);

  const acciones = puede('seguimiento:registrar')
    ? n('button', {
        clase: 'boton principal menudo', texto: 'Registrar revisión',
        onClick: () => dialogoRevision(riesgo, recargar),
      })
    : null;

  return n('div', {}, [
    n('div', { clase: 'rejilla c3', estilo: 'margin-bottom:18px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(evolucion.revisiones) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Revisiones registradas' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: evolucion.variacion_total === null
          ? '—' : (evolucion.variacion_total > 0 ? '+' : '') + score(evolucion.variacion_total) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Variación del score' }),
        n('div', { estilo: 'margin-top:6px' }, [
          chip(evolucion.tendencia, evolucion.tendencia === 'Mejora' ? 'verde'
            : evolucion.tendencia === 'Deteriora' ? 'rojo' : 'neutro'),
        ]),
      ]),
      n('div', { clase: 'cifrero' + (evolucion.revision_atrasada ? ' alerta' : '') }, [
        n('div', { clase: 'valor', estilo: 'font-size:19px', texto: fecha(evolucion.proxima_revision) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Próxima revisión' }),
        evolucion.revision_atrasada
          ? n('div', { clase: 'nota', texto: 'La revisión está atrasada.' }) : null,
      ]),
    ]),
    tarjeta('Revisiones', cuadro([
      { titulo: 'Fecha', clase: 'cifra', celda: s => fecha(s.fecha) },
      { titulo: 'Tipo', celda: s => s.tipo },
      { titulo: 'Score', clase: 'cifra derecha', celda: s => score(s.score) },
      { titulo: 'Variación', clase: 'cifra derecha',
        celda: s => s.variacion === null ? '—' : (s.variacion > 0 ? '+' : '') + score(s.variacion) },
      { titulo: 'Acción', clase: 'centro',
        celda: s => s.requiere_accion ? chip('Requiere acción', 'ambar') : '—' },
    ], evolucion.serie, {
      vacio: 'Todavía no hay revisiones de este riesgo.',
      invitacion: 'Registrar la revisión periódica es lo que demuestra el monitoreo ante una auditoría.',
      accion: acciones,
    }), acciones, true),
  ]);
}

function dialogoRevision(riesgo, recargar) {
  dialogoForma({
    titulo: `Registrar revisión de ${riesgo.codigo}`,
    campos: [
      campo('Tipo de revisión', lista('tipo', [
        'Revisión periódica', 'Revisión por cambio', 'Revisión por evento',
        'Revisión de auditoría', 'Revisión por indicador',
      ], 'Revisión periódica', { vacio: false })),
      campo('Hallazgo', area('hallazgo', { requerido: true }),
        'Qué se observó al revisar el riesgo y sus controles.'),
      campo('Conclusión', area('conclusion')),
      campo('¿Requiere acción?', lista('requiere_accion',
        [{ valor: 'false', texto: 'No' }, { valor: 'true', texto: 'Sí, avisar al responsable' }],
        'false', { vacio: false })),
      campo('Próxima revisión', entrada('proxima_revision', { tipo: 'date' }),
        'Si se omite, se calcula según la frecuencia de evaluación del riesgo.'),
    ],
    etiquetaGuardar: 'Registrar revisión',
    alGuardar: async datos => {
      datos.riesgo_id = riesgo.id;
      datos.requiere_accion = datos.requiere_accion === 'true';
      await api.crear('/api/seguimiento', datos);
      nota('Revisión registrada.');
      await recargar();
    },
  });
}

/* ── Evidencia del riesgo ───────────────────────────────────────────────── */

function panelEvidenciaDelRiesgo(riesgo) {
  return n('div', {}, [
    n('p', {
      clase: 'ayuda',
      estilo: 'margin:0 0 14px',
      texto: 'Documentos que respaldan la valoración del riesgo: el acta del taller de '
           + 'identificación, el informe que sustenta el impacto estimado, la aprobación del '
           + 'Comité. La evidencia de cada control y de cada plan se adjunta en su propia '
           + 'pestaña.',
    }),
    tarjetaEvidencias('riesgo', riesgo.id, { titulo: `Evidencia de ${riesgo.codigo}` }),
  ]);
}

/* ── Historia ───────────────────────────────────────────────────────────── */

async function panelHistoria(riesgo) {
  if (!puede('auditoria:ver')) {
    return tarjeta(null, n('p', {
      clase: 'ayuda',
      texto: 'La pista de auditoría solo es visible para los perfiles con ese permiso.',
    }));
  }
  let asientos = [];
  try {
    asientos = await api.obtener(`/api/auditoria/riesgo/${riesgo.id}`);
  } catch { asientos = []; }

  return tarjeta('Todo lo que se hizo con este riesgo', cuadro([
    { titulo: 'Cuándo', clase: 'cifra', celda: a => fecha(a.creado_en) },
    { titulo: 'Quién', celda: a => a.usuario_texto || '—' },
    { titulo: 'Acción', clase: 'centro', celda: a => chip(a.accion, 'marca') },
    { titulo: 'Detalle', celda: a => a.descripcion || '—' },
  ], asientos, { vacio: 'Sin asientos registrados.' }), null, true);
}

/* ── Reevaluación y aprobación ──────────────────────────────────────────── */

async function dialogoReevaluar(riesgo, recargar) {
  const t = await tax();
  dialogoForma({
    titulo: `Reevaluar ${riesgo.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'La reevaluación deja constancia del sustento en la pista de auditoría, que es lo '
             + 'que una auditoría pedirá para explicar por qué cambió la valoración.',
      }),
      campo('Probabilidad', lista('nivel_probabilidad',
        t.escala_probabilidad.map(e => ({
          valor: e.nivel, texto: `${e.etiqueta} — ${e.criterio} (factor ${e.factor})`,
        })), riesgo.nivel_probabilidad, { vacio: false, requerido: true })),
      campo('Impacto', lista('nivel_impacto',
        t.escala_impacto.map(e => ({
          valor: e.nivel, texto: `${e.etiqueta} — ${e.criterio} (factor ${e.factor})`,
        })), riesgo.nivel_impacto, { vacio: false, requerido: true })),
      campo('Impacto estimado en soles',
        entrada('impacto_soles', { tipo: 'number', paso: '0.01', min: 0, valor: riesgo.impacto_soles })),
      campo('¿Cómo se llegó a ese monto?',
        area('sustento_impacto', { filas: 3, valor: riesgo.sustento_impacto }),
        'Opcional. Si cambias el monto, actualiza también su cálculo: el anterior explicaría '
      + 'una cifra que ya no está.'),
      campo('Sustento del cambio', area('justificacion', { requerido: true }),
        'Mínimo diez caracteres. Queda registrado de forma permanente.'),
    ],
    etiquetaGuardar: 'Reevaluar',
    alGuardar: async datos => {
      aNumeros(datos, ['nivel_probabilidad', 'nivel_impacto', 'impacto_soles']);
      const r = await api.crear(`/api/riesgos/${riesgo.id}/reevaluar`, datos);
      nota(`Inherente ${score(riesgo.score_inherente)} → ${score(r.score_inherente)} `
         + `(${r.criticidad_inherente}). Valoración: ${r.valoracion}.`);
      await recargar();
    },
  });
}

function dialogoAprobar(riesgo, recargar) {
  dialogoForma({
    titulo: `Aprobar la valoración de ${riesgo.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: `Criticidad residual ${riesgo.criticidad_residual}, valoración ${riesgo.valoracion}. `
             + 'La aprobación queda con fecha y nombre en la pista de auditoría.',
      }),
      campo('Aprobado por', entrada('aprobado_por', { requerido: true }),
        'Órgano o cargo que aprueba, por ejemplo «Comité de Riesgos».'),
      campo('Observaciones', area('observaciones')),
    ],
    etiquetaGuardar: 'Aprobar',
    alGuardar: async datos => {
      await api.crear(`/api/riesgos/${riesgo.id}/aprobar`, datos);
      nota('Valoración aprobada.');
      await recargar();
    },
  });
}
