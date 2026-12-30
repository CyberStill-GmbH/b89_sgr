/* Apetito de pérdida.

   El Comité aprueba cada año cuánta pérdida operacional está dispuesta a asumir la entidad,
   como un porcentaje del patrimonio efectivo al cierre del ejercicio. La pantalla se
   organiza alrededor de una pregunta —cuánto del límite aprobado ya está consumido— porque
   es lo que se decide en la sesión; la declaración y la historia vienen después.

   Los montos en soles nunca se piden: se derivan de la base y el porcentaje, y se muestran
   mientras se escribe para que quien declara vea de inmediato la cifra que está aprobando. */

import { api, puede } from '../api.js';
import {
  area, campo, cargando, chip, cifrero, cuadro, dialogoForma, entrada, entero, fecha, lista,
  n, nota, notaError, pct, score, soles, tarjeta,
} from '../ui.js';

const TONO_ESTADO = {
  'Dentro del apetito': 'calma',
  'Sobre el apetito': 'aviso',
  'Sobre la tolerancia': 'alerta',
  'Sin declarar': 'aviso',
};

const CHIP_ESTADO = {
  'Dentro del apetito': 'bajo',
  'Sobre el apetito': 'moderado',
  'Sobre la tolerancia': 'muyalto',
  'Sin declarar': 'neutro',
};

/* ══════════════════════════════════════════════════════════════════════════
   PANEL COMPLETO
   ══════════════════════════════════════════════════════════════════════════ */

export function panelApetito() {
  const zona = n('div');
  const puedeDeclarar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const [vigente, consumo, serie] = await Promise.all([
      api.obtener('/api/apetito/vigente'),
      api.obtener('/api/apetito/consumo'),
      api.obtener('/api/apetito/serie'),
    ]);

    const partes = [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Dos límites distintos, que conviene no confundir' }),
        n('div', { texto: 'El apetito por score clasifica cada riesgo de la matriz y se ajusta '
                        + 'en la pestaña de Calibración. El apetito de pérdida, que es este, es '
                        + 'el límite del conjunto: cuánta pérdida operacional acumulada asume la '
                        + 'entidad en el ejercicio. Se aprueba por año sobre el patrimonio '
                        + 'efectivo al cierre, porque esa base cambia cada ejercicio.' }),
      ]),
    ];

    if (!vigente.declarado) {
      partes.push(tarjeta(null, n('div', { clase: 'vacio' }, [
        n('div', { clase: 'titular', texto: 'Todavía no hay apetito de pérdida aprobado.' }),
        n('div', { texto: 'Sin él, la pérdida acumulada del ejercicio no se puede contrastar '
                        + 'contra ningún límite.' }),
        puedeDeclarar
          ? n('div', { clase: 'cta' }, [
              n('button', {
                clase: 'boton principal', texto: 'Declarar el apetito del ejercicio',
                onClick: () => formaDeclaracion(null, vigente.sugerencia, cargar),
              }),
            ])
          : null,
      ])));
      zona.replaceChildren(n('div', {}, partes));
      return;
    }

    if (vigente.advertencia) {
      partes.push(n('div', { clase: 'aviso-forma alerta', texto: vigente.advertencia }));
    }

    partes.push(tarjetaConsumo(consumo, vigente.declaracion, puedeDeclarar, cargar));
    partes.push(tarjetaHistoria(serie, puedeDeclarar, cargar));

    zona.replaceChildren(n('div', {}, partes));
  }

  cargar();
  return zona;
}

/* ── Consumo del ejercicio ──────────────────────────────────────────────── */

