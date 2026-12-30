/* Tratamiento: controles y planes de acción.

   La evaluación de un control es la pantalla más delicada del sistema, porque de
   sus nueve calificaciones sale el riesgo residual de toda la matriz. Por eso el
   formulario muestra el peso y el aporte de cada variable mientras se califica,
   y calcula el resultado en vivo: quien evalúa ve de inmediato qué está moviendo
   y cuánto, en lugar de descubrirlo después de guardar. */

import { api, puede } from '../api.js';
import { botonesRetiro } from './retiro.js';
import { dialogoDetalleControl, dialogoDetallePlan } from './detalles.js';
import {
  buscador, avisoFiltrado,
  aNumeros, area, campo, cargando, cerrarDialogo, chip, confirmar, cuadro, dialogo, dialogoForma,
  entrada, entero, enDias, fecha, hoy, lista, n, nota, notaError, pct, progreso, score,
  soles, tarjeta,
  camposResponsable,
} from '../ui.js';
import { panelEvidencias } from './evidencias.js';
import { leyendaCriticidad, mapaDeCalor, pieDeMapa, tarjetaMapa } from './mapas.js';

/* Diálogo de adjuntos. Vive acá y no en riesgos.js para que las pantallas de
   Controles y Planes no dependan de la ficha del riesgo. */
export function dialogoEvidencia(entidad, registro, alTerminar) {
  dialogo({
    titulo: `Evidencia de ${registro.codigo || '#' + registro.id}`,
    ancho: true,
    contenido: panelEvidencias(entidad, registro.id, {
      esperada: registro.evidencia_esperada,
      alCambiar: alTerminar,
    }),
    acciones: [n('button', { clase: 'boton', onClick: cerrarDialogo, texto: 'Cerrar' })],
  });
}

let variables = null;
async function pesos() {
  if (!variables) variables = await api.obtener('/api/controles/variables');
  return variables;
}

/* ══════════════════════════════════════════════════════════════════════════
   CONTROLES
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaControles() {
  const filtros = { efectividad: '', tipo: '', naturaleza: '', solo_sin_evaluar: '', solo_vencidos: '' };
  const contenedor = n('div');
  const zona = n('div');
  const v = await pesos();

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Matriz de riesgos' }),
      n('h1', { texto: 'Controles' }),
      n('p', {
        clase: 'apunte',
        texto: 'Todo control mitiga un riesgo concreto, así que al registrarlo hay que decir '
             + 'cuál. Un control cuenta para el riesgo residual solo cuando sus nueve '
             + 'variables están calificadas.',
      }),
    ]),
    puede('control:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Registrar un control',
            onClick: () => dialogoControlSuelto(cargar),
          }),
        ])
      : null,
  ]));

  const barra = n('div', { clase: 'filtros' }, [
    campo('Efectividad', lista('efectividad',
      ['Fuerte', 'Moderado', 'Débil', 'Sin evaluar'], '', { vacio: 'Todas' })),
    campo('Tipo', lista('tipo', ['Preventivo', 'Detectivo', 'Correctivo'], '', { vacio: 'Todos' })),
    campo('Naturaleza', lista('naturaleza',
      ['Manual', 'Semiautomático', 'Automático'], '', { vacio: 'Todas' })),
    campo('Pendientes', lista('pendiente', [
      { valor: 'solo_sin_evaluar', texto: 'Sin evaluar' },
      { valor: 'solo_vencidos', texto: 'Con evaluación atrasada' },
    ], '', { vacio: 'Todos' })),
  ]);

  barra.querySelectorAll('select').forEach(s => s.addEventListener('change', () => {
    if (s.name === 'pendiente') {
      filtros.solo_sin_evaluar = s.value === 'solo_sin_evaluar';
      filtros.solo_vencidos = s.value === 'solo_vencidos';
    } else filtros[s.name] = s.value;
    cargar();
  }));

  contenedor.appendChild(await mapaDeControles());
  contenedor.appendChild(tarjeta(null, barra));
  contenedor.appendChild(tarjeta('Cómo se califica un control', tablaPesos(v)));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    const controles = await api.obtener('/api/controles', filtros);
    zona.replaceChildren(tarjeta(
      `${entero(controles.length)} control${controles.length === 1 ? '' : 'es'}`,
      buscador({
        filas: controles,
        pista: 'Buscar por código, control, riesgo o responsable…',
        texto: c => [c.codigo, c.nombre, c.descripcion, c.naturaleza, c.tipo, c.frecuencia,
                     c.responsable, c.correo_responsable, c.efectividad, c.estado,
                     c.evaluado_por, c.evidencia_esperada].join(' '),
        filtros: [
          { etiqueta: 'Efectividad', valor: c => c.efectividad || 'Sin evaluar',
            orden: ['Fuerte', 'Moderada', 'Débil', 'Sin evaluar'] },
          { etiqueta: 'Tipo', valor: c => c.tipo,
            orden: ['Preventivo', 'Detectivo', 'Correctivo'] },
          { etiqueta: 'Naturaleza', valor: c => c.naturaleza },
          { etiqueta: 'Frecuencia', valor: c => c.frecuencia },
          { etiqueta: 'Responsable', valor: c => c.responsable },
        ],
        pintar: visibles => cuadro([
        { titulo: 'Código', clase: 'codigo', celda: c => c.codigo },
        { titulo: 'Control', celda: c => n('div', {}, [
            n('div', { texto: c.nombre }),
            n('span', { clase: 'sub', texto: `${c.tipo} · ${c.naturaleza} · ${c.frecuencia}` }),
          ]) },
        { titulo: 'Responsable', celda: c => c.responsable || '—' },
        { titulo: 'Diseño', clase: 'cifra derecha', celda: c => score(c.nivel_diseno) },
        { titulo: 'Ejecución', clase: 'cifra derecha', celda: c => score(c.nivel_ejecucion) },
        { titulo: 'Solidez', clase: 'cifra derecha', celda: c => score(c.solidez) },
        { titulo: 'Efectividad', clase: 'centro', celda: c => chip(c.efectividad || 'Sin evaluar') },
        { titulo: 'Próxima evaluación', clase: 'cifra', celda: c => n('span', {}, [
            document.createTextNode(fecha(c.fecha_proxima_evaluacion) + ' '),
            c.fecha_proxima_evaluacion && c.fecha_proxima_evaluacion < hoy()
              ? chip('Atrasada', 'rojo') : null,
          ]) },
        { titulo: '', clase: 'derecha', celda: c => n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
            n('a', { clase: 'boton menudo', href: `#/riesgos/${c.riesgo_id}`, texto: 'Ver riesgo' }),
            puede('control:evaluar') ? n('button', {
              clase: 'boton menudo', texto: c.solidez === null ? 'Evaluar' : 'Reevaluar',
              onClick: () => dialogoEvaluarControl(c, null, cargar),
            }) : null,
            n('button', {
              clase: 'boton menudo',
              texto: c.evidencias ? `Evidencia (${c.evidencias})` : 'Evidencia',
              onClick: () => dialogoEvidencia('control', c, cargar),
            }),
            puede('plan:crear') ? n('button', {
              clase: 'boton menudo', texto: 'Plan',
              title: 'Registrar un plan que corrija la debilidad de este control',
              onClick: () => dialogoPlanDeControl(c, cargar),
            }) : null,
            /* Modificar corrige los datos. Es distinto de desestimar, que sigue estando: un
               dedazo en el nombre no debería obligar a retirar el control y crear otro, porque
               se perdería su historial de evaluaciones. */
            puede('control:editar') ? n('button', {
              clase: 'boton menudo', texto: 'Modificar',
              onClick: () => dialogoModificarControl(c, cargar),
            }) : null,
            ...botonesRetiro('control', c, cargar),
          ]) },
      ], visibles, {
        /* La fila abre el detalle. Los botones de la última columna detienen la propagación por
           su cuenta, así que pulsarlos no abre además el detalle. */
        alPulsar: c => dialogoDetalleControl(c, {
          evaluar: () => dialogoEvaluarControl(c, null, cargar),
          evidencia: () => dialogoEvidencia('control', c, cargar),
          modificar: () => dialogoModificarControl(c, cargar),
        }),
        vacio: 'Ningún control coincide con los filtros.',
        invitacion: 'Los controles se registran desde la ficha del riesgo que mitigan.',
      }),
      }), null, true));
  }

  await cargar();
  return contenedor;
}

