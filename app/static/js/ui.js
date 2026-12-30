/* Piezas de interfaz compartidas: construcción de nodos, formato de cifras,
   cuadros, diálogos y avisos flotantes. Todo el texto que ve la persona se
   redacta aquí o en las vistas, nunca se muestra un mensaje del servidor sin
   antes comprobar que se entiende sin conocer el modelo de datos. */

/* ── Construcción de nodos ──────────────────────────────────────────────── */

/* Construye un nodo del DOM. Todo el texto se asigna con textContent, nunca como HTML:
   así ningún dato registrado en el sistema puede convertirse en marcado ejecutable. Para
   una leyenda con salto de línea, se pasan varios hijos. */
export function n(etiqueta, props = {}, hijos = []) {
  const nodo = document.createElement(etiqueta);
  for (const [clave, valor] of Object.entries(props)) {
    if (valor === null || valor === undefined || valor === false) continue;
    if (clave === 'clase') nodo.className = valor;
    // No hay opción para asignar HTML. Existió y se retiró: mientras el ayudante la
    // ofrezca, basta que alguien le pase un dato en vez de un literal para abrir una
    // inyección, y esa clase de error no se detecta leyendo el código de la pantalla.
    else if (clave === 'texto') nodo.textContent = valor;
    else if (clave === 'estilo') nodo.setAttribute('style', valor);
    else if (clave.startsWith('on')) nodo.addEventListener(clave.slice(2).toLowerCase(), valor);
    else if (clave === 'datos') for (const [k, v] of Object.entries(valor)) nodo.dataset[k] = v;
    else if (valor === true) nodo.setAttribute(clave, '');
    else nodo.setAttribute(clave, valor);
  }
  for (const hijo of [].concat(hijos)) {
    if (hijo === null || hijo === undefined || hijo === false) continue;
    nodo.appendChild(typeof hijo === 'string' ? document.createTextNode(hijo) : hijo);
  }
  return nodo;
}

export function vaciar(nodo) { while (nodo.firstChild) nodo.removeChild(nodo.firstChild); }

/* ── Formato ────────────────────────────────────────────────────────────── */

export function num(valor, decimales = 2) {
  if (valor === null || valor === undefined || valor === '') return '—';
  return Number(valor).toLocaleString('es-PE',
    { minimumFractionDigits: decimales, maximumFractionDigits: decimales });
}

export function entero(valor) {
  if (valor === null || valor === undefined) return '—';
  return Number(valor).toLocaleString('es-PE');
}