function tarjetaConsumo(consumo, declaracion, puedeDeclarar, recargar) {
  if (!consumo.declarado) {
    return tarjeta('Consumo del ejercicio', n('div', { clase: 'aviso-forma alerta',
                                                       texto: consumo.advertencia }));
  }

  const acciones = [];
  if (puedeDeclarar) {
    acciones.push(n('button', {
      clase: 'boton menudo', texto: `Corregir ${declaracion.anio}`,
      onClick: () => formaDeclaracion(declaracion, null, recargar),
    }));
    acciones.push(n('button', {
      clase: 'boton menudo principal', texto: 'Declarar otro ejercicio',
      onClick: async () => {
        const sugerencia = await api.obtener('/api/apetito/sugerencia');
        formaDeclaracion(null, sugerencia, recargar);
      },
    }));
  }

  /* Barra de consumo con las dos marcas del límite. El ancho se acota a 100 % para que
     un exceso no desborde la barra, y en ese caso la marca de tolerancia lo evidencia. */
  const proporcion = Math.min(
    100, (consumo.perdida_acumulada / consumo.tolerancia_soles) * 100);
  const marcaApetito = (consumo.apetito_soles / consumo.tolerancia_soles) * 100;
  const tonoBarra = consumo.estado === 'Sobre la tolerancia' ? 'muyalto'
    : consumo.estado === 'Sobre el apetito' ? 'moderado' : 'bajo';

  const barra = n('div', { clase: 'medidor' }, [
    n('span', { clase: `relleno ${tonoBarra}`, estilo: `width:${proporcion}%` }),
    n('i', { clase: 'marca', estilo: `left:${marcaApetito}%`,
             title: `Apetito: ${soles(consumo.apetito_soles)}` }),
  ]);

  return tarjeta(`Consumo del apetito · ejercicio ${consumo.anio}`, n('div', {}, [
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      n('div', { clase: 'cifrero ' + (TONO_ESTADO[consumo.estado] || '') }, [
        n('div', { clase: 'valor', texto: consumo.consumo_del_apetito_pct === null
          ? '—' : `${consumo.consumo_del_apetito_pct} %` }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Del apetito consumido' }),
        n('div', { estilo: 'margin-top:6px' }, [
          chip(consumo.estado, CHIP_ESTADO[consumo.estado]),
        ]),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: soles(consumo.perdida_acumulada).replace('S/ ', '') }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Pérdida acumulada S/' }),
        n('div', { clase: 'nota', texto: `${entero(consumo.eventos)} evento(s) en el ejercicio` }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: soles(consumo.apetito_soles).replace('S/ ', '') }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Apetito S/' }),
        n('div', { clase: 'nota', texto: `${consumo.apetito_pct} % del monto base` }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: soles(consumo.tolerancia_soles).replace('S/ ', '') }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Tolerancia S/' }),
        n('div', { clase: 'nota', texto: `${consumo.tolerancia_pct} % del monto base` }),
      ]),
    ]),

    barra,
    n('div', { clase: 'medidor-pie' }, [
      n('span', { texto: 'S/ 0' }),
      n('span', { texto: `apetito ${soles(consumo.apetito_soles)}` }),
      n('span', { texto: `tolerancia ${soles(consumo.tolerancia_soles)}` }),
    ]),

    n('p', { clase: 'aviso-forma ' + (consumo.estado === 'Dentro del apetito' ? 'dato' : 'alerta'),
             estilo: 'margin-top:16px', texto: consumo.lectura }),

    n('dl', { clase: 'fichero', estilo: 'margin-top:16px' }, [
      n('dt', { texto: 'Base de cálculo' }),
      n('dd', { texto: consumo.base_calculo }),
      n('dt', { texto: 'Monto base' }),
      n('dd', { clase: 'cifra', texto: soles(consumo.monto_base) }),
      n('dt', { texto: 'Margen hasta el apetito' }),
      n('dd', { clase: 'cifra',
                texto: consumo.margen_hasta_el_apetito >= 0
                  ? soles(consumo.margen_hasta_el_apetito)
                  : `excedido en ${soles(Math.abs(consumo.margen_hasta_el_apetito))}` }),
      n('dt', { texto: 'Margen hasta la tolerancia' }),
      n('dd', { clase: 'cifra',
                texto: consumo.margen_hasta_la_tolerancia >= 0
                  ? soles(consumo.margen_hasta_la_tolerancia)
                  : `excedido en ${soles(Math.abs(consumo.margen_hasta_la_tolerancia))}` }),
      n('dt', { texto: 'Aprobado por' }),
      n('dd', { texto: consumo.aprobado_por
        ? `${consumo.aprobado_por}${consumo.fecha_aprobacion ? ' · ' + fecha(consumo.fecha_aprobacion) : ''}`
        : 'Sin registrar' }),
      n('dt', { texto: 'Acta' }),
      n('dd', { texto: consumo.acta || '—' }),
    ]),
  ]), acciones.length ? acciones : null);
}

/* ── Historia por ejercicio ─────────────────────────────────────────────── */