/* ── Mapa de calor de controles ─────────────────────────────────────────── */

async function mapaDeControles() {
  const datos = await api.obtener('/api/controles/mapa-calor');
  const bandas = datos.bandas;

  const rejilla = mapaDeCalor({
    // El eje vertical se dibuja de mayor a menor, para que lo sólido quede arriba
    filas: [...bandas].reverse().map(b => ({ nivel: b.nivel, etiqueta: b.etiqueta })),
    columnas: bandas.map(b => ({ nivel: b.nivel, etiqueta: b.etiqueta })),
    esquina: { vertical: 'Ejecución', horizontal: '↓  Diseño →' },
    celdas: datos.celdas.map(c => ({
      fila: c.ejecucion,
      columna: c.diseno,
      fichas: c.controles.map(x => ({
        codigo: x.codigo.replace(/^C-/, ''),
        titulo: `${x.codigo} — ${x.nombre} · solidez ${score(x.solidez)} (${x.efectividad})`,
        id: x.riesgo_id,
      })),
    })),
    /* La tinta va al revés que en el mapa de riesgos: acá un valor alto es bueno,
       así que el verde queda arriba a la derecha. */
    tono: (ejecucion, diseno) => {
      const promedio = (ejecucion + diseno) / 2;
      if (promedio >= 4.5) return 'Bajo';
      if (promedio >= 3.5) return 'Moderado';
      if (promedio >= 2.5) return 'Alto';
      return 'Muy alto';
    },
    alPulsarFicha: ficha => { if (ficha.id) location.hash = `#/riesgos/${ficha.id}`; },
  });

  return tarjetaMapa(
    'Mapa de calor · diseño frente a ejecución',
    rejilla,
    datos.lectura,
    pieDeMapa(datos.total_ubicados, datos.sin_evaluar, 'sin evaluar'),
    n('div', {
      estilo: 'display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:14px',
    }, [
      n('span', { clase: 'rotulo', texto: 'Solidez del control' }),
      n('span', { clase: 'chip bajo', texto: 'Sólido' }),
      n('span', { clase: 'chip moderado', texto: 'Aceptable' }),
      n('span', { clase: 'chip alto', texto: 'Débil' }),
      n('span', { clase: 'chip muyalto', texto: 'Muy débil' }),
    ]),
  );
}

function tablaPesos(v) {
  const filas = [
    ...v.diseno.map(x => ({ ...x, bloque: 'Diseño' })),
    ...v.ejecucion.map(x => ({ ...x, bloque: 'Ejecución' })),
  ];
  return n('div', {}, [
    cuadro([
      { titulo: 'Bloque', celda: f => f.bloque },
      { titulo: 'Variable', celda: f => f.variable },
      { titulo: 'Peso', clase: 'cifra derecha', celda: f => pct(f.peso * 100, 0) },
    ], filas),
    n('p', {
      clase: 'ayuda',
      estilo: 'margin-top:12px',
      texto: `Cada variable se califica de 0 a 100. Solidez = ${v.formulas.solidez}. `
           + `Fuerte por encima de 95 %, Moderado por encima de 50 %, Débil hasta 50 %.`,
    }),
  ]);
}

/* ── Alta de control ────────────────────────────────────────────────────── */

export function formaControl(riesgo, control, alTerminar) {
  const esNuevo = !control;
  dialogoForma({
    titulo: esNuevo ? `Agregar control a ${riesgo.codigo}` : `Modificar ${control.codigo}`,
    ancho: true,
    etiquetaGuardar: esNuevo ? 'Agregar control' : 'Guardar cambios',
    campos: [
      esNuevo ? n('p', {
        clase: 'aviso-forma dato',
        texto: `El código se genera solo, derivado del riesgo: C-${riesgo.codigo.replace(/^R-/, '')}.N`,
      }) : null,
      campo('Nombre del control', entrada('nombre', {
        valor: control && control.nombre, requerido: true,
      }), 'Descríbelo como una actividad concreta y verificable.'),
      campo('Descripción', area('descripcion', { valor: control && control.descripcion })),
      n('div', { clase: 'fila c3' }, [
        campo('Tipo', lista('tipo', ['Preventivo', 'Detectivo', 'Correctivo'],
          control ? control.tipo : 'Preventivo', { vacio: false })),
        campo('Naturaleza', lista('naturaleza', ['Manual', 'Semiautomático', 'Automático'],
          control ? control.naturaleza : 'Manual', { vacio: false })),
        campo('Frecuencia', lista('frecuencia',
          ['Permanente', 'Diaria', 'Semanal', 'Mensual', 'Trimestral', 'Semestral', 'Anual', 'Por evento'],
          control ? control.frecuencia : 'Mensual', { vacio: false })),
      ]),
      n('div', { clase: 'fila c2' }, [
        camposResponsable(control || {}),
      ]),
      campo('Evidencia esperada', area('evidencia_esperada', {
        valor: control && control.evidencia_esperada,
      }), 'Qué documento demuestra que el control se ejecutó.'),
    ],
    alGuardar: async datos => {
      if (esNuevo) {
        const creado = await api.crear(`/api/riesgos/${riesgo.id}/controles`, datos);
        nota(`Control ${creado.codigo} agregado. Evalúalo para que reduzca el riesgo residual.`, 'ojo');
      } else {
        await api.ajustar(`/api/controles/${control.id}`, datos);
        nota('Control actualizado.');
      }
      if (alTerminar) await alTerminar();
    },
  });
}

