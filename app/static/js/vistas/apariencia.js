/* Personalización de la apariencia.

   Dos decisiones de diseño de esta pantalla:

   *Lo que no se toca no se guarda.* Los selectores arrancan mostrando el color de fábrica
   como referencia, pero solo se envía lo que el usuario cambió de verdad. Así «restablecer»
   es borrar y no reescribir, y la apariencia actual queda intacta mientras nadie la altere.

   *La vista previa es en vivo y sobre la propia pantalla.* Se aplican las variables al
   documento mientras se ajusta, de modo que se ve el efecto real en los botones, las tarjetas
   y los chips reales, no en una maqueta que podría no corresponder. Al cerrar sin guardar,
   se revierte. */

import { api, puede } from '../api.js';
import {
  campo, cargando, chip, confirmar, cuadro, entrada, lista, n, nota, notaError, tarjeta,
} from '../ui.js';

/* Valores de fábrica, para mostrarlos como punto de partida en los selectores. Están acá y
   no se leen de la hoja de estilos porque getComputedStyle devolvería el valor ya
   personalizado, y entonces «volver al de fábrica» dejaría de funcionar. */
const DE_FABRICA = {
  acento: '#ff5999',
  acento_presionado: '#f5478d',
  texto_acento: '#0b0b0d',
  menu: '#17171b',
  lienzo: '#f7f7f8',
  informativo: '#dcefff',
  estado_bajo: '#046b55',
  estado_moderado: '#8a5a00',
  estado_alto: '#c21f42',
  estado_muy_alto: '#8e0f2c',
};