function tarjetaHistoria(serie, puedeDeclarar, recargar) {
  return tarjeta('Lo aprobado frente a lo perdido, por ejercicio', n('div', {}, [
    n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
             texto: 'Se guarda una declaración por año y no un valor que se sobrescribe: la '
                  + 'pérdida de un ejercicio se mide contra el apetito de ese ejercicio, que es '
                  + 'lo que permite explicar después por qué se consideró aceptable.' }),
    cuadro([
      { titulo: 'Ejercicio', clase: 'cifra', celda: e => String(e.anio) },
      { titulo: 'Monto base', clase: 'cifra derecha', celda: e => soles(e.monto_base) },
      { titulo: 'Apetito', clase: 'cifra derecha',
        celda: e => `${e.apetito_pct} % · ${soles(e.apetito_soles)}` },
      { titulo: 'Tolerancia', clase: 'cifra derecha',
        celda: e => `${e.tolerancia_pct} % · ${soles(e.tolerancia_soles)}` },
      { titulo: 'Pérdida', clase: 'cifra derecha', celda: e => soles(e.perdida_acumulada) },
      { titulo: 'Consumo', clase: 'cifra derecha',
        celda: e => e.consumo_del_apetito_pct === null ? '—' : `${e.consumo_del_apetito_pct} %` },
      { titulo: 'Resultado', clase: 'centro',
        celda: e => e.excedio_tolerancia ? chip('Excedió la tolerancia', 'muyalto')
          : e.excedio_apetito ? chip('Excedió el apetito', 'moderado')
          : chip('Dentro del apetito', 'bajo') },
      { titulo: 'Acta', celda: e => e.acta || '—' },
      { titulo: '', clase: 'derecha', celda: e => puedeDeclarar
          ? n('button', {
              clase: 'boton menudo', texto: 'Corregir',
              onClick: async () => {
                const d = await api.obtener(`/api/apetito/${e.anio}`);
                formaDeclaracion(d, null, recargar);
              },
            })
          : '' },
    ], serie.ejercicios, {
      vacio: 'Todavía no hay ejercicios declarados.',
    }),
  ]), null, false);
}

/* ── Formulario de declaración ──────────────────────────────────────────── */