/* ── Evaluación de un control ───────────────────────────────────────────── */

export async function dialogoEvaluarControl(control, riesgo, alTerminar) {
  const v = await pesos();
  const escala = v.escala_sugerida;

  const estado = {};
  const filas = [];
  const resumen = {
    diseno: n('div', { clase: 'valor', texto: '—' }),
    ejecucion: n('div', { clase: 'valor', texto: '—' }),
    solidez: n('div', { clase: 'valor', texto: '—' }),
    efectividad: n('div', {}, [chip('Sin evaluar', 'neutro')]),
  };

  function recalcular() {
    const suma = grupo => {
      let total = 0;
      for (const item of grupo) {
        const valor = estado[item.campo];
        if (valor === undefined || valor === null || valor === '') return null;
        total += Number(valor) * item.peso;
      }
      return Math.round(total * 100) / 100;
    };
    const d = suma(v.diseno);
    const e = suma(v.ejecucion);
    const s = (d === null || e === null) ? null : Math.round(((d + e) / 2) * 100) / 100;

    resumen.diseno.textContent = d === null ? '—' : score(d);
    resumen.ejecucion.textContent = e === null ? '—' : score(e);
    resumen.solidez.textContent = s === null ? '—' : score(s);
    const nivel = s === null ? 'Sin evaluar' : s > 95 ? 'Fuerte' : s > 50 ? 'Moderado' : 'Débil';
    resumen.efectividad.replaceChildren(chip(nivel, s === null ? 'neutro' : undefined));

    for (const fila of filas) {
      const valor = estado[fila.campo];
      fila.aporte.textContent = (valor === undefined || valor === '')
        ? '—' : score(Number(valor) * fila.peso);
    }
  }

  function bloque(titulo, grupo) {
    const cuerpo = n('div', { clase: 'variables' }, grupo.map(item => {
      const inicial = control[item.campo];
      estado[item.campo] = inicial === null || inicial === undefined ? '' : inicial;
      const aporte = n('div', { clase: 'aporte', texto: '—' });
      filas.push({ campo: item.campo, peso: item.peso, aporte });

      const selector = lista(item.campo,
        escala.map(x => ({ valor: x.valor, texto: `${x.valor} · ${x.etiqueta}` })),
        estado[item.campo], { vacio: 'Sin calificar', requerido: true });
      selector.addEventListener('change', () => {
        estado[item.campo] = selector.value;
        recalcular();
      });

      return n('div', { clase: 'variable' }, [
        n('div', { clase: 'nombre', texto: item.variable }),
        n('div', { clase: 'peso', texto: pct(item.peso * 100, 0) }),
        selector,
        aporte,
      ]);
    }));
    return n('div', {}, [
      n('div', { clase: 'rotulo', estilo: 'margin:14px 0 8px', texto: titulo }),
      cuerpo,
    ]);
  }

  const forma = dialogoForma({
    titulo: `Evaluar ${control.codigo}`,
    ancho: true,
    etiquetaGuardar: 'Guardar evaluación',
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: `${control.nombre}. Las nueve variables deben quedar calificadas: con una sola `
             + 'sin calificar no hay solidez, y el riesgo residual no se puede calcular.',
      }),
      bloque('Evaluación de diseño', v.diseno),
      bloque('Evaluación de ejecución', v.ejecucion),
      n('div', { clase: 'totalizador' }, [
        n('div', {}, [resumen.diseno, n('div', { clase: 'rotulo', texto: 'Diseño' })]),
        n('div', {}, [resumen.ejecucion, n('div', { clase: 'rotulo', texto: 'Ejecución' })]),
        n('div', {}, [resumen.solidez, n('div', { clase: 'rotulo', texto: 'Solidez' })]),
        n('div', {}, [resumen.efectividad, n('div', { clase: 'rotulo', texto: 'Efectividad' })]),
      ]),
      campo('Evaluado por', entrada('evaluado_por', { valor: control.evaluado_por || '' }),
        'Si se omite, se registra tu nombre.'),
      n('div', { clase: 'aviso-forma alerta' }, [
        n('div', { texto: control.evidencia_esperada
          ? `Evidencia esperada de este control: ${control.evidencia_esperada}`
          : 'Este control no declara qué evidencia respalda su ejecución.' }),
        n('div', { estilo: 'margin-top:6px' }, [
          n('button', {
            clase: 'boton menudo', type: 'button', texto: 'Adjuntar la evidencia',
            onClick: () => dialogoEvidencia('control', control, alTerminar),
          }),
        ]),
      ]),
    ],
    alGuardar: async datos => {
      aNumeros(datos, [...v.diseno, ...v.ejecucion].map(x => x.campo));
      const r = await api.crear(`/api/controles/${control.id}/evaluar`, datos);
      const efecto = r.efecto_en_el_riesgo;
      nota(`${control.codigo}: solidez ${score(r.control.solidez)} (${r.control.efectividad}). `
         + `Residual de ${efecto.codigo}: ${score(efecto.score_residual_antes)} → `
         + `${score(efecto.score_residual_ahora)} (${efecto.criticidad_ahora}).`, 'hecho', 9);
      if (alTerminar) await alTerminar();
    },
  });

  recalcular();
  return forma;
}

