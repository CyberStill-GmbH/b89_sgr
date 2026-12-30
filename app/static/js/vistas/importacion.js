/* Importación.

   La pantalla impone el orden correcto: descargar, llenar, **revisar**, y solo entonces
   cargar. El paso de revisión no se puede saltar desde la interfaz, porque es lo que evita
   una carga a medias; el botón de aplicar aparece únicamente cuando la revisión no encontró
   ningún error.

   La subida usa FormData sin fijar el encabezado de tipo de contenido: lo pone el navegador
   con su propia frontera de partes, y escribirlo a mano rompe el envío de archivos de forma
   difícil de diagnosticar. */

import { api, puede } from '../api.js';
import {
  cargando, cerrarDialogo, chip, cuadro, dialogo, entero, n, nota, tarjeta,
} from '../ui.js';

export async function panelImportacion() {
  const catalogo = await api.obtener('/api/importacion/catalogo');
  const puedeCargar = puede('catalogo:administrar');

  return n('div', {}, [
    n('div', { clase: 'aviso-forma dato' }, [
      n('div', { estilo: 'font-weight:600;margin-bottom:5px', texto: 'Cómo funciona' }),
      n('ol', { estilo: 'margin:0;padding-left:20px' },
        catalogo.como_funciona.map(x => n('li', { texto: x }))),
      n('div', { estilo: 'margin-top:8px', texto: catalogo.advertencia }),
    ]),

    tarjeta('Juego completo de plantillas', n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: `Un solo libro con las ${catalogo.plantillas.length} plantillas en el orden en `
                    + 'que hay que llenarlas. Es lo que conviene para una carga inicial: cada '
                    + 'hoja referencia códigos que definen las anteriores.' }),
      n('a', {
        clase: 'boton principal',
        href: '/api/importacion/plantillas.xlsx',
        texto: `Descargar las ${catalogo.plantillas.length} plantillas`,
      }),
    ])),

    tarjeta('Plantillas por separado', cuadro([
      { titulo: '#', clase: 'cifra centro', celda: p => String(p.orden) },
      { titulo: 'Qué se carga', celda: p => n('div', {}, [
          n('div', { estilo: 'font-weight:600', texto: p.nombre }),
          n('span', { clase: 'sub', texto: p.descripcion }),
        ]) },
      { titulo: 'Requiere antes', celda: p => p.requiere.length
          ? n('div', { estilo: 'display:flex;gap:4px;flex-wrap:wrap' },
              p.requiere.map(x => chip(x, 'marca')))
          : n('span', { clase: 'ayuda', texto: 'Nada' }) },
      { titulo: 'Columnas', clase: 'cifra centro', celda: p => entero(p.columnas) },
      { titulo: 'Obligatorias', celda: p => n('span', { clase: 'sub',
          texto: p.obligatorias.join(' · ') }) },
      { titulo: '', clase: 'derecha', celda: p => n('div', {
          estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
          n('a', {
            clase: 'boton menudo',
            href: `/api/importacion/plantilla/${p.clave}.xlsx`,
            texto: 'Plantilla',
          }),
          puedeCargar
            ? n('button', { clase: 'boton menudo principal', texto: 'Cargar archivo',
                            onClick: () => abrirCarga(p) })
            : null,
        ]) },
    ], catalogo.plantillas, {
      // Sin paginar: el orden de esta lista ES la instrucción de en qué secuencia cargar los
      // datos, y partirla en páginas escondió la última plantilla —la matriz de accesos— en
      // una segunda página donde nadie iba a buscarla.
      paginar: false,
    }), null, true),

    n('p', {
      clase: 'ayuda',
      texto: `Hasta ${entero(catalogo.limite_filas)} filas por archivo. Los valores calculados `
           + '—score, criticidad, solidez, pérdida neta, semáforo— no se importan: los deriva '
           + 'el sistema con la metodología vigente, igual que si se hubieran registrado a mano.',
    }),
  ]);
}

/* ── Carga de un archivo ────────────────────────────────────────────────── */