function formaDeclaracion(declaracion, sugerencia, alTerminar) {
  const esNuevo = !declaracion;
  const base = declaracion || sugerencia || {};
  const anioActual = new Date().getFullYear();

  /* Vista previa de los montos, que se recalcula mientras se escribe: quien declara
     debe ver en soles la cifra que está aprobando, no solo el porcentaje. */
  const previa = n('div', { clase: 'aviso-forma dato', estilo: 'margin-top:4px' });

  const campoMonto = entrada('monto_base', {
    tipo: 'number', paso: 'any', min: 0,
    valor: base.monto_base !== null && base.monto_base !== undefined ? base.monto_base : '',
    requerido: true,
  });
  /* «any» y no un paso fijo: con 0.01 el navegador rechaza 0.065 con el mensaje «los dos
     valores válidos más aproximados son 0.06 y 0.07», y no hay ninguna razón para imponer esa
     precisión. La API acepta cualquier decimal, y un apetito de tres cifras significativas
     sobre un patrimonio de decenas de millones son miles de soles de diferencia. */
  const campoApetito = entrada('apetito_pct', {
    tipo: 'number', paso: 'any', min: 0, max: 100,
    valor: base.apetito_pct ?? 0.45, requerido: true,
  });
  const campoTolerancia = entrada('tolerancia_pct', {
    tipo: 'number', paso: 'any', min: 0, max: 100,
    valor: base.tolerancia_pct ?? 0.65, requerido: true,
  });

  function refrescarPrevia() {
    const monto = Number(campoMonto.value) || 0;
    const ap = Number(campoApetito.value) || 0;
    const tol = Number(campoTolerancia.value) || 0;
    if (!monto) {
      previa.textContent = 'Indica el monto base para ver los límites en soles.';
      return;
    }
    previa.replaceChildren(
      n('div', { estilo: 'font-weight:600;margin-bottom:4px', texto: 'Límites que se aprueban' }),
      n('div', { clase: 'cifra',
                 texto: `Apetito: ${ap} % de ${soles(monto)} = ${soles(monto * ap / 100)}` }),
      n('div', { clase: 'cifra',
                 texto: `Tolerancia: ${tol} % de ${soles(monto)} = ${soles(monto * tol / 100)}` }),
      /* replaceChildren NO filtra los valores nulos como hace el ayudante «n»: un null se
         convierte en un nodo de texto que muestra la palabra «null» en pantalla. Por eso el
         aviso condicional se envuelve en un nodo que siempre existe. */
      n('div', {}, [
        ap > tol
          ? n('div', { estilo: 'margin-top:6px;color:var(--rojo)',
                       texto: 'El apetito no puede superar la tolerancia.' })
          : null,
      ]),
    );
  }
  [campoMonto, campoApetito, campoTolerancia].forEach(c =>
    c.addEventListener('input', refrescarPrevia));

  const campos = [
    n('p', { clase: 'aviso-forma dato',
             texto: 'Los montos en soles no se declaran: se derivan del monto base y de los '
                  + 'porcentajes aprobados por el Comité. Si más adelante se rectifica el '
                  + 'patrimonio efectivo, basta corregir el monto base y los límites se '
                  + 'recalculan.' }),
  ];

  if (esNuevo) {
    const anios = [];
    for (let a = anioActual + 1; a >= anioActual - 6; a--) anios.push({ valor: a, texto: String(a) });
    campos.push(campo('Ejercicio', lista('anio', anios, base.anio || anioActual, { vacio: false }),
      'Hay una sola declaración por año. Para corregir una existente, usa «Corregir».'));
  } else {
    campos.push(n('p', { clase: 'ayuda', estilo: 'margin:0 0 14px',
                         texto: `Ejercicio ${declaracion.anio}. El año identifica la `
                              + 'declaración y no se modifica.' }));
  }

  campos.push(
    campo('Base de cálculo', entrada('base_calculo', {
      valor: base.base_calculo || 'Patrimonio efectivo al cierre del año' }),
      'Qué magnitud se está usando. El Comité aprobó el patrimonio efectivo al cierre del año.'),
    campo('Monto base en soles', campoMonto,
      'Patrimonio efectivo al cierre del ejercicio, según los estados financieros.'),
    n('div', { clase: 'fila c2' }, [
      campo('Apetito %', campoApetito, 'Nivel deseado de pérdida acumulada.'),
      campo('Tolerancia %', campoTolerancia, 'Límite máximo. No puede ser menor que el apetito.'),
    ]),
    previa,
    n('div', { clase: 'fila c2' }, [
      campo('Aprobado por', entrada('aprobado_por', {
        valor: base.aprobado_por || 'Comité de Riesgos' })),
      campo('Fecha de aprobación', entrada('fecha_aprobacion', {
        tipo: 'date', valor: base.fecha_aprobacion || '' })),
    ]),
    campo('Acta', entrada('acta', { valor: base.acta || '' }),
      'Referencia del acta de sesión, para poder rastrear la aprobación.'),
    campo('Observaciones', area('observaciones', { valor: base.observaciones || '' })),
  );

  dialogoForma({
    titulo: esNuevo ? 'Declarar el apetito de pérdida' : `Corregir el apetito de ${declaracion.anio}`,
    ancho: true,
    etiquetaGuardar: esNuevo ? 'Declarar' : 'Guardar cambios',
    campos,
    alGuardar: async datos => {
      for (const clave of ['anio', 'monto_base', 'apetito_pct', 'tolerancia_pct']) {
        if (datos[clave] !== undefined) datos[clave] = Number(datos[clave]);
      }
      let resultado;
      if (esNuevo) {
        resultado = await api.crear('/api/apetito', datos);
        nota(`Apetito de ${resultado.anio} declarado: ${soles(resultado.apetito_soles)} de `
           + `apetito y ${soles(resultado.tolerancia_soles)} de tolerancia.`, 'hecho', 9);
      } else {
        delete datos.anio;
        resultado = await api.ajustar(`/api/apetito/${declaracion.anio}`, datos);
        nota(`Apetito de ${resultado.anio} actualizado: ${soles(resultado.apetito_soles)} de `
           + `apetito y ${soles(resultado.tolerancia_soles)} de tolerancia.`, 'hecho', 9);
      }
      if (alTerminar) await alTerminar();
    },
  });

  refrescarPrevia();
}

/* ── Indicador para el tablero ──────────────────────────────────────────── */

export async function cifreroApetito() {
  let consumo;
  try {
    consumo = await api.obtener('/api/apetito/consumo');
  } catch {
    return null;
  }

  if (!consumo.declarado) {
    /* Sin apetito declarado, la tarjeta lleva a declararlo: es la acción que corresponde, y
       decir «decláralo en Administración» sin llevar allá obliga a buscarlo a mano. */
    return cifrero('—', 'Apetito de pérdida', {
      tono: 'aviso',
      nota: `Sin declarar para ${consumo.anio}.`,
      ir: 'admin?panel=apetito',
      rotuloIr: 'Declarar el apetito →',
      destino: 'Abre la declaración de apetito de pérdida en Administración',
    });
  }

  return cifrero(`${consumo.consumo_del_apetito_pct ?? '—'} %`,
                 'Apetito de pérdida consumido', {
    tono: TONO_ESTADO[consumo.estado] || '',
    nota: `${soles(consumo.perdida_acumulada)} de ${soles(consumo.apetito_soles)} `
        + `· ${consumo.estado.toLowerCase()}`,
    /* La pérdida acumulada del año viene de los eventos registrados: ahí está el detalle
       que explica la cifra. */
    ir: 'eventos',
    rotuloIr: 'Ver los eventos que la componen →',
    destino: 'Abre los eventos de pérdida, que son el origen de la cifra acumulada',
  });
}