/* ══════════════════════════════════════════════════════════════════════════
   PLANES DE ACCIÓN
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaPlanes(inicial = {}) {
  const filtros = { estado: '', prioridad: '', solo_abiertos: '', solo_vencidos: '' };
  /* Los filtros que traiga la dirección se aplican encima: es lo que permite que una cifra
     del tablero lleve al listado ya acotado a lo que esa cifra cuenta. */
  for (const [clave, valor] of Object.entries(inicial)) {
    if (clave in filtros) filtros[clave] = valor;
  }
  const contenedor = n('div');
  const zona = n('div');
  const resumen = await api.obtener('/api/planes/resumen');

  contenedor.appendChild(n('div', { clase: 'encabezado-vista' }, [
    n('div', {}, [
      n('div', { clase: 'rotulo', texto: 'Tratamiento del riesgo' }),
      n('h1', { texto: 'Planes de acción' }),
      n('p', {
        clase: 'apunte',
        texto: 'Un plan corrige la debilidad de un control concreto, así que se registra '
             + 'sobre él y el riesgo se deriva solo. Las reprogramaciones están limitadas: '
             + 'un plan no puede postergarse sin dejar rastro.',
      }),
    ]),
    puede('plan:crear')
      ? n('div', { clase: 'acciones-vista' }, [
          n('button', {
            clase: 'boton principal', texto: 'Registrar un plan',
            onClick: () => dialogoPlanSuelto(cargar),
          }),
        ])
      : null,
  ]));
  /* Si llegó acotado desde el tablero, se dice con qué criterio y se ofrece quitarlo. */
  const acotado = Object.keys(inicial).filter(k => k in filtros && inicial[k]);
  if (acotado.length) {
    const nombres = {
      solo_vencidos: 'planes vencidos', solo_abiertos: 'planes abiertos',
      estado: `estado «${filtros.estado}»`, prioridad: `prioridad «${filtros.prioridad}»`,
    };
    contenedor.appendChild(avisoFiltrado(
      acotado.map(k => nombres[k] || k).join(' y '),
      () => { location.hash = '#/planes'; },
    ));
  }


  contenedor.appendChild(n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
    n('div', { clase: 'cifrero' }, [
      n('div', { clase: 'valor', texto: entero(resumen.abiertos) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Planes abiertos' }),
    ]),
    n('div', { clase: 'cifrero' + (resumen.vencidos ? ' alerta' : '') }, [
      n('div', { clase: 'valor', texto: entero(resumen.vencidos) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Vencidos' }),
    ]),
    n('div', { clase: 'cifrero' }, [
      n('div', { clase: 'valor', texto: pct(resumen.avance_medio_abiertos, 0) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Avance medio' }),
    ]),
    n('div', { clase: 'cifrero' + (resumen.reprogramados ? ' aviso' : '') }, [
      n('div', { clase: 'valor', texto: entero(resumen.reprogramados) }),
      n('div', { clase: 'etiqueta rotulo', texto: 'Reprogramados' }),
    ]),
  ]));

  const barra = n('div', { clase: 'filtros' }, [
    campo('Estado', lista('estado',
      ['Pendiente', 'En curso', 'Ejecutado', 'Vencido', 'Cerrado', 'Cancelado'], '', { vacio: 'Todos' })),
    campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'], '', { vacio: 'Todas' })),
    campo('Ver', lista('vista', [
      { valor: 'solo_abiertos', texto: 'Solo abiertos' },
      { valor: 'solo_vencidos', texto: 'Solo vencidos' },
    ], '', { vacio: 'Todos' })),
  ]);
  barra.querySelectorAll('select').forEach(s => s.addEventListener('change', () => {
    if (s.name === 'vista') {
      filtros.solo_abiertos = s.value === 'solo_abiertos';
      filtros.solo_vencidos = s.value === 'solo_vencidos';
    } else filtros[s.name] = s.value;
    cargar();
  }));

  contenedor.appendChild(await mapaDePlanes());
  contenedor.appendChild(tarjeta(null, barra));
  contenedor.appendChild(zona);

  async function cargar() {
    zona.replaceChildren(cargando());
    const planes = await api.obtener('/api/planes', filtros);
    zona.replaceChildren(tarjeta(
      `${entero(planes.length)} plan${planes.length === 1 ? '' : 'es'}`,
      buscador({
        filas: planes,
        pista: 'Buscar por código, acción, responsable o lo que corrige…',
        filtros: [
          { etiqueta: 'Estado', valor: p => p.estado,
            orden: ['Vencido', 'En curso', 'Por vencer', 'Cerrado'] },
          { etiqueta: 'Prioridad', valor: p => p.prioridad,
            orden: ['Crítica', 'Alta', 'Media', 'Baja'] },
          { etiqueta: 'Origen', valor: p => p.origen },
          { etiqueta: 'Responsable', valor: p => p.responsable },
        ],
        texto: p => [p.codigo, p.accion, p.responsable, p.estado, p.prioridad,
                     p.origen, p.riesgo_codigo, p.control_codigo].join(' '),
        pintar: visibles => cuadro([
        { titulo: 'Código', clase: 'codigo', celda: p => p.codigo },
        { titulo: 'Acción', celda: p => n('div', {}, [
            n('div', { texto: p.accion }),
            n('span', { clase: 'sub', texto: p.origen }),
          ]) },
        { titulo: 'Corrige', celda: p => p.control_codigo
            ? n('div', {}, [
                n('div', { clase: 'codigo', texto: p.control_codigo }),
                n('span', { clase: 'sub', texto: p.control_nombre || '' }),
              ])
            : n('span', { clase: 'chip neutro', title: 'El plan crea un control nuevo',
                          texto: 'control nuevo' }) },
        { titulo: 'Riesgo', clase: 'codigo', celda: p => p.riesgo_codigo || '—' },
        { titulo: 'Prioridad', clase: 'centro', celda: p => chip(p.prioridad) },
        { titulo: 'Responsable', celda: p => p.responsable || '—' },
        { titulo: 'Compromiso', clase: 'cifra', celda: p => fecha(p.fecha_compromiso) },
        { titulo: 'Faltan', clase: 'cifra derecha',
          celda: p => p.dias_restantes === null ? '—'
            : n('span', { clase: p.dias_restantes < 0 ? '' : '',
                          texto: `${entero(p.dias_restantes)} d` }) },
        { titulo: 'Avance', celda: p => n('div', {}, [
            progreso(p.avance, p.vencido ? 'vencido' : (p.avance >= 100 ? 'listo' : '')),
            n('span', { clase: 'sub cifra', texto: pct(p.avance, 0) }),
          ]) },
        { titulo: 'Replanteos', clase: 'cifra centro', celda: p => entero(p.replanteos) },
        { titulo: 'Estado', clase: 'centro', celda: p => chip(p.estado,
            p.estado === 'Vencido' ? 'rojo' : p.estado === 'Cerrado' ? 'verde' : 'neutro') },
        { titulo: '', clase: 'derecha', celda: p => n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
            p.riesgo_id ? n('a', {
              clase: 'boton menudo', href: `#/riesgos/${p.riesgo_id}`, texto: 'Riesgo',
            }) : null,
            puede('plan:editar') && !['Cerrado', 'Cancelado'].includes(p.estado)
              ? n('button', { clase: 'boton menudo', texto: 'Avance',
                              onClick: () => dialogoAvance(p, cargar) }) : null,
            puede('plan:validar') && p.avance >= 100 && p.estado !== 'Cerrado'
              ? n('button', { clase: 'boton menudo principal', texto: 'Cerrar',
                              onClick: () => dialogoCerrarPlan(p, cargar) }) : null,
            /* Modificar existe porque un dedazo en el título o en el responsable no debería
               obligar a desestimar el plan y crear otro: se perdería su historial de avances. */
            puede('plan:editar')
              ? n('button', { clase: 'boton menudo', texto: 'Modificar',
                              onClick: () => dialogoModificarPlan(p, cargar) }) : null,
            n('button', { clase: 'boton menudo', texto: 'Evidencia',
                          onClick: () => dialogoEvidencia('plan_accion', p, cargar) }),
            ...botonesRetiro('plan', p, cargar),
          ]) },
      ], visibles, {
        alPulsar: p => dialogoDetallePlan(p, {
          avance: () => dialogoAvance(p, cargar),
          evidencia: () => dialogoEvidencia('plan_accion', p, cargar),
          cerrar: () => dialogoCerrarPlan(p, cargar),
          modificar: () => dialogoModificarPlan(p, cargar),
        }),
        vacio: 'Ningún plan coincide con los filtros.',
        invitacion: 'Los planes se registran desde la ficha del riesgo que tratan.',
      }),
      }), null, true));
  }

  await cargar();
  return contenedor;
}

/* ── Mapa de calor de planes ─────────────────────────────────────────────── */

async function mapaDePlanes() {
  const datos = await api.obtener('/api/planes/mapa-calor');

  const rejilla = mapaDeCalor({
    filas: datos.franjas.map(f => ({ nivel: f.nivel, etiqueta: f.etiqueta })),
    columnas: datos.criticidades.map(c => ({ nivel: c.nivel, etiqueta: c.etiqueta })),
    esquina: { vertical: 'Holgura', horizontal: '↓  Criticidad →' },
    celdas: datos.celdas.map(c => ({
      fila: c.plazo,
      columna: c.criticidad,
      fichas: c.planes.map(p => ({
        codigo: p.codigo.replace(/^PA-/, ''),
        titulo: `${p.codigo} — ${p.accion} · ${p.responsable || 'sin responsable'} · `
              + `avance ${pct(p.avance, 0)}`
              + (p.dias_restantes !== null
                  ? ` · ${p.dias_restantes < 0 ? Math.abs(p.dias_restantes) + ' d de atraso'
                                               : p.dias_restantes + ' d de holgura'}`
                  : ''),
        id: p.riesgo_id,
      })),
    })),
    /* Apremio = criticidad del riesgo combinada con lo vencido que esté el plan.
       La franja 1 es «vencido hace más de 30 días»; la 5, «más de 60 días de holgura». */
    tono: (plazo, criticidad) => {
      const apremio = (6 - plazo) + criticidad;   // de 2 a 10
      if (apremio >= 9) return 'Muy alto';
      if (apremio >= 7) return 'Alto';
      if (apremio >= 5) return 'Moderado';
      return 'Bajo';
    },
    alPulsarFicha: ficha => { if (ficha.id) location.hash = `#/riesgos/${ficha.id}`; },
  });

  return tarjetaMapa(
    'Mapa de calor · apremio de los compromisos',
    rejilla,
    datos.lectura,
    pieDeMapa(datos.total_ubicados, 0, ''),
    leyendaCriticidad(['Bajo', 'Moderado', 'Alto', 'Muy alto'], 'Apremio'),
  );
}

/* ══════════════════════════════════════════════════════════════════════════
   ALTA DESDE LAS PANTALLAS DE MÓDULO

   Un control pertenece a un riesgo y un plan corrige un control, así que estos
   diálogos empiezan por pedir ese vínculo. Antes solo se podía dar de alta desde
   la ficha del riesgo, lo que obligaba a saber que había que ir hasta allá.
   ══════════════════════════════════════════════════════════════════════════ */

/* Registrar un control eligiendo a qué riesgo pertenece */
export async function dialogoControlSuelto(alTerminar) {
  const riesgos = await api.obtener('/api/riesgos', { limite: 500 });

  if (!riesgos.length) {
    dialogo({
      titulo: 'Registrar un control',
      contenido: n('div', {}, [
        n('p', { clase: 'aviso-forma alerta',
                 texto: 'Todavía no hay riesgos en la matriz, y todo control mitiga un riesgo '
                      + 'concreto. Registra primero el riesgo.' }),
      ]),
      acciones: [
        n('button', { clase: 'boton', onClick: cerrarDialogo, texto: 'Cerrar' }),
        n('a', { clase: 'boton principal', href: '#/riesgos', texto: 'Ir a Riesgos',
                 onClick: cerrarDialogo }),
      ],
    });
    return;
  }

  const selector = lista('riesgo_id',
    riesgos.map(r => ({
      valor: r.id,
      texto: `${r.codigo} — ${r.nombre}`
           + ` · ${r.criticidad_residual || r.criticidad_inherente || 'sin evaluar'}`,
    })), '', { vacio: false, requerido: true });

  dialogoForma({
    titulo: 'Registrar un control',
    ancho: true,
    etiquetaGuardar: 'Registrar control',
    campos: [
      n('p', { clase: 'aviso-forma dato',
               texto: 'El código se deriva del riesgo que mitiga: un control de R-OPE-001 será '
                    + 'C-OPE-001.1, el siguiente C-OPE-001.2, y así.' }),
      campo('Riesgo que mitiga', selector,
        'El control se codifica y se contabiliza dentro de este riesgo.'),
      campo('Nombre del control', entrada('nombre', { requerido: true }),
        'Descríbelo como una actividad concreta y verificable.'),
      campo('Descripción', area('descripcion')),
      n('div', { clase: 'fila c3' }, [
        campo('Tipo', lista('tipo', ['Preventivo', 'Detectivo', 'Correctivo'],
          'Preventivo', { vacio: false })),
        campo('Naturaleza', lista('naturaleza', ['Manual', 'Semiautomático', 'Automático'],
          'Manual', { vacio: false })),
        campo('Frecuencia', lista('frecuencia',
          ['Permanente', 'Diaria', 'Semanal', 'Mensual', 'Trimestral', 'Semestral', 'Anual',
           'Por evento'], 'Mensual', { vacio: false })),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Responsable', entrada('responsable')),
        campo('Correo del responsable', entrada('correo_responsable', { tipo: 'email' })),
      ]),
      campo('Evidencia esperada', area('evidencia_esperada'),
        'Qué documento demuestra que el control se ejecutó. Podrás adjuntarlo después.'),
    ],
    alGuardar: async datos => {
      const riesgoId = Number(datos.riesgo_id);
      delete datos.riesgo_id;
      const creado = await api.crear(`/api/riesgos/${riesgoId}/controles`, datos);
      nota(`Control ${creado.codigo} registrado. Evalúalo para que reduzca el riesgo residual.`,
           'ojo', 9);
      if (alTerminar) await alTerminar();
    },
  });
}

/* Registrar un plan eligiendo el control cuya debilidad corrige */
export async function dialogoPlanSuelto(alTerminar) {
  const [controles, riesgos, eventos, kris, proyectos] = await Promise.all([
    api.obtener('/api/controles', { limite: 500 }),
    api.obtener('/api/riesgos', { limite: 500 }),
    api.obtener('/api/eventos', { limite: 500 }).catch(() => []),
    api.obtener('/api/kris', { limite: 500 }).catch(() => []),
    api.obtener('/api/proyectos', { limite: 200 }).catch(() => []),
  ]);
  const porRiesgo = new Map(riesgos.map(r => [r.id, r]));

  /* ── De dónde nace el plan ─────────────────────────────────────────────────

     Dos pasos en vez de una lista larga: primero el TIPO de origen, después el registro
     concreto de ese tipo. Con todo junto en un desplegable, elegir entre cuarenta controles,
     treinta riesgos, veinte eventos y quince indicadores obliga a leer la lista entera para
     encontrar lo que uno ya sabe que busca.

     Y se admite «Otro»: hay planes que no cuelgan de nada de la matriz —un hallazgo de
     auditoría, una observación de la SBS, un compromiso del Comité— y forzarlos a colgar de un
     control cualquiera produce trazabilidad falsa, que es peor que no tenerla. */
  const CATALOGO = {
    control: {
      etiqueta: 'Un control cuya debilidad corrige',
      registros: controles,
      texto: c => `${c.codigo} — ${c.nombre}`
                + (porRiesgo.get(c.riesgo_id) ? ` · ${porRiesgo.get(c.riesgo_id).codigo}` : '')
                + ` · ${c.efectividad || 'sin evaluar'}`,
      campo: 'control_id',
      ayuda: 'Es el vínculo habitual. El riesgo se deriva del control.',
    },
    riesgo: {
      etiqueta: 'Un riesgo, para crear un control que no existe',
      registros: riesgos,
      texto: r => `${r.codigo} — ${r.nombre}`,
      campo: 'riesgo_id',
      ayuda: 'Para cuando la acción consiste en implantar un control nuevo.',
    },
    evento: {
      etiqueta: 'Un evento de pérdida',
      registros: eventos,
      texto: e => `${e.codigo} — ${e.titulo}`,
      campo: 'evento_id',
      ayuda: 'La acción correctiva que nace del análisis de causa raíz.',
    },
    kri: {
      etiqueta: 'Un indicador en alerta',
      registros: kris,
      texto: k => `${k.codigo} — ${k.nombre} · ${k.estado_actual || 'sin medición'}`,
      campo: 'kri_id',
      ayuda: 'Cuando un KRI se pone en ámbar o rojo y hay que actuar.',
    },
    otro: {
      etiqueta: 'Otro · no cuelga de la matriz',
      registros: null,
      ayuda: 'Un hallazgo de auditoría, una observación de la SBS, un compromiso del Comité.',
    },
  };

  const lTipo = lista('tipo_origen',
    Object.entries(CATALOGO).map(([clave, x]) => ({ valor: clave, texto: x.etiqueta })),
    'control', { vacio: false, requerido: true });

  const lRegistro = lista('registro', [], '', { vacio: false });

  /* El proyecto va en un campo APARTE y no dentro del desplegable de origen, porque no es un
     quinto tipo de origen: los cuatro de arriba dicen QUÉ TRATA el plan, y el proyecto dice
     BAJO QUÉ INICIATIVA se ejecuta. Un plan puede —y suele— tener los dos. Ponerlo en la
     misma lista obligaría a elegir, y elegir el proyecto dejaría al plan sin decir qué trata. */
  const lProyecto = lista('proyecto_id',
    proyectos.filter(p => p.estado !== 'Cerrado' && p.estado !== 'Cancelado')
             .map(p => ({ valor: String(p.id), texto: `${p.codigo} — ${p.nombre}` })),
    '', { vacio: 'No pertenece a ningún proyecto' });
  const eOrigenLibre = entrada('origen', { maximo: 200,
    pista: 'Ej.: Hallazgo de Auditoría Interna, informe AI-2026-014' });

  const campoRegistro = campo('Cuál', lRegistro);
  const campoLibre = campo('¿De dónde salió este plan?', eOrigenLibre,
    'Obligatorio cuando no cuelga de la matriz. Es lo que responde la pregunta de una '
  + 'revisión: ¿por qué existe este plan?');
  const pista = n('p', { clase: 'ayuda', estilo: 'margin:-6px 0 12px' });

  function refrescar() {
    const tipo = CATALOGO[lTipo.value];
    pista.textContent = tipo.ayuda;

    if (!tipo.registros) {
      campoRegistro.hidden = true;
      campoLibre.hidden = false;
      return;
    }
    campoLibre.hidden = true;
    campoRegistro.hidden = false;

    lRegistro.replaceChildren();
    if (!tipo.registros.length) {
      lRegistro.appendChild(n('option', { value: '',
        texto: `No hay ${tipo.etiqueta.toLowerCase()} registrado todavía` }));
      lRegistro.value = '';
      return;
    }
    for (const r of tipo.registros) {
      lRegistro.appendChild(n('option', { value: String(r.id), texto: tipo.texto(r) }));
    }
  }
  lTipo.addEventListener('change', refrescar);
  refrescar();

  dialogoForma({
    titulo: 'Registrar un plan de acción',
    ancho: true,
    etiquetaGuardar: 'Registrar plan',
    campos: [
      campo('De dónde nace el plan', lTipo),
      pista,
      campoRegistro,
      campoLibre,
      proyectos.length
        ? campo('Proyecto', lProyecto,
            'Opcional y aparte del vínculo de arriba: éste dice bajo qué iniciativa se '
          + 'ejecuta el plan, no qué debilidad trata. Si el plan no cuelga de la matriz, '
          + 'basta con señalar el proyecto y el origen se completa solo.')
        : null,
      campo('Acción', area('accion', { requerido: true }),
        'Qué se va a hacer, en términos verificables.'),
      n('div', { clase: 'fila c2' }, [
        campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'], '',
          { vacio: 'Según la criticidad del riesgo' })),
      ]),
      n('div', { clase: 'fila c2' }, [
        camposResponsable({}),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Inicio', entrada('fecha_inicio', { tipo: 'date', valor: hoy() })),
        campo('Compromiso', entrada('fecha_compromiso', {
          tipo: 'date', valor: enDias(60), requerido: true })),
      ]),
    ],
    alGuardar: async datos => {
      const tipo = CATALOGO[datos.tipo_origen];
      delete datos.tipo_origen;
      const registro = datos.registro;
      delete datos.registro;
      aNumeros(datos, ['responsable_id', 'proyecto_id']);
      if (!datos.proyecto_id) delete datos.proyecto_id;

      if (tipo.registros) {
        if (!registro) {
          throw new Error(`Elige el ${tipo.etiqueta.toLowerCase()} del que nace el plan.`);
        }
        // El origen lo deriva el servidor del vínculo: mandarlo además invitaría a que
        // quedaran contradiciéndose.
        delete datos.origen;
        datos[tipo.campo] = Number(registro);
      } else if (!(datos.origen || '').trim() && !datos.proyecto_id) {
        // Con proyecto señalado el servidor completa el origen con su código y nombre, así
        // que exigirlo acá sería pedir dos veces el mismo dato.
        throw new Error('Escribe de dónde salió este plan, o señala el proyecto del que nace.');
      }

      const respuesta = await api.crear('/api/planes', datos);
      nota(`Plan ${respuesta.plan.codigo} registrado.`);
      if (respuesta.advertencia) nota(respuesta.advertencia, 'ojo', 11);
      if (alTerminar) await alTerminar();
    },
  });
}

