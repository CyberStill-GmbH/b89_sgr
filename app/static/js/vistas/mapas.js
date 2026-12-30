/* Renderizador de mapas de calor.

   Los cuatro mapas del sistema —riesgos, controles, planes e indicadores— comparten la
   misma estructura: una cuadrícula con dos ejes discretos y fichas dentro de cada celda.
   Se escribió una sola pieza porque el aprendizaje debe transferirse: quien entiende el
   mapa de riesgos entiende los otros tres sin volver a averiguar nada.

   El color de cada celda lo decide quien llama, no el renderizador. Verde, ámbar y rojo
   son lenguaje regulatorio y solo deben aparecer cuando significan criticidad o semáforo;
   en el mapa de controles, por ejemplo, la tinta va al revés que en el de riesgos, porque
   ahí un valor alto es bueno. */

import { entero, llave, n, tarjeta } from '../ui.js';

/* opciones:
     filas, columnas   → [{nivel, etiqueta, apunte?}]  (filas se dibuja de arriba a abajo)
     celdas            → [{fila, columna, fichas: [{codigo, titulo, id}], nivel?}]
     tono(fila, columna, celda) → 'bajo' | 'moderado' | 'alto' | 'muyalto' | null
     alPulsarFicha(ficha)
     esquina           → {vertical, horizontal} etiquetas de los dos ejes
*/
export function mapaDeCalor(opciones) {
  const { filas, columnas, celdas, tono, alPulsarFicha, esquina } = opciones;
  const porClave = new Map(celdas.map(c => [`${c.fila}-${c.columna}`, c]));

  const rejilla = n('div', {
    clase: 'mapa',
    estilo: `grid-template-columns:112px repeat(${columnas.length}, minmax(0, 1fr))`,
  });

  /* La leyenda llega como dos etiquetas y no como una cadena de HTML: el renderizador no
     tiene forma de convertir un dato en marcado, ni por descuido de quien lo llame. */
  rejilla.appendChild(n('div', { clase: 'esquina' }, [
    n('div', { clase: 'rotulo', estilo: 'text-align:right;line-height:1.3' }, [
      n('span', { texto: (esquina && esquina.vertical) || '' }),
      n('br'),
      n('span', { texto: (esquina && esquina.horizontal) || '' }),
    ]),
  ]));

  for (const columna of columnas) {
    rejilla.appendChild(n('div', { clase: 'eje-x' }, [
      n('span', { clase: 'nivel', estilo: 'color:var(--tinta);font-size:11.5px',
                  texto: columna.etiqueta }),
      columna.apunte ? n('span', { clase: 'nivel', texto: columna.apunte }) : null,
    ]));
  }

  let retardo = 0;
  for (const fila of filas) {
    rejilla.appendChild(n('div', { clase: 'eje-y' }, [
      n('span', { clase: 'nivel', estilo: 'color:var(--tinta);font-size:11.5px',
                  texto: fila.etiqueta }),
      fila.apunte ? n('span', { clase: 'nivel', texto: fila.apunte }) : null,
    ]));

    for (const columna of columnas) {
      const celda = porClave.get(`${fila.nivel}-${columna.nivel}`);
      const fichas = (celda && celda.fichas) || [];
      const nivel = tono ? tono(fila.nivel, columna.nivel, celda) : null;

      rejilla.appendChild(n('div', {
        clase: 'celda' + (nivel ? ` n-${llave(nivel)}` : ''),
        estilo: `animation-delay:${retardo}ms`,
        title: `${fila.etiqueta} · ${columna.etiqueta}`
             + (fichas.length ? ` — ${fichas.length} registro(s)` : ' — sin registros'),
      }, [
        fichas.length
          ? n('span', { clase: 'score cifra', texto: String(fichas.length) })
          : null,
        n('div', { clase: 'fichas' }, fichas.map(ficha => n('button', {
          clase: 'ficha',
          title: ficha.titulo,
          texto: ficha.codigo,
          onClick: () => alPulsarFicha && alPulsarFicha(ficha),
        }))),
      ]));
      retardo += 10;
    }
  }

  return rejilla;
}

/* Envoltura habitual: mapa, leyenda opcional y una lectura en prosa de qué mirar */
export function tarjetaMapa(titulo, rejilla, lectura, acciones, leyenda) {
  return tarjeta(titulo, [
    rejilla,
    leyenda || null,
    lectura ? n('p', { clase: 'ayuda', estilo: 'margin-top:12px', texto: lectura }) : null,
  ], acciones);
}

export function leyendaCriticidad(niveles, etiqueta = 'Criticidad') {
  return n('div', {
    estilo: 'display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:14px',
  }, [
    n('span', { clase: 'rotulo', texto: etiqueta }),
    ...niveles.map(x => n('span', { clase: `chip ${llave(x)}`, texto: x })),
  ]);
}

export function pieDeMapa(total, sinUbicar, etiquetaSinUbicar) {
  return n('span', { clase: 'rotulo', texto: `${entero(total)} ubicados`
    + (sinUbicar ? ` · ${entero(sinUbicar)} ${etiquetaSinUbicar}` : '') });
}