function abrirCarga(plantilla) {
  const zona = n('div');
  let archivoElegido = null;
  let revisionValida = false;

  const entrada = n('input', {
    type: 'file',
    accept: '.xlsx,.xlsm',
    estilo: 'display:none',
    onChange: () => {
      if (entrada.files.length) {
        archivoElegido = entrada.files[0];
        revisionValida = false;
        nombreArchivo.textContent = archivoElegido.name;
        botonRevisar.disabled = false;
        botonAplicar.disabled = true;
        zona.replaceChildren();
      }
    },
  });

  const nombreArchivo = n('span', { clase: 'ayuda', texto: 'Ningún archivo elegido.' });

  const botonElegir = n('button', {
    clase: 'boton', type: 'button', texto: 'Elegir archivo',
    onClick: () => entrada.click(),
  });

  const botonRevisar = n('button', {
    clase: 'boton principal', type: 'button', texto: 'Revisar el archivo', disabled: true,
    onClick: () => enviar('revisar'),
  });

  const botonAplicar = n('button', {
    clase: 'boton principal', type: 'button', texto: 'Confirmar la carga', disabled: true,
    onClick: () => enviar('aplicar'),
  });

  async function enviar(accion) {
    if (!archivoElegido) return;
    if (accion === 'aplicar' && !revisionValida) {
      nota('Revisa el archivo antes de cargarlo.', 'ojo');
      return;
    }

    const cuerpo = new FormData();
    cuerpo.append('archivo', archivoElegido);
    const boton = accion === 'revisar' ? botonRevisar : botonAplicar;
    const etiqueta = boton.textContent;
    boton.disabled = true;
    boton.textContent = accion === 'revisar' ? 'Revisando…' : 'Cargando…';
    zona.replaceChildren(cargando(accion === 'revisar'
      ? 'Leyendo el archivo y comprobando cada fila…'
      : 'Cargando los registros…'));

    try {
      /* Sin Content-Type: lo pone el navegador con su propia frontera de partes */
      const respuesta = await fetch(`/api/importacion/${plantilla.clave}/${accion}`, {
        method: 'POST', body: cuerpo, credentials: 'same-origin',
      });
      const datos = await respuesta.json().catch(() => null);

      if (!respuesta.ok) {
        zona.replaceChildren(bloqueRechazo(datos));
        revisionValida = false;
        botonAplicar.disabled = true;
        return;
      }

      if (accion === 'revisar') {
        revisionValida = datos.puede_aplicarse;
        botonAplicar.disabled = !revisionValida;
        zona.replaceChildren(bloqueRevision(datos));
      } else {
        revisionValida = false;
        botonAplicar.disabled = true;
        botonRevisar.disabled = true;
        nota(datos.mensaje, 'hecho', 9);
        zona.replaceChildren(bloqueCargado(datos));
      }
    } catch {
      zona.replaceChildren(n('div', {
        clase: 'aviso-forma error',
        texto: 'No se pudo enviar el archivo. Verifica que el servidor siga en ejecución.',
      }));
    } finally {
      boton.textContent = etiqueta;
      if (accion === 'revisar') boton.disabled = false;
    }
  }

  dialogo({
    titulo: `Cargar ${plantilla.nombre.toLowerCase()}`,
    ancho: true,
    contenido: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { texto: plantilla.descripcion }),
        plantilla.requiere.length
          ? n('div', { estilo: 'margin-top:5px',
                       texto: `Debe estar cargado antes: ${plantilla.requiere.join(', ')}.` })
          : null,
        plantilla.notas.length
          ? n('ul', { estilo: 'margin:6px 0 0;padding-left:18px' },
              plantilla.notas.map(x => n('li', { texto: x })))
          : null,
      ]),
      n('div', {
        estilo: 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:14px 0',
      }, [
        n('a', {
          clase: 'boton menudo',
          href: `/api/importacion/plantilla/${plantilla.clave}.xlsx`,
          texto: 'Descargar la plantilla',
        }),
        botonElegir, nombreArchivo, entrada,
      ]),
      n('div', { estilo: 'display:flex;gap:8px;flex-wrap:wrap' }, [
        botonRevisar, botonAplicar,
      ]),
      n('p', { clase: 'ayuda', estilo: 'margin-top:8px',
               texto: 'El botón de confirmar se habilita solo cuando la revisión no '
                    + 'encuentra ningún error. La carga es completa o no es.' }),
      zona,
    ]),
    acciones: [n('button', { clase: 'boton', onClick: cerrarDialogo, texto: 'Cerrar' })],
  });
}