export function dialogoPlanDeControl(control, alTerminar) {
  dialogoForma({
    titulo: `Plan de acción para ${control.codigo}`,
    ancho: true,
    etiquetaGuardar: 'Registrar plan',
    campos: [
      n('p', { clase: 'aviso-forma dato',
               texto: `Corrige: ${control.nombre}. Solidez actual `
                    + `${control.solidez === null ? 'sin evaluar' : score(control.solidez)}`
                    + `${control.efectividad ? ` (${control.efectividad})` : ''}. `
                    + 'El riesgo se deriva del control.' }),
      campo('Acción', area('accion', { requerido: true }),
        'Qué se va a hacer para reforzar este control.'),
      n('div', { clase: 'fila c2' }, [
        campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'], '',
          { vacio: 'Según la criticidad del riesgo' })),
        camposResponsable(control),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Inicio', entrada('fecha_inicio', { tipo: 'date', valor: hoy() })),
        campo('Compromiso', entrada('fecha_compromiso', {
          tipo: 'date', valor: enDias(60), requerido: true })),
      ]),
    ],
    alGuardar: async datos => {
      const r = await api.crear(`/api/controles/${control.id}/planes`, datos);
      nota(`Plan ${r.plan.codigo} registrado sobre ${control.codigo}.`);
      if (r.advertencia) nota(r.advertencia, 'ojo', 11);
      if (alTerminar) await alTerminar();
    },
  });
}