export function soles(valor) {
  if (valor === null || valor === undefined || valor === '') return '—';
  return 'S/ ' + Number(valor).toLocaleString('es-PE',
    { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function score(valor) {
  if (valor === null || valor === undefined) return '—';
  return num(valor, Number.isInteger(Number(valor)) ? 0 : 2);
}

export function pct(valor, decimales = 1) {
  if (valor === null || valor === undefined) return '—';
  return num(valor, decimales) + ' %';
}

export function fecha(iso) {
  if (!iso) return '—';
  const [a, m, d] = String(iso).slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

/* Zona en la que se muestran las horas. La publica /api/estado y la fija app.js al arrancar;
   hasta entonces se usa la de Perú, que es la instalación prevista. */
let zonaEntidad = 'America/Lima';

export function fijarZona(zona) {
  if (zona) zonaEntidad = zona;
}

/* Las marcas de tiempo de la API son instantes UTC y llegan sin desplazamiento. Una cadena
   de fecha y hora sin desplazamiento la interpreta JavaScript como hora LOCAL, así que sin
   añadirle la Z el reloj se corría cinco horas. Se marca como UTC y se formatea en la zona
   de la entidad, no en la del equipo: la hora de un asiento de auditoría no puede depender
   de cómo tenga configurado el reloj quien abre la pantalla. */
function comoUTC(iso) {
  if (typeof iso !== 'string') return new Date(iso);
  const tieneZona = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(iso);
  return new Date(tieneZona ? iso : iso + 'Z');
}

export function fechaHora(iso) {
  if (!iso) return '—';
  const f = comoUTC(iso);
  if (isNaN(f)) return fecha(iso);
  return f.toLocaleString('es-PE', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit', timeZone: zonaEntidad,
  });
}

export function haceCuanto(iso) {
  if (!iso) return '';
  const minutos = Math.round((Date.now() - comoUTC(iso).getTime()) / 60000);
  if (minutos < 1) return 'ahora';
  if (minutos < 60) return `hace ${minutos} min`;
  const horas = Math.round(minutos / 60);
  if (horas < 24) return `hace ${horas} h`;
  const dias = Math.round(horas / 24);
  if (dias < 30) return `hace ${dias} día${dias === 1 ? '' : 's'}`;
  return fecha(iso);
}

export function hoy() { return new Date().toISOString().slice(0, 10); }

export function enDias(dias) {
  const f = new Date();
  f.setDate(f.getDate() + dias);
  return f.toISOString().slice(0, 10);
}

/* ── Distintivos ────────────────────────────────────────────────────────── */

/* Normaliza «Muy alto» → «muyalto», «Ámbar» → «ambar», para usarlo como clase */
export function llave(texto) {
  return String(texto || '')
    .toLowerCase()
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]/g, '');
}

export function chip(texto, claseExtra) {
  if (!texto || texto === '—') return n('span', { clase: 'chip neutro', texto: '—' });
  return n('span', { clase: `chip ${claseExtra || llave(texto)}`, texto });
}

export function cifrero(valor, etiqueta, opciones = {}) {
  const cuerpo = [
    n('div', { clase: 'valor', texto: valor }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
    opciones.nota ? n('div', { clase: 'nota', texto: opciones.nota }) : null,
  ];

  /* Con «ir», la tarjeta lleva al listado que explica la cifra. Se construye como un enlace
     y no como un div con onclick, porque un enlace ya trae de fábrica lo que hace falta: se
     alcanza con el tabulador, responde al intro, muestra el destino en la barra de estado y
     se puede abrir en otra pestaña con cmd o control. */
  if (!opciones.ir) {
    return n('div', { clase: 'cifrero ' + (opciones.tono || '') }, cuerpo);
  }

  return n('a', {
    clase: 'cifrero pulsable ' + (opciones.tono || ''),
    href: '#/' + opciones.ir.replace(/^#?\/?/, ''),
    title: opciones.destino || `Ver el detalle de ${etiqueta.toLowerCase()}`,
  }, cuerpo.concat([
    n('span', { clase: 'cifrero-ir', 'aria-hidden': 'true',
                texto: opciones.rotuloIr || 'Ver el detalle →' }),
  ]));
}

/* Aviso de que la pantalla llegó acotada por un filtro de la dirección.

   Sin esto, pulsar una cifra del tablero deja al usuario ante una lista corta sin ninguna
   explicación de por qué faltan registros. El aviso dice qué se está mostrando y ofrece
   quitarlo, que es la única forma de que la navegación por cifras no desconcierte. */
export function avisoFiltrado(descripcion, alQuitar) {
  return n('div', { clase: 'aviso-filtro' }, [
    n('span', { texto: 'Mostrando solo: ' }),
    n('b', { texto: descripcion }),
    n('button', {
      clase: 'boton menudo', texto: 'Ver todos', estilo: 'margin-left:auto',
      onClick: alQuitar,
    }),
  ]);
}

/* ── Cuadros ────────────────────────────────────────────────────────────── */

/* columnas: [{titulo, clase?, celda: fila => nodo|string}] */
/* ── Buscador sobre una lista ya cargada ─────────────────────────────────────

   Filtra en el navegador, no en el servidor. Es lo correcto para catálogos —áreas, procesos,
   activos, usuarios—: son listas de decenas o cientos de filas que ya vinieron completas, y
   consultar al servidor en cada tecla añadiría espera sin ahorrar nada.

   Ignora tildes y mayúsculas en las dos direcciones: escribir «captacion» encuentra
   «Captación». En castellano eso no es un lujo, es la diferencia entre que el buscador sirva o
   que la gente deje de usarlo. */

export function sinTildes(texto) {
  return String(texto || '')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

export function buscador({ filas, texto, pintar, pista, etiqueta, filtros = [] }) {
  const caja = entrada('busqueda', { pista: pista || 'Buscar…' });
  caja.type = 'search';
  caja.setAttribute('autocomplete', 'off');

  const conteo = n('span', { clase: 'ayuda paginacion-cuenta' });
  const destino = n('div');

  /* ── Filtros por columna ───────────────────────────────────────────────────

     Las opciones se DERIVAN de los datos: solo aparece lo que existe en la lista. Escribir a
     mano los valores posibles produce desplegables con opciones que no devuelven nada —tipos
     que la entidad no usa, estados que nadie tiene— y quien las prueba concluye que el filtro
     está roto.

     Se derivan de TODAS las filas, no de las que pasan los otros filtros: si la lista cambiara
     al elegir, las opciones bailarían bajo el cursor y sería imposible volver atrás. */
  const controles = filtros.map(f => {
    const vistos = new Map();
    for (const fila of filas) {
      const valor = f.valor(fila);
      if (valor === null || valor === undefined || valor === '') continue;
      const clave = String(valor);
      vistos.set(clave, (vistos.get(clave) || 0) + 1);
    }

    let claves = [...vistos.keys()];
    // Un orden declarado gana sobre el alfabético: «Alto, Medio, Bajo» se lee mejor que
    // «Alto, Bajo, Medio», y en una escala el alfabético es directamente engañoso.
    claves = f.orden
      ? claves.sort((a, b) => {
          const ia = f.orden.indexOf(a), ib = f.orden.indexOf(b);
          return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a.localeCompare(b, 'es');
        })
      : claves.sort((a, b) => a.localeCompare(b, 'es'));

    // El nombre del campo se saca del texto SIN tildes: con `\W` la «Á» de «Área» se comía
    // la primera letra y quedaba «filtro_rea», que nadie podría localizar ni depurar.
    const clave_campo = `filtro_${sinTildes(f.etiqueta).replace(/[^a-z0-9]+/g, '_')}`;
    const selector = lista(clave_campo,
      claves.map(k => ({ valor: k, texto: `${k} (${vistos.get(k)})` })),
      '', { vacio: `${f.etiqueta}: todos` });
    selector.classList.add('menudo');
    selector.setAttribute('aria-label', f.etiqueta);
    // Marca para que el estilo pueda resaltar el filtro que SÍ está recortando la lista.
    const marcar = () => {
      if (selector.value) selector.removeAttribute('data-vacio');
      else selector.setAttribute('data-vacio', '1');
    };
    marcar();
    selector.addEventListener('change', marcar);
    return { definicion: f, selector, disponibles: claves.length };
  }).filter(c => c.disponibles > 1);  // Un filtro con un solo valor no filtra nada.

  const limpiar = n('button', {
    clase: 'boton menudo', texto: 'Limpiar', hidden: true,
    onClick: () => {
      caja.value = '';
      for (const c of controles) c.selector.value = '';
      refrescar();
    },
  });

  function refrescar() {
    const aguja = sinTildes(caja.value.trim());
    const activos = controles.filter(c => c.selector.value);

    const visibles = filas.filter(fila => {
      for (const c of activos) {
        if (String(c.definicion.valor(fila) ?? '') !== c.selector.value) return false;
      }
      return !aguja || sinTildes(texto(fila)).includes(aguja);
    });

    const filtrando = aguja || activos.length;
    conteo.textContent = filtrando
      ? `${visibles.length} de ${filas.length}`
      : `${filas.length} registro(s)`;
    limpiar.hidden = !filtrando;

    vaciar(destino);
    if (filtrando && !visibles.length) {
      const dichos = [
        aguja ? `«${caja.value.trim()}»` : null,
        ...activos.map(c => `${c.definicion.etiqueta}: ${c.selector.value}`),
      ].filter(Boolean).join(' · ');
      destino.appendChild(vistaVacia(
        'Ningún registro coincide.',
        `Filtros activos — ${dichos}. Quita alguno o prueba con menos palabras.`,
        n('button', { clase: 'boton menudo', texto: 'Limpiar los filtros',
                      onClick: () => limpiar.click() }),
      ));
      return;
    }
    destino.appendChild(pintar(visibles));
  }

  caja.addEventListener('input', refrescar);
  for (const c of controles) c.selector.addEventListener('change', refrescar);
  refrescar();

  return n('div', {}, [
    n('div', { clase: 'barra-busqueda' }, [
      etiqueta ? n('label', { clase: 'ayuda', texto: etiqueta }) : null,
      caja,
      ...controles.map(c => c.selector),
      limpiar,
      conteo,
    ]),
    destino,
  ]);
}


/* ── Paginación ───────────────────────────────────────────────────────────────

   Va dentro de `cuadro` porque las cincuenta y tantas tablas del sistema pasan por acá:
   añadirla en cada pantalla habría dado cincuenta variantes parecidas y una que se olvida.

   El tamaño elegido se recuerda entre pantallas y entre sesiones. Volver a poner «10» cada vez
   que alguien abre una lista es la clase de detalle que hace que la gente deje de usar la
   paginación y vuelva a desplazarse hasta abajo. */
const TAMANOS = [10, 15, 20, 50, 100];
const CLAVE_TAMANO = 'sgr.filas-por-pagina';

function tamanoGuardado() {
  try {
    const guardado = Number(localStorage.getItem(CLAVE_TAMANO));
    if (guardado > 0) return guardado;
  } catch { /* Sin almacenamiento —modo privado, política del navegador—: se usa el defecto. */ }
  return 15;
}

function recordarTamano(valor) {
  try { localStorage.setItem(CLAVE_TAMANO, String(valor)); } catch { /* da igual */ }
}

export function cuadro(columnas, filas, opciones = {}) {
  if (!filas || !filas.length) {
    return vistaVacia(opciones.vacio || 'Todavía no hay registros.', opciones.invitacion, opciones.accion);
  }

  /* Con pocas filas no se pagina: un control de paginación sobre cuatro registros es ruido.
     El umbral es el tamaño más pequeño de la lista, para que nunca se oculte nada sin ofrecer
     la forma de verlo. */
  const paginar = opciones.paginar !== false && filas.length > TAMANOS[0];

  let porPagina = tamanoGuardado();
  let pagina = 1;

  const cuerpo = n('tbody');
  const marco = n('div', { clase: 'tabla-marco' });

  /* El pie se construye UNA vez y solo se le actualizan los textos.
     Reconstruirlo en cada repintado hacía que el `change` del campo personalizado ocurriera
     mientras ese mismo campo estaba siendo reemplazado, y el navegador protestaba: «the node
     to be removed is no longer a child of this node». Funcionaba de milagro. */
  const cuenta = n('div', { clase: 'paginacion-cuenta' });
  const posicion = n('span', { clase: 'ayuda' });

  const selector = lista('filas_por_pagina',
    [...TAMANOS.map(x => ({ valor: String(x), texto: `${x} por página` })),
     { valor: 'otro', texto: 'Personalizado…' }],
    TAMANOS.includes(porPagina) ? String(porPagina) : 'otro',
    { vacio: false });
  selector.classList.add('menudo');
  selector.setAttribute('aria-label', 'Filas por página');

  const personalizado = entrada('filas_personalizadas', {
    tipo: 'number', min: 1, max: 1000, valor: porPagina });
  personalizado.classList.add('menudo', 'paginacion-numero');
  personalizado.hidden = TAMANOS.includes(porPagina);
  personalizado.setAttribute('aria-label', 'Cuántas filas por página');

  function saltar(destino) {
    pagina = destino;
    pintar();
    // La tabla vuelve arriba: cambiar de página y quedarse a media altura deja a la persona
    // mirando el centro de una lista nueva sin saber que cambió.
    marco.scrollIntoView({ block: 'nearest' });
  }

  const anterior = n('button', { clase: 'boton menudo', texto: '‹ Anterior',
                                 onClick: () => saltar(pagina - 1) });
  const siguiente = n('button', { clase: 'boton menudo', texto: 'Siguiente ›',
                                  onClick: () => saltar(pagina + 1) });

  selector.addEventListener('change', () => {
    if (selector.value === 'otro') {
      personalizado.hidden = false;
      personalizado.focus();
      return;
    }
    personalizado.hidden = true;
    porPagina = Number(selector.value);
    recordarTamano(porPagina);
    pagina = 1;
    pintar();
  });
  personalizado.addEventListener('change', () => {
    porPagina = Math.max(1, Math.min(1000, Number(personalizado.value) || porPagina));
    recordarTamano(porPagina);
    pagina = 1;
    pintar();
  });

  const pie = n('div', { clase: 'paginacion' }, [
    n('div', { clase: 'paginacion-tamano' }, [selector, personalizado]),
    cuenta,
    n('div', { clase: 'paginacion-pasos' }, [anterior, posicion, siguiente]),
  ]);

  /* ── Ordenar por columna ──────────────────────────────────────────────────

     Toda tabla del sistema lo hereda con esto: pulsar una cabecera ordena por esa columna,
     pulsarla otra vez invierte, y una tercera vez vuelve al orden en que llegaron los datos
     —que casi nunca es arbitrario: la matriz llega por criticidad, los pendientes por lo que
     vence antes—. Sin ese tercer estado, ordenar sería un camino de ida.

     El valor por el que se ordena lo puede declarar la columna en `orden`. Si no lo declara,
     se toma el TEXTO de la celda ya pintada: así funciona también en las columnas que
     devuelven nodos, sin obligar a tocar las cuarenta tablas que ya existen. */
  const original = filas;
  let columnaOrden = null;
  let descendente = false;

  function valorDe(columna, fila) {
    if (typeof columna.orden === 'function') return columna.orden(fila);
    const contenido = columna.celda(fila);
    if (typeof contenido === 'number') return contenido;
    if (typeof contenido === 'string') return contenido;
    return (contenido && contenido.textContent) || '';
  }

  function comparar(columna) {
    return (a, b) => {
      const x = valorDe(columna, a);
      const y = valorDe(columna, b);
      if (typeof x === 'number' && typeof y === 'number') return x - y;
      // Los números escritos como texto —importes, porcentajes, códigos— se comparan como
      // números: si no, «PA-10» iría antes que «PA-9» y la lista parecería desordenada.
      const nx = Number(String(x).replace(/[^\d.-]/g, ''));
      const ny = Number(String(y).replace(/[^\d.-]/g, ''));
      if (!Number.isNaN(nx) && !Number.isNaN(ny) && String(x).match(/\d/) && String(y).match(/\d/)
          && nx !== ny) {
        return nx - ny;
      }
      return String(x).localeCompare(String(y), 'es', { numeric: true, sensitivity: 'base' });
    };
  }

  function ordenarPor(indice) {
    if (columnaOrden === indice) {
      if (!descendente) { descendente = true; }
      else { columnaOrden = null; descendente = false; }   // tercera pulsación: orden original
    } else {
      columnaOrden = indice;
      descendente = false;
    }

    if (columnaOrden === null) {
      filas = original;
    } else {
      filas = [...original].sort(comparar(columnas[columnaOrden]));
      if (descendente) filas.reverse();
    }
    pagina = 1;
    pintarCabecera();
    pintar();
  }

  const cabecera = n('tr');

  function pintarCabecera() {
    cabecera.replaceChildren(...columnas.map((c, i) => {
      // Una columna sin título es de acciones: ordenar por ella no significa nada.
      if (!c.titulo || c.ordenable === false) {
        return n('th', { clase: c.clase || '', texto: c.titulo || '' });
      }
      const activa = columnaOrden === i;
      return n('th', {
        clase: (c.clase || '') + ' ordenable' + (activa ? ' ordenada' : ''),
        'aria-sort': activa ? (descendente ? 'descending' : 'ascending') : 'none',
      }, [
        n('button', {
          clase: 'orden-boton', type: 'button',
          onClick: () => ordenarPor(i),
          title: `Ordenar por ${c.titulo}`,
        }, [
          n('span', { texto: c.titulo }),
          n('span', {
            clase: 'orden-marca',
            texto: activa ? (descendente ? '↓' : '↑') : '',
            'aria-hidden': 'true',
          }),
        ]),
      ]);
    }));
  }

  function filaDe(fila) {
    const tr = n('tr', { clase: opciones.alPulsar ? 'pulsable' : '' },
      columnas.map(c => {
        const contenido = c.celda(fila);
        return n('td', { clase: c.clase || '' },
          [typeof contenido === 'string' || typeof contenido === 'number'
            ? document.createTextNode(String(contenido)) : contenido]);
      }));
    if (opciones.alPulsar) tr.addEventListener('click', () => opciones.alPulsar(fila));
    return tr;
  }

  function pintar() {
    const total = filas.length;
    const paginas = paginar ? Math.max(1, Math.ceil(total / porPagina)) : 1;
    pagina = Math.min(Math.max(1, pagina), paginas);

    const desde = paginar ? (pagina - 1) * porPagina : 0;
    const hasta = paginar ? Math.min(desde + porPagina, total) : total;

    cuerpo.replaceChildren(...filas.slice(desde, hasta).map(filaDe));
    if (!paginar) { pie.replaceChildren(); return; }

    cuenta.textContent = `${desde + 1}–${hasta} de ${total}`;
    posicion.textContent = `Página ${pagina} de ${paginas}`;
    anterior.disabled = pagina <= 1;
    siguiente.disabled = pagina >= paginas;
  }

  pintarCabecera();
  marco.appendChild(n('table', { clase: 'cuadro' }, [
    n('thead', {}, [cabecera]),
    cuerpo,
  ]));
  pintar();

  return paginar ? n('div', {}, [marco, pie]) : marco;
}

/* ── Tabla que pide sus páginas al servidor ───────────────────────────────────

   `cuadro` pagina lo que ya tiene en memoria, que es lo correcto para un catálogo de sesenta
   procesos. No lo es para la pista de auditoría ni el registro de actividad: esas tablas
   crecen con cada operación del sistema y no tienen techo. Traerlas enteras para que el
   navegador recorte funciona con trescientas filas y deja de funcionar mucho antes de lo que
   parece —la consulta tarda, la respuesta pesa, y el navegador construye miles de nodos que
   nadie va a mirar—.

   Acá se pide un tramo por vez. El servidor devuelve `{ total, filas }`, y con el total se
   puede ofrecer la navegación sin traer nada más.

   @param cargar  async ({ desplazamiento, limite }) → { total, filas }
*/
export function cuadroRemoto(columnas, cargar, opciones = {}) {
  let porPagina = tamanoGuardado();
  let pagina = 1;
  let total = 0;

  const zona = n('div');
  const pie = n('div', { clase: 'paginacion' });
  const cuenta = n('div', { clase: 'paginacion-cuenta' });
  const posicion = n('span', { clase: 'ayuda' });

  const selector = lista('filas_por_pagina',
    [...TAMANOS.map(x => ({ valor: String(x), texto: `${x} por página` })),
     { valor: 'otro', texto: 'Personalizado…' }],
    TAMANOS.includes(porPagina) ? String(porPagina) : 'otro', { vacio: false });
  selector.classList.add('menudo');
  selector.setAttribute('aria-label', 'Filas por página');

  const personalizado = entrada('filas_personalizadas', {
    tipo: 'number', min: 1, max: 500, valor: porPagina });
  personalizado.classList.add('menudo', 'paginacion-numero');
  personalizado.hidden = TAMANOS.includes(porPagina);

  const anterior = n('button', { clase: 'boton menudo', texto: '‹ Anterior',
                                 onClick: () => ir(pagina - 1) });
  const siguiente = n('button', { clase: 'boton menudo', texto: 'Siguiente ›',
                                  onClick: () => ir(pagina + 1) });

  async function ir(destino) {
    pagina = Math.max(1, destino);

    // Se deshabilitan mientras llega la respuesta: sin esto, pulsar «Siguiente» tres veces
    // rápido lanza tres consultas y pinta la que conteste última, que no tiene por qué ser
    // la de la página que la persona pidió.
    anterior.disabled = siguiente.disabled = true;
    zona.replaceChildren(cargando());

    try {
      const r = await cargar({
        desplazamiento: (pagina - 1) * porPagina,
        limite: porPagina,
      });
      total = r.total ?? (r.filas || []).length;
      const filas = r.filas || [];

      // Si se borró contenido mientras se navegaba, la página pedida puede haber dejado de
      // existir: se retrocede en lugar de mostrar una tabla vacía sin explicación.
      if (!filas.length && pagina > 1 && total > 0) {
        return ir(Math.max(1, Math.ceil(total / porPagina)));
      }

      zona.replaceChildren(
        filas.length
          ? cuadro(columnas, filas, { ...opciones, paginar: false })
          : vistaVacia(opciones.vacio || 'No hay registros.', opciones.invitacion));

      const paginas = Math.max(1, Math.ceil(total / porPagina));
      const desde = total ? (pagina - 1) * porPagina + 1 : 0;
      cuenta.textContent = `${desde}–${(pagina - 1) * porPagina + filas.length} de ${total}`;
      posicion.textContent = `Página ${pagina} de ${paginas}`;
      anterior.disabled = pagina <= 1;
      siguiente.disabled = pagina >= paginas;
    } catch (error) {
      zona.replaceChildren(vistaVacia(
        'No se pudo cargar esta página.',
        error.message || 'Vuelve a intentarlo.',
        n('button', { clase: 'boton menudo', texto: 'Reintentar',
                      onClick: () => ir(pagina) })));
      anterior.disabled = pagina <= 1;
      siguiente.disabled = false;
    }
  }

  selector.addEventListener('change', () => {
    if (selector.value === 'otro') { personalizado.hidden = false; personalizado.focus(); return; }
    personalizado.hidden = true;
    porPagina = Number(selector.value);
    recordarTamano(porPagina);
    ir(1);
  });
  personalizado.addEventListener('change', () => {
    porPagina = Math.max(1, Math.min(500, Number(personalizado.value) || porPagina));
    recordarTamano(porPagina);
    ir(1);
  });

  pie.append(
    n('div', { clase: 'paginacion-tamano' }, [selector, personalizado]),
    cuenta,
    n('div', { clase: 'paginacion-pasos' }, [anterior, posicion, siguiente]),
  );

  ir(1);
  // `recargar` deja que la pantalla vuelva a la primera página al cambiar un filtro.
  const nodo = n('div', {}, [zona, pie]);
  nodo.recargar = () => ir(1);
  return nodo;
}


/* Las mascotas del manual de marca (pág. 12). Aparecen en dos situaciones y sólo en dos,
   porque una ilustración repetida en cada pantalla deja de significar nada:

   · MUNDI, el globo con lentes, en el vacío INICIAL —cuando todavía no hay nada registrado—.
     Nunca en un filtro sin resultados: ahí la ilustración celebraría una búsqueda fallida.
   · REMI, la mascota de «despegamos», cuando el vacío es porque el trabajo está HECHO.

   Van sobre color plano, como pide el manual, y nunca sueltas sobre el lienzo. */
const MASCOTAS = {
  mundi: { archivo: '/img/mundi.png', tono: 'tono-mundi' },
  remi: { archivo: '/img/remi.png', tono: 'tono-remi' },
};

export function mascotaVacia(cual = 'mundi') {
  const m = MASCOTAS[cual] || MASCOTAS.mundi;
  return n('div', { clase: 'vacio-mascota ' + m.tono }, [
    n('img', { src: m.archivo, alt: '', 'aria-hidden': 'true' }),
  ]);
}

export function vistaVacia(titular, invitacion, accion, opciones = {}) {
  return n('div', {
    clase: 'vacio' + (opciones.clase ? ' ' + opciones.clase : ''),
  }, [
    opciones.mascota
      ? mascotaVacia(opciones.mascota === true ? 'mundi' : opciones.mascota)
      : (opciones.icono || null),
    n('div', { clase: 'titular', texto: titular }),
    invitacion ? n('div', { clase: 'apunte', texto: invitacion }) : null,
    accion ? n('div', { clase: 'cta' }, [].concat(accion)) : null,
  ]);
}

/* Los iconos se describen como datos —etiqueta y atributos— y se construyen con nodos, no
   asignando una cadena de marcado. El contenido de acá es literal y no hay riesgo hoy, pero
   la regla de que la interfaz nunca asigne HTML es absoluta a propósito: es lo único que
   evita que alguien escriba más adelante «svg.innerHTML = dato» sin que nadie lo note. Una
   prueba de intrusión la verifica en cada ejecución. */
const SVG_NS = 'http://www.w3.org/2000/svg';

function formaSvg(etiqueta, atributos) {
  const nodo = document.createElementNS(SVG_NS, etiqueta);
  for (const [clave, valor] of Object.entries(atributos)) {
    nodo.setAttribute(clave, String(valor));
  }
  return nodo;
}

/* Icono de empty state: trazo simple, sin emoji ni dependencia externa. */
export function iconoVacio(tipo = 'aviso') {
  const trazos = {
    llave: [
      ['circle', { cx: 7.5, cy: 15.5, r: 5.5 }],
      ['path', { d: 'M11.4 11.4 21 2' }],
      ['path', { d: 'M16 3.5 19 6.5' }],
      ['path', { d: 'M18 5.5 21.5 9' }],
    ],
    candado: [
      ['rect', { x: 5, y: 11, width: 14, height: 10, rx: 2 }],
      ['path', { d: 'M8 11V7a4 4 0 0 1 8 0v4' }],
    ],
    aviso: [
      ['path', { d: 'M12 9v4' }],
      ['path', { d: 'M12 17h.01' }],
      ['path', { d: 'M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z' }],
    ],
  };
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('width', '28');
  svg.setAttribute('height', '28');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.75');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  for (const [etiqueta, atributos] of (trazos[tipo] || trazos.aviso)) {
    svg.appendChild(formaSvg(etiqueta, atributos));
  }
  return n('div', { clase: 'vacio-icono tono-' + tipo }, [svg]);
}

export function tarjeta(titulo, contenido, acciones, ajustado = false) {
  const partes = [];
  if (titulo || acciones) {
    partes.push(n('header', {}, [
      n('h2', { texto: titulo || '' }),
      acciones ? n('div', { clase: 'acciones-vista' }, [].concat(acciones)) : null,
    ]));
  }
  partes.push(n('div', { clase: 'contenido' + (ajustado ? ' ajustado' : '') }, [].concat(contenido)));
  return n('section', { clase: 'tarjeta' }, partes);
}

export function cargando(mensaje = 'Cargando…') {
  return n('div', { clase: 'cargando', texto: mensaje });
}

/* ── Formularios ────────────────────────────────────────────────────────── */

export function campo(etiqueta, control, ayuda) {
  const destino = control._entrada
    || (control.matches && control.matches('input, select, textarea') ? control : null)
    || (control.querySelector && control.querySelector('input, select, textarea'))
    || control;
  const id = destino.id || ('c' + Math.random().toString(36).slice(2, 8));
  destino.id = id;

  /* El distintivo se DEDUCE del control, no se pasa como parámetro.
     Escribirlo a mano en cada llamada significaría recorrer los cuarenta formularios que ya
     existen y acertar en todos, y bastaría equivocarse en uno para que un campo dijera
     «obligatorio» sin serlo —o al revés, que es peor—. Leyendo `required` del control, el
     distintivo y la validación del navegador salen del MISMO sitio y no pueden discrepar.

     El asterisco solo no basta: es una convención que hay que conocer, y en un formulario
     largo se pierde entre el texto. Va la palabra completa. */
  const obligatorio = destino.required
    || (control.querySelector && !!control.querySelector('[required]'));

  return n('div', { clase: 'campo' + (obligatorio ? ' obligatorio' : '') }, [
    n('label', { for: id }, [
      n('span', { texto: etiqueta }),
      obligatorio
        ? n('span', { clase: 'marca-obligatorio', texto: 'Obligatorio' })
        : null,
    ]),
    control,
    ayuda ? n('div', { clase: 'ayuda', texto: ayuda }) : null,
  ]);
}

export function entrada(nombre, opciones = {}) {
  return n('input', {
    type: opciones.tipo || 'text',
    name: nombre,
    value: opciones.valor !== undefined && opciones.valor !== null ? opciones.valor : '',
    placeholder: opciones.pista || '',
    min: opciones.min, max: opciones.max, step: opciones.paso,
    required: opciones.requerido, ...(opciones.extra || {}),
  });
}

function svgOjo(tachado = false) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('width', '16');
  svg.setAttribute('height', '16');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '2');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  const formas = tachado
    ? [
        ['path', { d: 'M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19' }],
        ['path', { d: 'M14.12 14.12a3 3 0 1 1-4.24-4.24' }],
        ['line', { x1: 1, y1: 1, x2: 23, y2: 23 }],
      ]
    : [
        ['path', { d: 'M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z' }],
        ['circle', { cx: 12, cy: 12, r: 3 }],
      ];
  for (const [etiqueta, atributos] of formas) {
    svg.appendChild(formaSvg(etiqueta, atributos));
  }
  return svg;
}

/* Campo de contraseña con botón de mostrar/ocultar. Devuelve el envoltorio;
   la entrada real queda en envoltura._entrada para quien necesite escucharla. */
export function entradaClave(nombre, opciones = {}) {
  const input = entrada(nombre, { ...opciones, tipo: 'password' });
  if (opciones.autocomplete) input.setAttribute('autocomplete', opciones.autocomplete);
  const boton = n('button', {
    type: 'button',
    clase: 'ver-clave',
    'aria-label': 'Mostrar contraseña',
    title: 'Mostrar u ocultar',
  });
  boton.appendChild(svgOjo(false));
  boton.addEventListener('click', () => {
    const mostrar = input.type === 'password';
    input.type = mostrar ? 'text' : 'password';
    boton.setAttribute('aria-label', mostrar ? 'Ocultar contraseña' : 'Mostrar contraseña');
    vaciar(boton);
    boton.appendChild(svgOjo(mostrar));
  });
  const envoltura = n('div', { clase: 'campo-icono solo-ojo' }, [input, boton]);
  envoltura._entrada = input;
  return envoltura;
}

export function area(nombre, opciones = {}) {
  return n('textarea', {
    name: nombre, placeholder: opciones.pista || '', required: opciones.requerido,
    texto: opciones.valor || '',
    rows: opciones.filas || 3,
  });
}

/* valores: ['RO'] o [{valor, texto}] */
export function lista(nombre, valores, seleccionado, opciones = {}) {
  const items = (valores || []).map(v =>
    typeof v === 'object' ? v : { valor: v, texto: v });
  return n('select', { name: nombre, required: opciones.requerido, ...(opciones.extra || {}) },
    [
      opciones.vacio !== false
        ? n('option', { value: '', texto: opciones.vacio || 'Todos' })
        : null,
      ...items.map(i => n('option', {
        value: i.valor,
        texto: i.texto,
        selected: String(i.valor) === String(seleccionado),
      })),
    ]);
}

export function datosDeForma(forma) {
  const datos = {};
  for (const [clave, valor] of new FormData(forma).entries()) {
    if (valor === '') continue;
    datos[clave] = valor;
  }
  return datos;
}

/* Convierte los campos indicados a número, para no enviar cadenas al backend */
export function aNumeros(datos, campos) {
  for (const c of campos) {
    if (datos[c] !== undefined) datos[c] = Number(datos[c]);
  }
  return datos;
}

/* ── Diálogos ───────────────────────────────────────────────────────────── */

let velo = null;

/* El diálogo NO se cierra al pulsar fuera.

   Antes sí, y era la forma más fácil de perder un formulario a medio llenar: un clic
   desafortunado en el velo y todo lo escrito desaparecía sin preguntar. Un cierre accidental
   que destruye trabajo no es una comodidad.

   Las vías de salida son el botón Cancelar, la cruz y Escape, y las tres pasan por el
   guardián: si hay algo escrito, se pide confirmación antes de descartarlo. */

let guardianDeCierre = null;
/* Se llama una sola vez cuando el diálogo desaparece, de la forma que sea: Cancelar, la cruz,
   Escape, o porque otro diálogo lo reemplazó. Lo necesita quien usa el diálogo como pregunta
   y espera una respuesta, para no quedarse esperando una que ya no va a llegar. */
let avisoDeCierre = null;

export function dialogo({
  titulo, contenido, acciones, ancho = false, alIntentarCerrar = null, alCerrar = null,
}) {
  cerrarDialogo({ forzar: true });
  guardianDeCierre = alIntentarCerrar;
  avisoDeCierre = alCerrar;
  const caja = n('div', { clase: 'dialogo' + (ancho ? ' ancho' : '') }, [
    n('header', {}, [
      n('h2', { texto: titulo }),
      n('button', {
        clase: 'cerrar', 'aria-label': 'Cerrar', texto: '×',
        onClick: () => cerrarDialogo(),
      }),
    ]),
    n('div', { clase: 'contenido' }, [].concat(contenido)),
    acciones ? n('footer', {}, [].concat(acciones)) : null,
  ]);
  velo = n('div', { clase: 'velo' }, [caja]);
  document.getElementById('anfiteatro').appendChild(velo);
  const primero = caja.querySelector('input, select, textarea, button.principal');
  if (primero) primero.focus();
  return caja;
}

/* Cierra el diálogo. Con `forzar` se salta el guardián: lo usa el propio sistema cuando la
   operación terminó bien y ya no hay nada que perder. */
export function cerrarDialogo(opciones = {}) {
  if (!velo) return;
  if (!opciones.forzar && typeof guardianDeCierre === 'function') {
    if (guardianDeCierre() === false) return;   // el guardián se encarga de preguntar
  }
  guardianDeCierre = null;
  // Se toma y se limpia ANTES de avisar: si el aviso abre otro diálogo, no debe volver a
  // dispararse el de éste.
  const avisar = avisoDeCierre;
  avisoDeCierre = null;
  velo.remove();
  velo = null;
  if (typeof avisar === 'function') avisar();
}

document.addEventListener('keydown', e => { if (e.key === 'Escape') cerrarDialogo(); });

/* Diálogo con formulario. alGuardar recibe los datos y puede lanzar ErrorApi.

   Si hay algo escrito, cerrarlo pide confirmación. La advertencia se muestra DENTRO del propio
   diálogo y no en otro encima: un diálogo de confirmación sobre otro obliga a resolver qué pasa
   si se cierra el de arriba, y la respuesta nunca es obvia. Acá el pie se reemplaza por la
   pregunta y se puede volver a editar sin haber perdido nada. */
export function dialogoForma({
  titulo, campos, etiquetaGuardar = 'Guardar', alGuardar, ancho, alCerrar,
}) {
  /* `alCerrar` avisa cuando el diálogo se cierra SIN haber guardado. Lo necesita quien usa
     el formulario como una pregunta y espera la respuesta: si la persona cancela, hay que
     soltar esa espera en vez de dejarla colgada para siempre. */
  let guardado = false;
  const aviso = n('div');
  const forma = n('form', { autocomplete: 'off' }, [aviso, ...[].concat(campos)]);
  const guardar = n('button', {
    clase: 'boton principal', type: 'submit', form: null, texto: etiquetaGuardar,
  });
  const cancelar = n('button', {
    clase: 'boton', type: 'button', texto: 'Cancelar', onClick: () => cerrarDialogo(),
  });

  /* Estado inicial del formulario, para saber después si se tocó algo. Se compara con los
     valores y no con un indicador de «se pulsó una tecla»: quien escribe y borra no perdió
     nada, y preguntarle sería ruido. */
  let inicial = null;
  let preguntando = false;

  function huella() {
    const datos = new FormData(forma);
    return JSON.stringify([...datos.entries()]);
  }

  function hayCambios() {
    return inicial !== null && huella() !== inicial;
  }

  function preguntarAntesDeCerrar() {
    if (preguntando || !hayCambios()) return true;   // nada que perder: se cierra
    preguntando = true;

    const pie = forma.closest('.dialogo').querySelector('footer');
    const original = [...pie.childNodes];

    pie.replaceChildren(
      n('div', { clase: 'salir-sin-guardar' }, [
        n('span', { texto: 'Tienes cambios sin guardar. ¿Descartarlos?' }),
        n('div', { estilo: 'display:flex;gap:8px' }, [
          n('button', {
            clase: 'boton', type: 'button', texto: 'Seguir editando',
            onClick: () => {
              preguntando = false;
              pie.replaceChildren(...original);
              const primero = forma.querySelector('input, select, textarea');
              if (primero) primero.focus();
            },
          }),
          n('button', {
            clase: 'boton peligro', type: 'button', texto: 'Descartar y salir',
            onClick: () => cerrarDialogo({ forzar: true }),
          }),
        ]),
      ]),
    );
    const seguir = pie.querySelector('button');
    if (seguir) seguir.focus();
    return false;   // de momento no se cierra
  }

  forma.addEventListener('submit', async e => {
    e.preventDefault();
    vaciar(aviso);
    guardar.disabled = true;
    guardar.textContent = 'Guardando…';
    try {
      await alGuardar(datosDeForma(forma), forma);
      guardado = true;
      cerrarDialogo({ forzar: true });   // se guardó: no hay nada que confirmar
    } catch (error) {
      aviso.appendChild(bloqueError(error));
      aviso.scrollIntoView({ block: 'nearest' });
    } finally {
      guardar.disabled = false;
      guardar.textContent = etiquetaGuardar;
    }
  });

  guardar.addEventListener('click', () => forma.requestSubmit());
  dialogo({
    titulo, contenido: forma, ancho,
    acciones: [cancelar, guardar],
    alIntentarCerrar: preguntarAntesDeCerrar,
    alCerrar: () => { if (!guardado && alCerrar) alCerrar(); },
  });
  /* La huella se toma después de montar el diálogo, cuando los campos ya tienen sus valores
     iniciales: tomarla antes marcaría como «cambiado» todo lo que el formulario trae puesto. */
  inicial = huella();
  return forma;
}

export function bloqueError(error) {
  const crudos = (error && error.detalles) || [];
  const detalles = crudos.map(traducirDetalleError).filter(Boolean);
  /* Un error sin texto es un 500 o una respuesta que no se pudo leer. Decir sólo «no se pudo
     completar» deja a quien lo sufre y a quien lo arregla sin nada: al menos va el código de
     respuesta, que es lo que permite buscarlo en el registro del servidor. */
  const mensaje = (error && error.message)
    || (error && error.codigo
        ? `El servidor respondió ${error.codigo} sin explicación. Búscalo en el registro `
          + 'del sistema por la hora.'
        : 'No se pudo completar la operación.');

  // Si el servidor ya dice qué falló, eso es lo que importa: el título genérico
  // («no cumple la política») pasa a ser encabezado y la lista, el contenido.
  if (detalles.length) {
    const generico = /política de seguridad|revisa los datos/i.test(mensaje);
    return n('div', { clase: 'aviso-forma error' }, [
      n('div', { texto: generico ? 'Corrige lo siguiente:' : mensaje }),
      n('ul', {}, detalles.map(d => n('li', { texto: d }))),
    ]);
  }
  return n('div', { clase: 'aviso-forma error' }, [
    n('div', { texto: mensaje }),
  ]);
}

function traducirDetalleError(detalle) {
  if (!detalle) return '';
  const texto = String(detalle);
  const mapa = [
    [/clave_nueva:\s*String should have at least (\d+) characters/i,
     (_, n) => `Contraseña nueva: debe tener al menos ${n} caracteres.`],
    [/clave_actual:\s*String should have at least (\d+) characters/i,
     (_, n) => `Contraseña actual: debe tener al menos ${n} caracteres.`],
    [/clave_nueva:\s*String should have at most (\d+) characters/i,
     (_, n) => `Contraseña nueva: no puede superar ${n} caracteres.`],
    [/^clave_nueva:\s*/i, 'Contraseña nueva: '],
    [/^clave_actual:\s*/i, 'Contraseña actual: '],
    [/^clave:\s*/i, 'Contraseña: '],
  ];
  for (const [patron, reemplazo] of mapa) {
    if (typeof reemplazo === 'function') {
      const m = texto.match(patron);
      if (m) return reemplazo(...m);
    } else if (patron.test(texto)) {
      return texto.replace(patron, reemplazo);
    }
  }
  return texto;
}

/* Checklist de la política de contraseñas. Se actualiza al escribir. */
export function panelRequisitosClave(control, { minimo = 10, usuario = '' } = {}) {
  const input = control._entrada || control;
  const lista = n('ul', { clase: 'requisitos-clave' });
  const caja = n('div', { clase: 'requisitos-clave-caja' }, [
    n('div', { clase: 'rotulo', texto: 'La nueva contraseña debe cumplir:' }),
    lista,
  ]);

  const reglas = [
    { texto: `Al menos ${minimo} caracteres`, ok: c => c.length >= minimo },
    { texto: 'Una letra mayúscula', ok: c => /[A-ZÁÉÍÓÚÑ]/.test(c) },
    { texto: 'Una letra minúscula', ok: c => /[a-záéíóúñ]/.test(c) },
    { texto: 'Un número', ok: c => /\d/.test(c) },
    { texto: 'Un carácter especial', ok: c => /[^\w\s]/.test(c) },
    { texto: 'Sin tres caracteres iguales seguidos', ok: c => !/(.)\1{2,}/.test(c) },
  ];
  if (usuario && usuario.length >= 4) {
    const plano = usuario.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
    reglas.push({
      texto: 'Sin tu nombre de usuario',
      ok: c => !c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().includes(plano),
    });
  }

  function refrescar() {
    const valor = input.value || '';
    vaciar(lista);
    for (const regla of reglas) {
      const cumple = valor.length > 0 && regla.ok(valor);
      const pendiente = valor.length === 0;
      lista.appendChild(n('li', {
        clase: cumple ? 'ok' : (pendiente ? '' : 'falla'),
      }, [
        n('span', { clase: 'marca', 'aria-hidden': 'true' }),
        n('span', { texto: regla.texto }),
      ]));
    }
  }

  input.addEventListener('input', refrescar);
  refrescar();
  return caja;
}

export function fallasDeClave(clave, { minimo = 10, usuario = '' } = {}) {
  /* Espejo en el cliente de app.core.security.validar_politica, para rechazar
     antes de ir al servidor y mostrar el mismo detalle. */
  const fallas = [];
  if (!clave || clave.length < minimo) fallas.push(`Debe tener al menos ${minimo} caracteres.`);
  if (!/[A-ZÁÉÍÓÚÑ]/.test(clave || '')) fallas.push('Debe incluir al menos una letra mayúscula.');
  if (!/[a-záéíóúñ]/.test(clave || '')) fallas.push('Debe incluir al menos una letra minúscula.');
  if (!/\d/.test(clave || '')) fallas.push('Debe incluir al menos un número.');
  if (!/[^\w\s]/.test(clave || '')) fallas.push('Debe incluir al menos un carácter especial.');
  if (/(.)\1{2,}/.test(clave || '')) {
    fallas.push('No debe repetir el mismo carácter tres o más veces seguidas.');
  }
  if (usuario && usuario.length >= 4) {
    const plano = (clave || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
    const nombre = usuario.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
    if (plano.includes(nombre)) fallas.push('No debe contener el nombre de usuario.');
  }
  return fallas;
}

export async function confirmar({
  titulo, mensaje, etiqueta = 'Confirmar', peligro = false, soloAviso = false,
}) {
  return new Promise(resolver => {
    const si = n('button', {
      clase: 'boton ' + (soloAviso ? 'principal' : (peligro ? 'peligro' : 'principal')),
      texto: etiqueta,
      onClick: () => { cerrarDialogo(); resolver(true); },
    });
    /* El mensaje puede traer varios párrafos separados por línea en blanco. Se arman como
       nodos con textContent, nunca como marcado. */
    const cuerpo = n('div', {}, String(mensaje || '').split('\n\n').map(
      (parrafo, indice) => n('p', {
        texto: parrafo, estilo: indice === 0 ? 'margin:0' : 'margin:10px 0 0',
      }),
    ));
    dialogo({
      titulo,
      contenido: cuerpo,
      /* Un aviso no ofrece «Cancelar»: no hay nada que cancelar, solo algo que leer. */
      acciones: soloAviso ? [si] : [
        n('button', {
          clase: 'boton', texto: 'Cancelar',
          onClick: () => { cerrarDialogo(); resolver(false); },
        }), si,
      ],
    });
  });
}

/* ── Avisos flotantes ───────────────────────────────────────────────────── */

export function nota(mensaje, tono = 'hecho', segundos = 5) {
  const pila = document.getElementById('pila-notas');
  const nodo = n('div', { clase: 'nota ' + tono, texto: mensaje });
  pila.appendChild(nodo);
  setTimeout(() => nodo.remove(), segundos * 1000);
}

export function notaError(error) {
  const detalle = error && error.detalles && error.detalles.length ? ' ' + error.detalles[0] : '';
  /* Un error sin texto es casi siempre un 500: el servidor murió antes de poder explicarse.
     «No se pudo completar la operación» no le sirve a nadie —ni a quien lo sufre ni a quien
     tiene que arreglarlo—, así que al menos se dice el código y dónde mirar. */
  const base = (error && error.message)
    || (error && error.codigo
        ? `El servidor respondió ${error.codigo} sin explicación. Revisa el registro del `
          + 'sistema: suele ser una dependencia que falta tras actualizar.'
        : 'No se pudo completar la operación.');
  nota(base + detalle, 'falla', 8);
}

/* ── Pestañas ───────────────────────────────────────────────────────────── */

/* solapas: [{clave, titulo, dibujar: () => nodo}] */
export function pestanas(solapas, inicial) {
  const cuerpo = n('div');
  const barra = n('div', { clase: 'pestanas' });
  let actual = inicial || solapas[0].clave;

  function pintar() {
    [...barra.children].forEach(b =>
      b.classList.toggle('activa', b.dataset.clave === actual));
    vaciar(cuerpo);
    const solapa = solapas.find(s => s.clave === actual);
    const resultado = solapa.dibujar();
    if (resultado instanceof Promise) {
      cuerpo.appendChild(cargando());
      resultado.then(nodo => { vaciar(cuerpo); if (nodo) cuerpo.appendChild(nodo); });
    } else if (resultado) {
      cuerpo.appendChild(resultado);
    }
  }

  solapas.forEach(s => barra.appendChild(n('button', {
    datos: { clave: s.clave }, texto: s.titulo,
    onClick: () => { actual = s.clave; pintar(); },
  })));

  pintar();
  return n('div', {}, [barra, cuerpo]);
}

/* ── Barras de reparto ──────────────────────────────────────────────────── */

export function reparto(mapa, opciones = {}) {
  const entradas = Object.entries(mapa || {}).filter(([, v]) => v > 0);
  if (!entradas.length) return n('p', { clase: 'ayuda', texto: 'Sin datos para mostrar.' });
  const total = entradas.reduce((s, [, v]) => s + v, 0);
  const orden = opciones.orden || [];
  entradas.sort((a, b) => {
    const ia = orden.indexOf(a[0]), ib = orden.indexOf(b[0]);
    if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    return b[1] - a[1];
  });
  return n('div', { clase: 'reparto' }, entradas.map(([etiqueta, valor]) =>
    n('div', { clase: 'linea' }, [
      n('div', { texto: etiqueta, estilo: 'font-size:12.5px' }),
      n('div', { clase: 'barra' }, [
        n('span', {
          clase: llave(etiqueta),
          estilo: `width:${Math.max(2, (valor / total) * 100)}%`,
        }),
      ]),
      n('div', { clase: 'total cifra', texto: entero(valor) }),
    ])));
}

export function progreso(avance, tono) {
  return n('div', { clase: 'progreso ' + (tono || '') }, [
    n('span', { estilo: `width:${Math.min(100, Math.max(0, Number(avance) || 0))}%` }),
  ]);
}


/* ── Campos de responsable, eligiendo entre las cuentas del sistema ─────────
   El responsable de una gestión debería ser alguien que pueda entrar y atenderla, así que se
   elige de una lista en lugar de teclearse. Pero se admite escribirlo: hay responsables sin
   cuenta —un proveedor, un área que no usa el sistema— y obligar a tener cuenta empujaría a no
   registrar la gestión.

   Al elegir una cuenta, el nombre y el correo se rellenan desde ella y quedan de solo lectura:
   así el recordatorio deja de depender de un correo tecleado, que es donde un dedazo hacía que
   el aviso no llegara a nadie sin ningún error.

   Los campos siguen llamándose «responsable» y «correo_responsable», así que los formularios que
   ya existían no cambian su forma de leerlos. */

let cuentasEnMemoria = null;

export async function cuentasAsignables() {
  /* Se piden una vez por sesión: la lista cambia poco y cada formulario la necesitaría. */
  if (cuentasEnMemoria) return cuentasEnMemoria;
  try {
    const r = await fetch('/api/asignaciones/asignables', { credentials: 'same-origin' });
    cuentasEnMemoria = r.ok ? (await r.json()).usuarios : [];
  } catch {
    cuentasEnMemoria = [];
  }
  return cuentasEnMemoria;
}

export function camposResponsable(actual = {}, usuarios = [], opciones = {}) {
  /* `conCuenta` decide si además del nombre y el correo se envía el vínculo con la cuenta.

     No todas las entidades lo admiten: el indicador guarda su responsable como texto, y
     mandarle «responsable_id» hacía que su formulario respondiera «Extra inputs are not
     permitted» y no se pudiera modificar. Antes esto no se podía expresar, así que el ayudante
     mandaba el campo a todo el mundo.

     Por omisión va activado, que es lo correcto para riesgos, controles, planes y procesos. */
  const conCuenta = opciones.conCuenta !== false;
  /* Si no se reciben las cuentas, se piden y se rellenan cuando lleguen. Así ningún diálogo
     necesita volverse asíncrono para usar este ayudante: el campo aparece de inmediato con el
     valor que ya tenía y el selector se completa un instante después. */
  const diferido = !usuarios.length;
  const nombre = actual.responsable || '';
  const correo = actual.correo_responsable || '';

  /* Además del nombre y el correo, se guarda A QUÉ CUENTA corresponde.
     Copiar solo el texto dejaba el dato congelado: si esa persona cambia de correo, el aviso
     seguiría yendo al viejo. Con el vínculo, el sistema lee el correo de la cuenta en cada
     envío y no hay que volver a ningún formulario. */
  const campoCuenta = conCuenta
    ? n('input', { type: 'hidden', name: 'responsable_id',
                   value: actual.responsable_id || '' })
    : null;

  const entradaNombre = entrada('responsable', { valor: nombre, maximo: 160 });
  const entradaCorreo = entrada('correo_responsable', {
    tipo: 'email', valor: correo, maximo: 160 });

  /* Si el nombre guardado coincide con una cuenta, se preselecciona: al editar una gestión que ya
     estaba vinculada no debería parecer que el responsable es «otra persona». */
  const coincide = actual.responsable_id
    ? usuarios.find(u => String(u.id) === String(actual.responsable_id))
    : usuarios.find(u => u.nombre.trim().toLowerCase() === nombre.trim().toLowerCase());

  const selector = lista('responsable_cuenta',
    usuarios.map(u => ({
      valor: String(u.id),
      texto: u.nombre + (u.sin_correo ? '  (sin correo registrado)' : ''),
    })),
    coincide ? String(coincide.id) : '',
    { vacio: 'Otra persona — la escribo a mano' });

  function aplicar() {
    const elegida = usuarios.find(u => String(u.id) === selector.value);
    if (campoCuenta) campoCuenta.value = elegida ? String(elegida.id) : '';
    if (elegida) {
      entradaNombre.value = elegida.nombre;
      entradaCorreo.value = elegida.correo || '';
      entradaNombre.readOnly = true;
      entradaCorreo.readOnly = true;
      entradaNombre.classList.add('heredado');
      entradaCorreo.classList.add('heredado');
    } else {
      entradaNombre.readOnly = false;
      entradaCorreo.readOnly = false;
      entradaNombre.classList.remove('heredado');
      entradaCorreo.classList.remove('heredado');
    }
  }
  /* El selector es un control de la interfaz, no un dato del formulario: la API recibe
     «responsable» y «correo_responsable», no la cuenta elegida. Sin quitarle el nombre viaja en
     el envío y el servidor lo rechaza como campo desconocido. */
  selector.removeAttribute('name');
  selector.addEventListener('change', aplicar);
  aplicar();

  if (diferido) {
    cuentasAsignables().then(lista_ => {
      if (!lista_.length) return;
      usuarios = lista_;
      for (const u of lista_) {
        selector.appendChild(n('option', {
          value: String(u.id),
          texto: u.nombre + (u.sin_correo ? '  (sin correo registrado)' : ''),
        }));
      }
      const yaCoincide = lista_.find(
        u => u.nombre.trim().toLowerCase() === (entradaNombre.value || '').trim().toLowerCase());
      if (yaCoincide) {
        selector.value = String(yaCoincide.id);
        aplicar();
      }
    });
  }

  return n('div', {}, [
    campo('Responsable', selector,
          usuarios.length
            ? 'Elige una cuenta del sistema para que esa persona vea la gestión en sus '
              + 'pendientes y reciba los recordatorios.'
            : 'Todavía no hay cuentas registradas: escribe el nombre a mano.'),
    n('div', { clase: 'fila c2' }, [
      campo('Nombre del responsable', entradaNombre,
            'Se rellena desde la cuenta elegida. Solo se escribe si es otra persona.'),
      campo('Correo del responsable', entradaCorreo,
            'Sale de la cuenta elegida, así que no depende de un correo tecleado.'),
    ]),
    campoCuenta,
  ]);
}