/* ── Resultado de la revisión ───────────────────────────────────────────── */

function bloqueRevision(datos) {
  const conError = datos.detalle.filter(f => !f.valida);

  return n('div', { estilo: 'margin-top:16px' }, [
    n('div', { clase: 'rejilla c3', estilo: 'margin-bottom:14px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(datos.filas_leidas) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Filas leídas' }),
      ]),
      n('div', { clase: 'cifrero calma' }, [
        n('div', { clase: 'valor', texto: entero(datos.filas_validas) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Sin problemas' }),
      ]),
      n('div', { clase: 'cifrero' + (datos.filas_con_error ? ' alerta' : '') }, [
        n('div', { clase: 'valor', texto: entero(datos.filas_con_error) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Con problemas' }),
      ]),
    ]),

    datos.puede_aplicarse
      ? n('div', { clase: 'aviso-forma dato',
                   texto: `El archivo está listo: ${datos.filas_validas} fila(s) sin `
                        + 'problemas. Pulsa «Confirmar la carga» para registrarlas.' })
      : n('div', { clase: 'aviso-forma alerta',
                   texto: 'Corrige el archivo y vuelve a revisarlo. Mientras haya una fila '
                        + 'con problemas no se carga ninguna.' }),

    conError.length
      ? tarjeta('Filas que hay que corregir', cuadro([
          { titulo: 'Fila del Excel', clase: 'cifra centro', celda: f => String(f.fila) },
          { titulo: 'Contenido', celda: f => f.resumen || '—' },
          { titulo: 'Qué está mal', celda: f => n('ul', {
              estilo: 'margin:0;padding-left:18px' },
              f.problemas.map(x => n('li', { texto: x }))) },
        ], conError), null, true)
      : null,

    datos.filas_validas && !datos.puede_aplicarse
      ? n('p', { clase: 'ayuda',
                 texto: `Las ${datos.filas_validas} fila(s) correctas tampoco se cargarán: `
                      + 'una carga parcial dejaría la información a medias sin que quede '
                      + 'claro qué entró y qué no.' })
      : null,
  ]);
}

function bloqueCargado(datos) {
  return n('div', { estilo: 'margin-top:16px' }, [
    n('div', { clase: 'aviso-forma dato',
               texto: `${datos.mensaje} Cada registro quedó con su código asignado por el `
                    + 'sistema y sus valores derivados ya calculados.' }),
    tarjeta('Registros creados', cuadro([
      { titulo: 'Fila del Excel', clase: 'cifra centro', celda: f => String(f.fila) },
      { titulo: 'Código asignado', clase: 'codigo', celda: f => f.codigo || '—' },
      { titulo: 'Contenido', celda: f => f.resumen || '—' },
    ], datos.detalle), null, true),
  ]);
}

function bloqueRechazo(datos) {
  const error = datos && datos.error;
  const mensaje = typeof error === 'string' ? error
    : (error && error.error) || 'No se pudo procesar el archivo.';
  const detalles = (error && error.detalles) || (datos && datos.detalles) || [];

  return n('div', { clase: 'aviso-forma error', estilo: 'margin-top:16px' }, [
    n('div', { estilo: 'font-weight:600', texto: mensaje }),
    detalles.length
      ? n('ul', { estilo: 'margin:6px 0 0;padding-left:18px' },
          detalles.map(x => n('li', { texto: x })))
      : null,
  ]);
}