/* El plan que nace de una pérdida.

   Es un diálogo propio y no una variante del de control porque la conversación es distinta:
   acá no se refuerza un control débil, se corrige lo que causó una pérdida concreta, y el
   texto tiene que recordar cuál fue esa pérdida mientras se redacta la acción.

   El riesgo se deriva del evento, igual que en el de control se deriva del control: pedir las
   dos cosas invita a que queden contradiciéndose. */
export function dialogoPlanDeEvento(evento, alTerminar) {
  const sinCausa = !evento.causa_raiz;

  dialogoForma({
    titulo: `Plan de acción por ${evento.codigo}`,
    ancho: true,
    etiquetaGuardar: 'Registrar plan',
    campos: [
      n('p', { clase: 'aviso-forma dato',
               texto: `Corrige lo que causó: ${evento.titulo}. `
                    + `Pérdida neta ${soles(evento.perdida_neta)}. `
                    + 'El riesgo se deriva del evento.' }),

      /* Un plan sobre un evento sin causa raíz corrige un síntoma. No se bloquea —a veces la
         acción urgente va antes que el análisis— pero se dice, porque es la diferencia entre
         tratar el problema y tratar lo que se vio. */
      sinCausa
        ? n('p', { clase: 'aviso-forma alerta',
                   texto: 'Este evento todavía no tiene causa raíz registrada. Un plan sin '
                        + 'ella corrige el síntoma, no la causa. Puedes continuar, pero '
                        + 'conviene analizarlo primero.' })
        : null,

      campo('Acción', area('accion', { requerido: true }),
        'Qué se va a hacer para que no vuelva a ocurrir.'),
      n('div', { clase: 'fila c2' }, [
        campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'], '',
          { vacio: 'Según la criticidad del riesgo' })),
      ]),
      n('div', { clase: 'fila c2' }, [
        camposResponsable({}),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Inicio', entrada('fecha_inicio', { tipo: 'date', valor: hoy() })),
        campo('Compromiso', entrada('fecha_compromiso', {
          tipo: 'date', valor: enDias(60), requerido: true })),
      ]),
    ],
    alGuardar: async datos => {
      aNumeros(datos, ['responsable_id']);
      datos.evento_id = evento.id;
      datos.origen = 'Evento de pérdida';
      const r = await api.crear('/api/planes', datos);
      nota(`Plan ${r.plan.codigo} registrado a partir de ${evento.codigo}.`);
      if (r.advertencia) nota(r.advertencia, 'ojo', 11);
      if (alTerminar) await alTerminar();
    },
  });
}