export async function panelApariencia() {
  const datos = await api.obtener('/api/apariencia');
  const puedeEditar = puede('config:administrar');

  // Lo que el usuario va cambiando en esta sesión de edición
  const propuesta = {
    colores: { ...datos.colores },
    tipografias: { ...datos.tipografias },
    texto: { ...datos.texto },
  };
  const aplicadas = new Set();

  const avisos = n('div', { estilo: 'margin-top:14px' });

  /* ── Vista previa en vivo sobre el documento real ───────────────────────── */

  function aplicar() {
    const raiz = document.documentElement;
    for (const color of datos.catalogo.colores) {
      const valor = propuesta.colores[color.clave];
      if (valor) {
        raiz.style.setProperty(color.variable, valor);
        aplicadas.add(color.variable);
      } else if (aplicadas.has(color.variable)) {
        raiz.style.removeProperty(color.variable);
        aplicadas.delete(color.variable);
      }
    }
    for (const tipo of datos.catalogo.tipografias) {
      const valor = propuesta.tipografias[tipo.clave];
      if (valor) {
        raiz.style.setProperty(tipo.variable, valor);
        aplicadas.add(tipo.variable);
      } else if (aplicadas.has(tipo.variable)) {
        raiz.style.removeProperty(tipo.variable);
        aplicadas.delete(tipo.variable);
      }
    }
    revisarContraste();
  }

  function revertirPrevia() {
    const raiz = document.documentElement;
    aplicadas.forEach(variable => raiz.style.removeProperty(variable));
    aplicadas.clear();
  }

  let pendiente = null;
  async function revisarContraste() {
    clearTimeout(pendiente);
    pendiente = setTimeout(async () => {
      try {
        const r = await api.crear('/api/apariencia/previsualizar', propuesta);
        avisos.replaceChildren(
          r.problemas.length
            ? n('div', { clase: 'aviso-forma error' }, [
                n('div', { estilo: 'font-weight:600', texto: 'Valores no admitidos' }),
                n('ul', { estilo: 'margin:6px 0 0;padding-left:18px' },
                  r.problemas.map(x => n('li', { texto: x }))),
              ])
            : null,
          r.advertencias.length
            ? n('div', { clase: 'aviso-forma alerta' }, [
                n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                           texto: 'Revisa la legibilidad' }),
                n('ul', { estilo: 'margin:0;padding-left:18px' },
                  r.advertencias.map(x => n('li', { texto: x.mensaje }))),
                n('div', { estilo: 'margin-top:6px;font-size:12px',
                           texto: 'No se bloquea nada: la identidad la decides tú. Pero un '
                                + 'contraste bajo hace que el texto cueste leerse en jornadas '
                                + 'largas.' }),
              ])
            : n('div', { clase: 'aviso-forma dato',
                         texto: 'El contraste de la combinación actual es adecuado en todas '
                              + 'las combinaciones que se revisan.' }),
        );
      } catch { /* la revisión es orientativa: si falla, no interrumpe la edición */ }
    }, 350);
  }

  /* ── Selector de un color ───────────────────────────────────────────────── */

  function filaColor(color) {
    const inicial = propuesta.colores[color.clave] || DE_FABRICA[color.clave] || '#000000';
    const selector = n('input', { type: 'color', value: inicial, clase: 'selector-color' });
    const texto = n('input', {
      type: 'text', value: inicial, clase: 'cifra', estilo: 'width:96px',
      spellcheck: 'false',
    });
    const marca = n('span', { clase: 'sub' });

    function marcar() {
      const cambiado = Boolean(propuesta.colores[color.clave]);
      marca.textContent = cambiado ? 'modificado' : 'de fábrica';
      marca.style.color = cambiado ? 'var(--tinta)' : 'var(--niebla)';
      volver.disabled = !cambiado;
    }

    function establecer(valor) {
      if (!/^#[0-9a-fA-F]{6}$/.test(valor)) return;
      propuesta.colores[color.clave] = valor.toLowerCase();
      selector.value = valor;
      texto.value = valor;
      marcar();
      aplicar();
    }

    selector.addEventListener('input', () => establecer(selector.value));
    texto.addEventListener('change', () => establecer(texto.value.trim()));

    const volver = n('button', {
      clase: 'boton menudo', type: 'button', texto: 'De fábrica',
      title: `Volver al valor original: ${DE_FABRICA[color.clave]}`,
      onClick: () => {
        delete propuesta.colores[color.clave];
        selector.value = DE_FABRICA[color.clave];
        texto.value = DE_FABRICA[color.clave];
        marcar();
        aplicar();
      },
    });
    marcar();

    return n('div', { clase: 'fila-apariencia' }, [
      n('div', {}, [
        n('div', { estilo: 'font-weight:600;font-size:13px', texto: color.nombre }),
        n('span', { clase: 'sub', texto: color.descripcion }),
        marca,
      ]),
      n('div', { estilo: 'display:flex;gap:7px;align-items:center;flex-wrap:wrap' }, [
        selector, texto, volver,
      ]),
    ]);
  }

  /* ── Selector de una tipografía ─────────────────────────────────────────── */

  function filaTipografia(tipo) {
    const familias = datos.catalogo.familias.filter(f =>
      tipo.clave === 'cifra' ? f.tipo === 'mono' : f.tipo !== 'mono');
    const opciones = familias.map(f => ({ valor: f.valor, texto: f.nombre }));
    const selector = lista(tipo.clave, opciones, propuesta.tipografias[tipo.clave] || '',
                           { vacio: 'La de fábrica' });
    const muestra = n('div', {
      estilo: 'margin-top:6px;font-size:14px',
      texto: tipo.clave === 'cifra'
        ? 'S/ 1 284 500.00 · R-OPE-001 · 240'
        : 'Riesgo residual sobre el inherente, con solidez de controles',
    });

    function refrescar() {
      const valor = selector.value;
      if (valor) propuesta.tipografias[tipo.clave] = valor;
      else delete propuesta.tipografias[tipo.clave];
      muestra.style.fontFamily = valor || '';
      aplicar();
    }
    selector.addEventListener('change', refrescar);
    muestra.style.fontFamily = selector.value || '';

    return n('div', { clase: 'fila-apariencia' }, [
      n('div', {}, [
        n('div', { estilo: 'font-weight:600;font-size:13px', texto: tipo.nombre }),
        n('span', { clase: 'sub', texto: tipo.descripcion }),
        muestra,
      ]),
      selector,
    ]);
  }

  /* ── Logotipo ───────────────────────────────────────────────────────────── */

  function bloqueLogo() {
    const estado = n('div', { clase: 'ayuda' });
    const vista = n('div', {
      estilo: 'padding:12px;background:var(--tinta);border-radius:var(--radio);'
            + 'display:inline-flex;align-items:center;min-height:52px',
    });

    function refrescar() {
      if (datos.logo.presente) {
        vista.replaceChildren(n('img', {
          src: `/api/apariencia/logo?v=${Date.now()}`,
          estilo: 'height:26px;max-width:180px;object-fit:contain',
          alt: 'Logotipo cargado',
        }));
        estado.textContent = `Cargado · ${datos.logo.formato.toUpperCase()} · `
                           + `${(datos.logo.tamano_bytes / 1024).toFixed(0)} KB`;
      } else {
        vista.replaceChildren(n('span', {
          estilo: 'color:var(--amarillo);font-weight:700;letter-spacing:.26em;font-size:17px',
          texto: 'SGR',
        }));
        estado.textContent = 'Sin logotipo: el membrete muestra la sigla.';
      }
      quitar.disabled = !datos.logo.presente;
    }

    const archivo = n('input', {
      type: 'file', accept: datos.catalogo.formatos_logo.join(','), estilo: 'display:none',
      onChange: async () => {
        if (!archivo.files.length) return;
        const cuerpo = new FormData();
        cuerpo.append('archivo', archivo.files[0]);
        try {
          const respuesta = await fetch('/api/apariencia/logo', {
            method: 'POST', body: cuerpo, credentials: 'same-origin',
          });
          const cuerpoRespuesta = await respuesta.json().catch(() => null);
          if (!respuesta.ok) {
            const error = cuerpoRespuesta && cuerpoRespuesta.error;
            notaError(typeof error === 'string' ? error
              : (error && error.error) || 'No se pudo cargar el logotipo.');
            return;
          }
          datos.logo = { presente: true, formato: cuerpoRespuesta.formato,
                         tamano_bytes: cuerpoRespuesta.tamano_bytes };
          refrescar();
          nota('Logotipo cargado. Recarga la pantalla para verlo en el membrete.', 'hecho', 9);
        } catch {
          notaError('No se pudo enviar el archivo.');
        }
      },
    });

    const quitar = n('button', {
      clase: 'boton menudo peligro', type: 'button', texto: 'Quitar',
      onClick: async () => {
        await api.borrar('/api/apariencia/logo');
        datos.logo = { presente: false };
        refrescar();
        nota('Logotipo retirado. Recarga la pantalla.');
      },
    });

    refrescar();

    return n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'Se muestra en el membrete, sobre el fondo oscuro. Conviene un archivo '
                    + 'con fondo transparente y proporción horizontal: se ajusta a 26 píxeles '
                    + 'de alto.' }),
      n('div', { estilo: 'display:flex;gap:14px;align-items:center;flex-wrap:wrap' }, [
        vista,
        n('div', { estilo: 'display:flex;gap:7px;flex-wrap:wrap;align-items:center' }, [
          puedeEditar ? n('button', {
            clase: 'boton', type: 'button', texto: 'Elegir archivo',
            onClick: () => archivo.click(),
          }) : null,
          puedeEditar ? quitar : null,
          archivo,
        ]),
      ]),
      estado,
      n('p', { clase: 'ayuda', estilo: 'margin-top:8px',
               texto: `Formatos: ${datos.catalogo.formatos_logo.join(', ')}. Hasta `
                    + `${datos.catalogo.max_logo_kb} KB.` }),
      n('ul', { clase: 'ayuda', estilo: 'margin:4px 0 0;padding-left:18px' }, [
        n('li', { texto: 'No se admite SVG. Un SVG puede contener código ejecutable, y este '
                       + 'archivo se muestra en todas las pantallas y se sirve sin sesión.' }),
        n('li', { texto: 'No se admite JPG porque no tiene transparencia: sobre el membrete '
                       + 'oscuro aparecería dentro de un rectángulo blanco.' }),
      ]),
    ]);
  }

  /* ── Textos del membrete ────────────────────────────────────────────────── */

  function bloqueTextos() {
    const sigla = entrada('sigla', {
      valor: propuesta.texto.sigla || '', pista: 'SGR', maximo: 10,
    });
    const sufijo = entrada('sufijo', {
      valor: propuesta.texto.sufijo || '', pista: 'B89', maximo: 24,
    });
    sigla.addEventListener('input', () => {
      if (sigla.value.trim()) propuesta.texto.sigla = sigla.value.trim();
      else delete propuesta.texto.sigla;
    });
    sufijo.addEventListener('input', () => {
      if (sufijo.value.trim()) propuesta.texto.sufijo = sufijo.value.trim();
      else delete propuesta.texto.sufijo;
    });
    return n('div', { clase: 'fila c2' }, [
      campo('Sigla', sigla, 'Se muestra en el acento, a la izquierda del membrete. '
                          + 'Vacío deja la actual.'),
      campo('Sufijo', sufijo, 'El texto que la acompaña. Vacío deja el actual.'),
    ]);
  }

  /* ── Armado de la pantalla ──────────────────────────────────────────────── */

  const cromado = datos.catalogo.colores.filter(c => c.grupo === 'cromado');
  const estado = datos.catalogo.colores.filter(c => c.grupo === 'estado');

  const acciones = puedeEditar
    ? n('div', { estilo: 'display:flex;gap:8px;flex-wrap:wrap' }, [
        n('button', {
          clase: 'boton principal', texto: 'Guardar apariencia',
          onClick: async () => {
            try {
              const r = await api.poner('/api/apariencia', propuesta);
              nota(r.mensaje, 'hecho', 9);
              setTimeout(() => location.reload(), 1200);
            } catch (error) { notaError(error); }
          },
        }),
        n('button', {
          clase: 'boton', texto: 'Descartar cambios',
          onClick: () => { revertirPrevia(); location.reload(); },
        }),
        n('button', {
          clase: 'boton peligro', texto: 'Volver a la apariencia de fábrica',
          onClick: async () => {
            if (!await confirmar({
              titulo: 'Restablecer la apariencia',
              mensaje: 'Se borran todos los colores, tipografías y el logotipo que hayas '
                     + 'cargado. El sistema vuelve a verse como salió de fábrica.',
              etiqueta: 'Restablecer', peligro: true,
            })) return;
            await api.crear('/api/apariencia/restablecer', {});
            revertirPrevia();
            location.reload();
          },
        }),
      ])
    : null;

  aplicar();

  return n('div', {}, [
    n('div', { clase: 'aviso-forma dato' }, [
      n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                 texto: 'Nada cambia hasta que tú lo cambies' }),
      n('div', { texto: 'Esta pantalla no reescribe la apariencia del sistema: solo añade '
                      + 'encima los valores que modifiques. Lo que dejes en «de fábrica» '
                      + 'conserva exactamente el aspecto actual, y «Volver a la apariencia de '
                      + 'fábrica» borra la personalización en lugar de reescribirla.' }),
      n('div', { estilo: 'margin-top:6px',
                 texto: 'Los cambios se ven de inmediato en esta misma pantalla, sobre los '
                      + 'botones y las tarjetas reales. Si sales sin guardar, se descartan.' }),
    ]),

    !puedeEditar
      ? n('p', { clase: 'aviso-forma alerta',
                 texto: 'Tu perfil puede ver esta pantalla pero no guardar cambios.' })
      : null,

    tarjeta('Logotipo', bloqueLogo()),

    tarjeta('Colores del cromado', n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'El acento es el color de lo accionable: botones principales, sección '
                    + 'activa del menú, pestaña activa y anillo de foco. Se usa siempre como '
                    + 'relleno sólido con el color del texto encima, así que el contraste '
                    + 'entre esos dos decide si los botones se leen.' }),
      n('div', { clase: 'apariencia' }, cromado.map(filaColor)),
    ])),

    tarjeta('Tipografías', n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'Se eligen entre las familias ya instaladas en Windows y macOS: el '
                    + 'sistema debe funcionar sin conexión, así que no se descargan '
                    + 'tipografías.' }),
      n('div', { clase: 'apariencia' }, datos.catalogo.tipografias.map(filaTipografia)),
    ])),

    tarjeta('Textos del membrete', bloqueTextos()),

    tarjeta('Colores de criticidad', n('div', {}, [
      n('div', { clase: 'aviso-forma alerta' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Estos cuatro comunican significado, no estilo' }),
        n('div', { texto: 'El verde, el ámbar y el rojo son el lenguaje con que se leen la '
                        + 'criticidad y los semáforos, dentro y fuera del sistema. Puedes '
                        + 'cambiarlos, pero conviene que sigan leyéndose como lo que '
                        + 'significan: en una sesión de Comité, un «Muy alto» en color frío no '
                        + 'transmite lo mismo.' }),
      ]),
      n('div', { estilo: 'display:flex;gap:8px;flex-wrap:wrap;margin:12px 0' }, [
        chip('Bajo', 'bajo'), chip('Moderado', 'moderado'),
        chip('Alto', 'alto'), chip('Muy alto', 'muyalto'),
      ]),
      n('div', { clase: 'apariencia' }, estado.map(filaColor)),
    ])),

    avisos,

    acciones ? tarjeta(null, acciones) : null,

    n('p', { clase: 'ayuda',
             texto: datos.notas.join(' ') }),
  ]);
}