export function dialogoPlan(riesgo, plan, alTerminar) {
  const esNuevo = !plan;
  dialogoForma({
    titulo: esNuevo ? `Agregar plan a ${riesgo.codigo}` : `Modificar ${plan.codigo}`,
    campos: [
      esNuevo ? n('p', {
        clase: 'aviso-forma dato',
        texto: `Criticidad ${riesgo.criticidad_residual || riesgo.criticidad_inherente}: el plazo `
             + 'máximo sugerido es de 3 meses para riesgo alto y muy alto, y 6 para moderado. '
             + 'Si lo excedes, el sistema lo acepta pero lo advierte.',
      }) : null,
      campo('Acción', area('accion', { valor: plan && plan.accion, requerido: true }),
        'Qué se va a hacer, en términos verificables.'),
      n('div', { clase: 'fila c2' }, [
        campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'],
          plan && plan.prioridad, { vacio: 'Según la criticidad del riesgo' })),
        campo('Origen', lista('origen', [
          'Evaluación de riesgos', 'Evento de pérdida', 'Indicador en alerta',
          'Auditoría interna', 'Requerimiento regulatorio', 'Revisión de seguimiento',
        ], plan ? plan.origen : 'Evaluación de riesgos', { vacio: false })),
      ]),
      n('div', { clase: 'fila c2' }, [
        camposResponsable(plan || {}),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Inicio', entrada('fecha_inicio', {
          tipo: 'date', valor: (plan && plan.fecha_inicio) || hoy() })),
        campo('Compromiso', entrada('fecha_compromiso', {
          tipo: 'date', valor: (plan && plan.fecha_compromiso) || enDias(60), requerido: true })),
      ]),
    ],
    etiquetaGuardar: esNuevo ? 'Registrar plan' : 'Guardar cambios',
    alGuardar: async datos => {
      let r;
      if (esNuevo) {
        datos.riesgo_id = riesgo.id;
        r = await api.crear('/api/planes', datos);
        nota(`Plan ${r.plan.codigo} registrado, prioridad ${r.plan.prioridad}.`);
      } else {
        r = await api.ajustar(`/api/planes/${plan.id}`, datos);
        nota('Plan actualizado.');
      }
      if (r.advertencia) nota(r.advertencia, 'ojo', 11);
      if (alTerminar) await alTerminar();
    },
  });
}

export function dialogoAvance(plan, alTerminar) {
  const reprogramar = n('div', { estilo: 'display:none' }, [
    campo('Nueva fecha de compromiso', entrada('nueva_fecha_compromiso', { tipo: 'date' }),
      `Reprogramar consume uno de los replanteos admitidos. Este plan ya usó ${plan.replanteos}.`),
  ]);
  const interruptor = lista('quiere_reprogramar',
    [{ valor: 'si', texto: 'Sí, necesito mover la fecha' }], 'no',
    { vacio: 'No, la fecha se mantiene' });
  interruptor.addEventListener('change', () => {
    reprogramar.style.display = interruptor.value === 'si' ? '' : 'none';
  });

  dialogoForma({
    titulo: `Reportar avance de ${plan.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: `${plan.accion}. Avance actual ${pct(plan.avance, 0)}, compromiso `
             + `${fecha(plan.fecha_compromiso)}.`,
      }),
      campo('Avance acumulado', entrada('avance', {
        tipo: 'number', min: plan.avance, max: 100, paso: '1', valor: plan.avance, requerido: true,
      }), 'Porcentaje total alcanzado, no lo avanzado en este periodo. No puede retroceder.'),
      campo('Qué se hizo', area('comentario'),
        'Queda en la bitácora del plan, disponible para auditoría.'),
      campo('¿Reprogramar?', interruptor),
      reprogramar,
    ],
    etiquetaGuardar: 'Registrar avance',
    alGuardar: async datos => {
      delete datos.quiere_reprogramar;
      aNumeros(datos, ['avance']);
      const r = await api.crear(`/api/planes/${plan.id}/avance`, datos);
      nota(`${plan.codigo}: ${pct(r.avance_registrado.avance_anterior, 0)} → `
         + `${pct(r.avance_registrado.avance_nuevo, 0)}. Estado: ${r.plan.estado}.`);
      if (r.advertencia) nota(r.advertencia, 'ojo', 11);
      if (r.plan.avance >= 100 && puede('plan:validar')) {
        nota('El plan llegó al 100 %. Ciérralo con la conclusión verificada.', 'ojo', 9);
      }
      if (alTerminar) await alTerminar();
    },
  });
}

export function dialogoCerrarPlan(plan, alTerminar) {
  dialogoForma({
    titulo: `Cerrar ${plan.codigo}`,
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'El cierre exige verificar el resultado, no solo declarar el avance.',
      }),
      campo('Validado por', entrada('validado_por', { requerido: true }),
        'Quién verificó que la acción se ejecutó.'),
      campo('Conclusión', area('conclusion', { requerido: true }),
        'Resultado comprobado de la acción. Mínimo diez caracteres.'),
    ],
    etiquetaGuardar: 'Cerrar plan',
    alGuardar: async datos => {
      await api.crear(`/api/planes/${plan.id}/cerrar`, datos);
      nota(`Plan ${plan.codigo} cerrado.`);
      if (alTerminar) await alTerminar();
    },
  });
}


/* Modificar un plan ya registrado.

   Existe porque un dedazo en el título, en la fecha o en el responsable no debería obligar a
   desestimar el plan y crear otro: se perdería su historial de avances, que es justamente lo que
   una revisión mira. Solo cambia los datos descriptivos; el avance y el cierre siguen su propio
   camino, con sus propias validaciones. */
export function dialogoModificarPlan(plan, alTerminar) {
  dialogoForma({
    titulo: `Modificar ${plan.codigo}`,
    etiquetaGuardar: 'Guardar',
    ancho: true,
    campos: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: 'Se corrigen los datos descriptivos. El avance y el cierre no se tocan '
                    + 'acá: tienen sus propias validaciones y su propio registro.' }),
      campo('Acción', area('accion', {
        requerido: true, valor: plan.accion || '' }),
        'Qué se va a hacer. Al menos diez caracteres.'),
      n('div', { clase: 'fila c2' }, [
        campo('Origen', entrada('origen', { valor: plan.origen || '', maximo: 200 }),
              'De dónde nace el plan: una evaluación, un evento, una observación.'),
        campo('Prioridad', lista('prioridad', ['Baja', 'Media', 'Alta', 'Crítica'],
                                 plan.prioridad || '', { vacio: 'Sin prioridad' })),
      ]),
      camposResponsable(plan),
      n('div', { clase: 'fila c2' }, [
        campo('Fecha de inicio', entrada('fecha_inicio', {
          tipo: 'date', valor: plan.fecha_inicio || '' })),
        campo('Fecha de compromiso', entrada('fecha_compromiso', {
          tipo: 'date', requerido: true, valor: plan.fecha_compromiso || '' }),
          'Cambiarla mueve el plazo: el sistema avisará según la fecha nueva.'),
      ]),
    ]),
    alGuardar: async datos => {
      await api.ajustar(`/api/planes/${plan.id}`, datos);
      nota(`${plan.codigo} actualizado.`, 'hecho');
      await alTerminar();
    },
  });
}


/* Modificar un control ya registrado.

   Corrige los datos descriptivos. Es distinto de desestimarlo —que sigue disponible— porque un
   dedazo en el nombre o un responsable equivocado no debería obligar a retirar el control y crear
   otro: se perdería su historial de evaluaciones, que es lo que sostiene la valoración residual
   del riesgo.

   Deliberadamente NO cambia las calificaciones de diseño y efectividad: esas se registran
   evaluando el control, con su fecha y su evaluador, y permitir corregirlas desde acá convertiría
   una evaluación fechada en un campo editable. */
export function dialogoModificarControl(control, alTerminar) {
  dialogoForma({
    titulo: `Modificar ${control.codigo}`,
    etiquetaGuardar: 'Guardar',
    ancho: true,
    campos: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: 'Se corrigen los datos descriptivos. Las calificaciones de diseño y '
                    + 'efectividad no se tocan acá: se registran evaluando el control, con su '
                    + 'fecha y su evaluador.' }),
      campo('Nombre', entrada('nombre', {
        requerido: true, maximo: 200, valor: control.nombre })),
      campo('Descripción', area('descripcion', { valor: control.descripcion || '' })),
      n('div', { clase: 'fila c3' }, [
        campo('Tipo', lista('tipo', ['Preventivo', 'Detectivo', 'Correctivo'], control.tipo)),
        campo('Naturaleza', lista('naturaleza', ['Manual', 'Semiautomático', 'Automático'],
                                  control.naturaleza)),
        campo('Frecuencia', lista('frecuencia',
          ['Permanente', 'Diaria', 'Semanal', 'Mensual', 'Trimestral', 'Semestral', 'Anual'],
          control.frecuencia)),
      ]),
      camposResponsable(control),
      campo('Evidencia esperada', area('evidencia_esperada', {
        valor: control.evidencia_esperada || '' }),
        'Qué documento demuestra que el control se ejecutó.'),
    ]),
    alGuardar: async datos => {
      await api.ajustar(`/api/controles/${control.id}`, datos);
      nota(`${control.codigo} actualizado.`, 'hecho');
      await alTerminar();
    },
  });
}
