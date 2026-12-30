/* Segundo factor de autenticación: la pantalla propia y el control administrativo.

   Dos criterios gobiernan estas pantallas.

   *Los códigos de recuperación se muestran una vez y se dice que es una vez.* Se guardan como
   hash, así que después nadie —ni un administrador— puede volver a leerlos. Una pantalla que
   los muestre sin advertirlo produce el caso que hay que evitar: alguien cierra la ventana, se
   queda sin teléfono un mes después, y no hay salida salvo pedir una revocación.

   *Revocar el factor de otra persona se presenta como lo que es.* Debilita el acceso de esa
   cuenta hasta que se vuelva a configurar, y es exactamente el movimiento que alguien haría
   para tomar una cuenta ajena. Por eso pide un motivo y avisa de que queda registrado. */

import { api, puede, sesion } from '../api.js';
import {
  bloqueError, campo, cargando, cerrarDialogo, chip, confirmar, cuadro, dialogo, dialogoForma,
  entrada, fecha, fechaHora, n, nota, notaError, tarjeta, vistaVacia,
} from '../ui.js';

/* ══════════════════════════════════════════════════════════════════════════
   MI SEGUNDO FACTOR
   ══════════════════════════════════════════════════════════════════════════ */

export async function panelMiSegundoFactor() {
  const estado = await api.obtener('/api/mfa/mi-estado');
  const zona = n('div');

  function pintar(datos) {
    zona.replaceChildren(datos.activo ? panelActivo(datos) : panelInactivo(datos));
  }

  /* ── Cuando ya está activo ─────────────────────────────────────────────── */

  function panelActivo(datos) {
    const pocos = datos.codigos_de_respaldo_disponibles <= 2;
    return n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px' }, [
          document.createTextNode('Verificación en dos pasos activa  '),
          chip('Activo', 'bajo'),
        ]),
        n('div', { texto: 'Al ingresar, el sistema te pide el código de tu aplicación '
                        + 'autenticadora después de la contraseña.' }),
      ]),
      n('div', { clase: 'fila c2', estilo: 'margin-top:14px' }, [
        n('div', {}, [
          n('div', { clase: 'rotulo', texto: 'Activado' }),
          n('div', { texto: fechaHora(datos.confirmado_en) }),
        ]),
        n('div', {}, [
          n('div', { clase: 'rotulo', texto: 'Último uso' }),
          n('div', { texto: datos.ultimo_uso ? fechaHora(datos.ultimo_uso) : 'Todavía ninguno' }),
        ]),
      ]),
      n('div', { clase: pocos ? 'aviso-forma alerta' : 'aviso-forma dato',
                 estilo: 'margin-top:14px' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: `Códigos de recuperación disponibles: `
                        + `${datos.codigos_de_respaldo_disponibles}` }),
        n('div', { texto: pocos
          ? 'Te quedan muy pocos. Si se agotan y pierdes el teléfono, necesitarás que un '
            + 'administrador revoque tu segundo factor. Conviene volver a configurarlo para '
            + 'generar códigos nuevos.'
          : 'Son tu salida si pierdes el teléfono. Cada uno sirve una sola vez.' }),
      ]),
      n('div', { estilo: 'display:flex;gap:8px;flex-wrap:wrap;margin-top:16px' }, [
        n('button', {
          clase: 'boton peligro', texto: 'Retirar la verificación en dos pasos',
          onClick: async () => {
            if (!await confirmar({
              titulo: 'Retirar la verificación en dos pasos',
              mensaje: 'Tu cuenta volverá a entrar solo con la contraseña.\n\n'
                     + 'Los códigos de recuperación actuales dejan de servir. Si vuelves a '
                     + 'activarla, tendrás que configurar la aplicación otra vez y se '
                     + 'generarán códigos nuevos.',
              etiqueta: 'Retirar', peligro: true,
            })) return;
            try {
              const r = await api.borrar('/api/mfa/mi-factor');
              nota(r.mensaje, 'hecho');
              pintar(await api.obtener('/api/mfa/mi-estado'));
            } catch (error) { notaError(error); }
          },
        }),
      ]),
    ]);
  }

  /* ── Cuando no está activo ─────────────────────────────────────────────── */

  function panelInactivo(datos) {
    return n('div', {}, [
      n('p', { estilo: 'margin:0 0 4px',
               texto: 'La verificación en dos pasos añade un código de seis dígitos a tu '
                    + 'contraseña. Aunque alguien la averigüe, no podría entrar sin tu '
                    + 'teléfono.' }),
      n('ul', { clase: 'ayuda', estilo: 'margin:8px 0 0;padding-left:18px' },
        (datos.como_funciona || []).map(x => n('li', { texto: x }))),
      datos.revocado_en
        ? n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:14px' }, [
            n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                       texto: 'Tu segundo factor fue retirado' }),
            n('div', { texto: `El ${fechaHora(datos.revocado_en)}`
                            + (datos.revocado_por ? `, por ${datos.revocado_por}` : '')
                            + (datos.motivo_revocacion
                                ? `. Motivo: ${datos.motivo_revocacion}` : '')
                            + '. Puedes configurarlo de nuevo cuando quieras.' }),
          ])
        : null,
      datos.pendiente_de_confirmar
        ? n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:14px' }, [
            n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                       texto: 'Quedó a medio configurar' }),
            n('div', { texto: 'Generaste un secreto pero no llegaste a confirmarlo, así que '
                            + 'todavía no se te pide al ingresar. Vuelve a empezar para '
                            + 'obtener un código nuevo.' }),
          ])
        : null,
      n('div', { estilo: 'margin-top:16px' }, [
        n('button', {
          clase: 'boton principal', texto: 'Activar la verificación en dos pasos',
          onClick: () => configurar(),
        }),
      ]),
    ]);
  }

  /* ── El flujo de configuración ─────────────────────────────────────────── */

  async function configurar() {
    let prep;
    try {
      prep = await api.crear('/api/mfa/preparar', {});
    } catch (error) {
      notaError(error);
      return;
    }

    const entradaCodigo = entrada('codigo', {
      requerido: true, maximo: 20, pista: '000000', autocomplete: 'one-time-code',
    });
    entradaCodigo.setAttribute('inputmode', 'numeric');
    entradaCodigo.classList.add('cifra');
    entradaCodigo.style.cssText = 'font-size:20px;letter-spacing:.22em;text-align:center';

    /* El QR se pide y se comprueba la respuesta, en lugar de colgar la dirección de un <img>
       y adivinar el motivo si falla. Con <img> el único aviso es el evento «error», que no
       distingue una dependencia ausente de un problema de red, y el mensaje que se muestra
       acaba siendo una suposición. Pidiéndolo con fetch se puede leer lo que dice el
       servidor. */
    const zonaQr = n('div', {
      estilo: 'width:206px;min-height:206px;display:flex;align-items:center;'
            + 'justify-content:center;background:var(--arena);border-radius:var(--radio)',
    }, [n('span', { clase: 'ayuda', texto: 'Generando el código…' })]);

    (async () => {
      const ruta = `/api/mfa/qr.svg?v=${Date.now()}`;
      try {
        /* Se pide primero con fetch solo para saber si funcionó y, si no, poder leer el motivo
           que da el servidor. En el caso bueno la imagen se cuelga de la MISMA dirección, no
           de un blob: la política de contenido admite «self» y no «blob:», así que una imagen
           construida con createObjectURL queda bloqueada por el navegador y aparece rota. Es
           una segunda petición al mismo endpoint, que en local no cuesta nada, y evita ampliar
           la política para todo el sistema por una sola pantalla. */
        const respuesta = await fetch(ruta, { credentials: 'same-origin' });
        if (respuesta.ok) {
          const imagen = n('img', {
            src: ruta,
            alt: 'Código QR para configurar la aplicación autenticadora',
            estilo: 'width:190px;height:190px;display:block;background:#fff;'
                  + 'border:1px solid var(--linea);border-radius:var(--radio);padding:8px',
          });
          zonaQr.replaceChildren(imagen);
          zonaQr.style.background = 'transparent';
          return;
        }
        const cuerpo = await respuesta.json().catch(() => null);
        const detalle = cuerpo && cuerpo.error;
        zonaQr.style.width = 'auto';
        zonaQr.style.background = 'transparent';
        zonaQr.replaceChildren(n('div', { clase: 'aviso-forma alerta' }, [
          n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                     texto: (detalle && detalle.error) || 'No se pudo generar el código QR.' }),
          n('ul', { estilo: 'margin:0;padding-left:18px' },
            ((detalle && detalle.detalles) || [
              'Puedes configurar la aplicación escribiendo la clave a mano: es exactamente '
              + 'equivalente a escanear el código.',
            ]).map(x => n('li', { texto: x }))),
        ]));
      } catch {
        zonaQr.style.background = 'transparent';
        zonaQr.replaceChildren(n('div', { clase: 'aviso-forma alerta',
          texto: 'No se pudo pedir el código QR al servidor. Configura la aplicación '
               + 'escribiendo la clave a mano.' }));
      }
    })();

    dialogoForma({
      titulo: 'Activar la verificación en dos pasos',
      etiquetaGuardar: 'Confirmar y activar',
      ancho: true,
      campos: n('div', {}, [
        n('ol', { estilo: 'margin:0 0 14px;padding-left:20px' },
          (prep.pasos || []).map(x => n('li', { texto: x, estilo: 'margin-bottom:4px' }))),

        n('div', { estilo: 'display:flex;gap:18px;flex-wrap:wrap;align-items:flex-start' }, [
          zonaQr,
          n('div', { estilo: 'flex:1;min-width:240px' }, [
            n('div', { clase: 'rotulo', texto: 'O escribe esta clave a mano' }),
            n('div', { clase: 'cifra',
                       estilo: 'font-size:14px;letter-spacing:.06em;word-break:break-all;'
                             + 'padding:9px 11px;background:var(--arena);'
                             + 'border-radius:var(--radio);margin-top:4px',
                       texto: prep.secreto_legible }),
            n('p', { clase: 'ayuda', estilo: 'margin-top:6px',
                     texto: `Tipo: basada en tiempo · ${prep.digitos} dígitos · cada `
                          + `${prep.periodo_segundos} segundos.` }),
          ]),
        ]),

        /* Los códigos de recuperación, con la advertencia antes de la lista y no después */
        n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:18px' }, [
          n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                     texto: 'Guarda estos códigos de recuperación ahora' }),
          n('div', { texto: prep.advertencia_codigos }),
        ]),
        n('div', { clase: 'cifra',
                   estilo: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));'
                         + 'gap:6px;margin-top:10px' },
          (prep.codigos_de_respaldo || []).map(c => n('div', {
            texto: c,
            estilo: 'padding:7px 9px;background:var(--arena);border-radius:var(--radio);'
                  + 'text-align:center;font-size:13px;letter-spacing:.04em',
          }))),
        n('button', {
          clase: 'boton menudo', type: 'button', texto: 'Copiar los códigos',
          estilo: 'margin-top:8px',
          onClick: async () => {
            try {
              await navigator.clipboard.writeText((prep.codigos_de_respaldo || []).join('\n'));
              nota('Códigos copiados. Guárdalos en un sitio seguro.', 'hecho');
            } catch {
              nota('Tu navegador no permitió copiar. Selecciónalos a mano.', 'alerta');
            }
          },
        }),

        n('hr', { estilo: 'margin:18px 0;border:none;border-top:1px solid var(--linea-sua)' }),
        campo('Código de la aplicación', entradaCodigo,
              'Escribe los seis dígitos que muestra la aplicación ahora mismo. Con esto se '
              + 'comprueba que quedó bien configurada.'),
      ]),
      alGuardar: async datos => {
        const r = await api.crear('/api/mfa/confirmar', { codigo: datos.codigo });
        nota(r.mensaje, 'hecho', 10);
        pintar(await api.obtener('/api/mfa/mi-estado'));
      },
    });
  }

  pintar(estado);
  return n('div', {}, [
    /* «Mi cuenta» es la única pantalla del sistema que no habla de riesgos sino de la
       persona que entra, así que es donde la marca puede aparecer sin competir con un dato
       que alguien necesita leer. En las pantallas de trabajo la ilustración distraería. */
    n('div', { clase: 'encabezado-vista con-mascota' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Mi cuenta' }),
        n('h1', { texto: 'Verificación en dos pasos' }),
        n('p', { clase: 'apunte',
                 texto: `Configuración del segundo factor de ${sesion.usuario
                   ? sesion.usuario.usuario : ''}.` }),
      ]),
      n('img', { clase: 'mascota-encabezado', src: '/img/remi-b89.png',
                 alt: '', 'aria-hidden': 'true' }),
    ]),
    tarjeta(null, zona),
  ]);
}

/* ══════════════════════════════════════════════════════════════════════════
   CONTROL ADMINISTRATIVO
   ══════════════════════════════════════════════════════════════════════════ */

export async function panelSegundoFactorAdmin() {
  const contenedor = n('div');
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Consultando el estado de las cuentas…'));
    let datos;
    try {
      datos = await api.obtener('/api/mfa/usuarios');
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo consultar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }

    const r = datos.resumen;
    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
        cifreroSimple(r.total, 'Cuentas'),
        cifreroSimple(r.con_segundo_factor, 'Con segundo factor',
                      r.con_segundo_factor ? 'calma' : 'aviso'),
        cifreroSimple(r.sin_segundo_factor, 'Sin segundo factor',
                      r.sin_segundo_factor ? 'aviso' : 'calma'),
        cifreroSimple(r.con_llave || 0, 'Con llave física',
                      (r.con_llave || 0) ? 'calma' : ''),
        cifreroSimple(r.pendientes_de_confirmar, 'A medio configurar',
                      r.pendientes_de_confirmar ? 'aviso' : 'calma'),
      ]),
      cuadro([
        { titulo: 'Usuario', clase: 'codigo', celda: u => u.usuario },
        { titulo: 'Nombre', celda: u => u.nombre },
        { titulo: 'Perfiles', celda: u => (u.roles || []).join(', ') || '—' },
        { titulo: 'Estado', clase: 'centro', celda: u => u.activo
            ? chip('Activa', 'bajo') : chip('Inactiva', 'neutro') },
        { titulo: 'Segundo factor', clase: 'centro', celda: u => {
            const sf = u.segundo_factor;
            if (sf.activo) return chip('Activo', 'bajo');
            if (sf.pendiente_de_confirmar) return chip('A medio configurar', 'moderado');
            return chip('Sin configurar', 'neutro');
          } },
        /* Las llaves van en su propia columna: una cuenta puede tener llave y no aplicación,
           y con una sola columna de «segundo factor» esa cuenta parecía desprotegida. */
        { titulo: 'Llaves', clase: 'centro',
          orden: u => (u.llaves || []).length,
          celda: u => ((u.llaves || []).length
            ? chip(String(u.llaves.length), 'bajo')
            : '—') },
        { titulo: 'Respaldo', clase: 'cifra derecha', celda: u =>
            u.segundo_factor.activo
              ? String(u.segundo_factor.codigos_de_respaldo_disponibles) : '—' },
        { titulo: 'Último uso', celda: u => u.segundo_factor.ultimo_uso
            ? fechaHora(u.segundo_factor.ultimo_uso) : '—' },
        { titulo: '', clase: 'derecha', ordenable: false, celda: u => n('div',
          { estilo: 'display:flex;gap:4px;justify-content:flex-end' }, [
            (u.segundo_factor.activo || u.segundo_factor.pendiente_de_confirmar)
              ? n('button', {
                  clase: 'boton menudo peligro', texto: 'Revocar código',
                  title: 'Retira la aplicación autenticadora para que la persona pueda '
                       + 'configurarla de nuevo en otro dispositivo',
                  onClick: () => dialogoRevocar(u, cargar),
                })
              : null,
            (u.llaves || []).length
              ? n('button', {
                  clase: 'boton menudo peligro', texto: 'Retirar llaves',
                  title: 'Para cuando alguien pierde su llave física: sin esto no puede '
                       + 'entrar ni registrar otra, porque para registrarla hay que estar '
                       + 'dentro',
                  onClick: () => retirarLlavesDe(u, cargar),
                })
              : null,
          ].filter(Boolean)) },
      ], datos.usuarios, {
        vacio: 'No hay cuentas registradas.',
      }),
      n('p', { clase: 'ayuda', estilo: 'margin-top:12px', texto: datos.nota }),
    ]));
  }

  contenedor.appendChild(n('div', {}, [
    n('p', { estilo: 'margin:0 0 6px',
             texto: 'Qué cuentas tienen verificación en dos pasos, y la revocación para '
                  + 'cuando alguien cambia de teléfono o lo pierde.' }),
    n('p', { clase: 'ayuda',
             texto: 'El secreto de cada cuenta no se muestra ni se puede recuperar: revocar y '
                  + 'volver a configurar es la única vía, y es la correcta.' }),
  ]));
  contenedor.appendChild(zona);
  await cargar();
  return contenedor;
}

function cifreroSimple(valor, etiqueta, tono = '') {
  return n('div', { clase: 'cifrero ' + tono }, [
    n('div', { clase: 'valor', texto: String(valor) }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
  ]);
}

function dialogoRevocar(usuario, alTerminar) {
  dialogoForma({
    titulo: `Revocar el segundo factor de ${usuario.usuario}`,
    etiquetaGuardar: 'Revocar',
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma alerta' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Esto debilita el acceso de esa cuenta' }),
        n('div', { texto: `${usuario.nombre} podrá entrar solo con su contraseña hasta que `
                        + 'configure la verificación de nuevo. Sus sesiones abiertas se '
                        + 'cerrarán.' }),
        n('div', { estilo: 'margin-top:6px',
                   texto: 'Queda registrado en la pista de auditoría con tu nombre y el '
                        + 'motivo: es exactamente el movimiento que alguien haría para tomar '
                        + 'una cuenta ajena, así que conviene que se pueda explicar.' }),
      ]),
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Motivo', entrada('motivo', {
          requerido: true, maximo: 500,
          pista: 'Cambió de teléfono y no conserva los códigos de recuperación',
        }), 'Por qué se revoca.'),
      ]),
    ]),
    alGuardar: async datos => {
      const r = await api.borrar(`/api/mfa/usuarios/${usuario.usuario_id}`, datos);
      nota(`${r.mensaje} ${r.nota}`, 'hecho', 12);
      if (alTerminar) await alTerminar();
    },
  });
}


/* ── Llaves de seguridad ────────────────────────────────────────────────────

   Panel propio dentro de «Mi cuenta». Va junto al segundo factor porque es lo mismo —una
   segunda prueba de identidad— pero se administra aparte: el código se confirma una vez y no
   se vuelve a tocar, mientras que las llaves se añaden, se pierden y se retiran. */

export function panelLlaves() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Consultando tus llaves…'));
    let datos;
    try {
      datos = await api.obtener('/api/mfa/llaves');
    } catch (error) {
      zona.replaceChildren(bloqueError(error));
      return;
    }

    const { hayLlaves } = await import('../llaves.js');
    const partes = [];

    if (!datos.disponible) {
      /* Se explica en vez de esconder el panel: quien compró llaves y no las ve necesita
         saber que falta el certificado, no suponer que el sistema no las admite. */
      partes.push(n('div', { clase: 'nota informativa' }, [
        n('span', { texto: datos.motivo }),
      ]));
    } else if (!hayLlaves()) {
      partes.push(n('div', { clase: 'nota informativa' }, [
        n('span', { texto: 'Este navegador no admite llaves de seguridad. Prueba con Chrome, '
                         + 'Edge, Firefox o Safari actualizados.' }),
      ]));
    }

    if (datos.llaves.length) {
      partes.push(cuadro([
        { titulo: 'Llave', celda: l => l.nombre },
        { titulo: 'Registrada', clase: 'cifra', celda: l => fecha(l.creada_en) },
        { titulo: 'Último uso', clase: 'cifra',
          celda: l => (l.ultimo_uso ? fecha(l.ultimo_uso) : 'nunca') },
        { titulo: '', clase: 'derecha', ordenable: false,
          celda: l => n('button', {
            clase: 'boton menudo peligro', texto: 'Retirar',
            onClick: async () => {
              const sigue = await confirmar({
                titulo: `Retirar «${l.nombre}»`,
                /* El aviso tiene que decir con QUÉ se queda la cuenta, no una suposición.
                   Si es la última llave y no hay aplicación autenticadora, retirarla deja la
                   cuenta con sola contraseña, y eso hay que decirlo con esas palabras. */
                mensaje: 'Esta llave dejará de servir para entrar.\n\n'
                       + (datos.llaves.length > 1
                          ? 'Te quedan otras registradas.'
                          : (datos.tiene_codigo
                             ? 'Es la única que tienes: después de retirarla entrarás con el '
                             + 'código de tu aplicación autenticadora.'
                             : 'Es tu ÚNICO segundo factor. Al retirarla, la cuenta quedará '
                             + 'protegida sólo por la contraseña. Configura antes la '
                             + 'aplicación autenticadora o registra otra llave.')),
                etiqueta: 'Retirar la llave',
                peligro: true,
              });
              if (!sigue) return;
              try {
                await api.borrar(`/api/mfa/llaves/${l.id}`);
                nota('Llave retirada.');
                await cargar();
              } catch (e) { notaError(e); }
            },
          }) },
      ], datos.llaves, { paginar: false }));

      if (datos.llaves.length === 1) {
        /* El consejo más útil de toda la pantalla: una sola llave es un punto único de fallo,
           y quien la pierde depende de que un administrador le revoque el factor. */
        partes.push(n('p', { clase: 'apunte', estilo: 'margin:10px 0 0',
          texto: 'Tienes una sola llave registrada. Conviene registrar una segunda y '
               + 'guardarla en otro sitio: si pierdes la única, la salida es un código de '
               + 'recuperación o que un administrador revoque tu segundo factor.' }));
      }
    } else {
      partes.push(n('p', { clase: 'apunte', estilo: 'margin:0' }, [
        n('span', { texto: 'No tienes llaves registradas. Una llave física —YubiKey o '
                         + 'equivalente— es el único segundo factor que resiste una página '
                         + 'falsa: firma el dominio del sitio, así que una copia recibe una '
                         + 'firma que no le sirve. Un código de seis dígitos se teclea igual '
                         + 'de bien en las dos.' }),
      ]));
    }

    if (datos.disponible && hayLlaves()) {
      partes.push(n('div', { estilo: 'margin-top:14px' }, [
        n('button', {
          clase: 'boton principal', texto: 'Registrar una llave',
          onClick: () => registrar(),
        }),
      ]));
    }

    zona.replaceChildren(...partes);
  }

  async function registrar() {
    const nombre = prompt(
      'Ponle un nombre para reconocerla después, por ejemplo «la del llavero» o «la de '
      + 'respaldo del cajón».',
      'Llave de seguridad',
    );
    if (nombre === null) return;
    try {
      const { crearCredencial } = await import('../llaves.js');
      const opciones = await api.crear('/api/mfa/llaves/registro/inicio', {});
      nota('Toca la llave cuando parpadee.', 'informativa', 8);
      const credencial = await crearCredencial(opciones);
      await api.crear('/api/mfa/llaves/registro', { nombre, respuesta: credencial });
      nota('Llave registrada. Ya puedes usarla para entrar.');
      await cargar();
    } catch (error) { notaError(error); }
  }

  cargar();
  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Mi cuenta' }),
        n('h1', { texto: 'Llaves de seguridad' }),
        n('p', { clase: 'apunte',
                 texto: 'Una llave física como segundo factor. A diferencia del código, no se '
                      + 'puede entregar por error en una página falsa.' }),
      ]),
    ]),
    tarjeta(null, zona),
  ]);
}


/* Retirar las llaves de otra persona. Es la contraparte de revocar el código: la salida para
   quien perdió la llave física y por eso mismo no puede acreditarse para pedir ayuda. */
async function retirarLlavesDe(usuario, alTerminar) {
  const cuantas = (usuario.llaves || []).length;
  const tieneCodigo = usuario.segundo_factor.activo;

  const sigue = await confirmar({
    titulo: `Retirar ${cuantas === 1 ? 'la llave' : `las ${cuantas} llaves`} de `
          + usuario.nombre,
    mensaje:
      (usuario.llaves || []).map(l => `· ${l.nombre}`).join('\n')
      + '\n\nDejarán de servir para entrar y no se pueden recuperar: habrá que registrar '
      + 'llaves nuevas.\n\n'
      + (tieneCodigo
         ? 'La cuenta conserva su aplicación autenticadora, así que podrá seguir entrando.'
         : 'ATENCIÓN: esta cuenta NO tiene aplicación autenticadora. Al retirar las llaves '
         + 'quedará protegida sólo por la contraseña hasta que configure un método nuevo.'),
    etiqueta: 'Retirar las llaves',
    peligro: true,
  });
  if (!sigue) return;

  try {
    const r = await api.borrar(`/api/mfa/usuarios/${usuario.usuario_id}/llaves`);
    nota(r && r.aviso ? r.aviso : 'Llaves retiradas.',
         r && r.sin_segundo_factor ? 'alerta' : 'exito', r && r.sin_segundo_factor ? 14 : 6);
    if (alTerminar) await alTerminar();
  } catch (e) { notaError(e); }
}


/* ── La pantalla unificada: elegir el segundo método ────────────────────────

   Antes había DOS pantallas —«Mi cuenta» para la aplicación y «Llaves de seguridad» para la
   llave— y eso obligaba a saber de antemano cuál se quería antes de poder verlas. Peor: quien
   entraba a una no se enteraba de que existía la otra, así que alguien con una YubiKey en el
   cajón seguía tecleando códigos sin saber que podía dejar de hacerlo.

   Ahora es una sola pantalla que muestra LOS DOS métodos, con su estado, y un solo botón para
   añadir el que falte. La elección se hace donde corresponde: delante de las dos opciones y
   con la diferencia entre ellas a la vista. */

export function panelVerificacion() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Consultando tus métodos…'));
    let app; let llaves;
    try {
      [app, llaves] = await Promise.all([
        api.obtener('/api/mfa/mi-estado'),
        api.obtener('/api/mfa/llaves'),
      ]);
    } catch (error) { zona.replaceChildren(bloqueError(error)); return; }

    const conLlave = (llaves.llaves || []).length;
    const sinNada = !app.activo && !conLlave;

    const partes = [];

    /* El estado de la cuenta, primero y en una frase. Es lo que casi todo el mundo viene a
       comprobar, y estaba repartido entre dos pantallas. */
    partes.push(n('div', {
      clase: 'aviso-forma ' + (sinNada ? 'alerta' : 'dato'),
    }, [
      n('div', { estilo: 'font-weight:700;margin-bottom:4px' }, [
        document.createTextNode(sinNada
          ? 'Tu cuenta está protegida sólo por la contraseña  '
          : 'Tu cuenta tiene verificación en dos pasos  '),
        sinNada ? chip('Sin segundo factor', 'alto') : chip('Protegida', 'bajo'),
      ]),
      n('div', {
        texto: sinNada
          ? 'Si alguien averigua tu contraseña, entra. Activa al menos un método.'
          : 'Al ingresar, después de la contraseña, el sistema te pedirá '
            + (app.activo && conLlave
               ? 'el método que elijas: la llave o el código.'
               : (conLlave ? 'tu llave de seguridad.' : 'el código de tu aplicación.')),
      }),
    ]));

    partes.push(n('h3', { clase: 'rotulo', estilo: 'margin:22px 0 10px',
                          texto: 'Métodos de esta cuenta' }));

    /* ── Llave de seguridad ─────────────────────────────────────────────── */
    partes.push(tarjetaMetodo({
      titulo: 'Llave de seguridad',
      insignia: conLlave ? chip(`${conLlave} registrada${conLlave === 1 ? '' : 's'}`, 'bajo')
                         : chip('Sin configurar'),
      descripcion: 'Una YubiKey o equivalente. Es el único método que resiste una página '
                 + 'falsa: firma el dominio del sitio, así que una copia recibe una firma que '
                 + 'no le sirve.',
      cuerpo: conLlave
        ? cuadro([
            { titulo: 'Llave', celda: l => l.nombre },
            { titulo: 'Registrada', clase: 'cifra', celda: l => fecha(l.creada_en) },
            { titulo: 'Último uso', clase: 'cifra',
              celda: l => (l.ultimo_uso ? fecha(l.ultimo_uso) : 'nunca') },
            { titulo: '', clase: 'derecha', ordenable: false, celda: l => n('button', {
                clase: 'boton menudo peligro', texto: 'Retirar',
                onClick: () => retirarMiLlave(l, llaves, app, cargar),
              }) },
          ], llaves.llaves, { paginar: false })
        : null,
      aviso: !llaves.disponible ? llaves.motivo : null,
      accion: llaves.disponible
        ? n('button', {
            clase: conLlave ? 'boton' : 'boton principal',
            texto: conLlave ? 'Registrar otra llave' : 'Registrar una llave',
            onClick: () => registrarLlave(cargar),
          })
        : null,
      nota: conLlave === 1
        ? 'Tienes una sola llave. Conviene registrar una segunda y guardarla en otro sitio: '
        + 'si pierdes la única, la salida es un código de recuperación o que un administrador '
        + 'la retire.'
        : null,
    }));

    /* ── Aplicación autenticadora ───────────────────────────────────────── */
    partes.push(tarjetaMetodo({
      titulo: 'Aplicación autenticadora',
      insignia: app.activo
        ? chip('Activa', 'bajo')
        : (app.pendiente_de_confirmar ? chip('A medio configurar', 'moderado')
                                      : chip('Sin configurar')),
      descripcion: 'Un código de seis dígitos que cambia cada 30 segundos. Funciona sin red y '
                 + 'en cualquier teléfono, pero se puede teclear por error en una página '
                 + 'falsa.',
      cuerpo: app.activo
        ? n('div', { clase: 'fila c2' }, [
            n('div', {}, [
              n('div', { clase: 'rotulo', texto: 'Activada' }),
              n('div', { texto: fechaHora(app.confirmado_en) }),
            ]),
            n('div', {}, [
              n('div', { clase: 'rotulo', texto: 'Códigos de recuperación' }),
              n('div', { texto: String(app.codigos_de_respaldo_disponibles) }),
            ]),
          ])
        : null,
      accion: n('button', {
        clase: app.activo ? 'boton' : (conLlave ? 'boton' : 'boton principal'),
        texto: app.activo ? 'Volver a configurar' : 'Activar la aplicación',
        onClick: () => activarAplicacion(cargar),
      }),
    }));

    zona.replaceChildren(...partes.filter(Boolean));
  }

  cargar();
  return n('div', {}, [
    n('div', { clase: 'encabezado-vista con-mascota' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Mi cuenta' }),
        n('h1', { texto: 'Verificación en dos pasos' }),
        n('p', { clase: 'apunte',
                 texto: 'Lo que el sistema te pedirá además de la contraseña. Puedes tener '
                      + 'los dos métodos: al entrar eliges cuál usar.' }),
      ]),
      n('img', { clase: 'mascota-encabezado', src: '/img/remi-b89.png',
                 alt: '', 'aria-hidden': 'true' }),
    ]),
    tarjeta(null, zona),
  ]);
}


function tarjetaMetodo({ titulo, insignia, descripcion, cuerpo, accion, aviso, nota }) {
  return n('div', { clase: 'metodo-2fa' }, [
    n('div', { clase: 'metodo-2fa-alto' }, [
      n('div', {}, [
        n('div', { clase: 'metodo-2fa-titulo' }, [
          n('span', { texto: titulo }),
          insignia,
        ]),
        n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0', texto: descripcion }),
      ]),
      accion || null,
    ].filter(Boolean)),
    aviso ? n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:12px' },
              [n('span', { texto: aviso })]) : null,
    cuerpo ? n('div', { estilo: 'margin-top:12px' }, [cuerpo]) : null,
    nota ? n('p', { clase: 'ayuda', estilo: 'margin:10px 0 0', texto: nota }) : null,
  ].filter(Boolean));
}


/* Registrar una llave. El nombre se pide con un diálogo del sistema y no con prompt(): el
   prompt del navegador se ve como una alerta de la página y mucha gente lo cierra por
   instinto, que es lo que puede haber pasado antes. */
async function registrarLlave(alTerminar) {
  const { hayLlaves } = await import('../llaves.js');
  if (!hayLlaves()) {
    notaError(new Error('Este navegador no admite llaves de seguridad. Prueba con Chrome, '
                      + 'Edge, Firefox o Safari actualizados.'));
    return;
  }

  dialogoForma({
    titulo: 'Registrar una llave de seguridad',
    etiquetaGuardar: 'Registrar y tocar la llave',
    campos: [
      n('p', { clase: 'apunte',
               texto: 'Al guardar, el navegador te pedirá que conectes la llave y la toques. '
                    + 'Si usas PIN, te lo pedirá también.' }),
      campo('Nombre', entrada('nombre', {
        requerido: true, valor: 'Llave de seguridad',
        pista: 'Ej.: la del llavero, la de respaldo del cajón',
      }), 'Para reconocerla después si registras más de una.'),
    ],
    alGuardar: async datos => {
      const { crearCredencial } = await import('../llaves.js');
      const opciones = await api.crear('/api/mfa/llaves/registro/inicio', {});
      const credencial = await crearCredencial(opciones);
      const guardada = await api.crear('/api/mfa/llaves/registro',
                                       { nombre: datos.nombre, respuesta: credencial });
      /* Se confirma con lo que el SERVIDOR devolvió, no con que el navegador no protestara.
         Antes se daba por registrada en cuanto la llave firmaba, y si el guardado fallaba
         después nadie se enteraba: la pantalla decía «registrada» y la base quedaba vacía. */
      if (!guardada || !guardada.id) {
        throw new Error('La llave firmó, pero el servidor no confirmó el registro. Vuelve a '
                      + 'intentarlo y revisa el registro del sistema si se repite.');
      }
      nota(`Llave «${guardada.nombre}» registrada. Ya puedes usarla para entrar.`);
      if (alTerminar) await alTerminar();
    },
  });
}


async function retirarMiLlave(llave, llaves, app, alTerminar) {
  const ultima = (llaves.llaves || []).length === 1;
  const sigue = await confirmar({
    titulo: `Retirar «${llave.nombre}»`,
    mensaje: 'Esta llave dejará de servir para entrar.\n\n'
           + (!ultima
              ? 'Te quedan otras registradas.'
              : (app.activo
                 ? 'Es la única que tienes: seguirás entrando con el código de tu aplicación.'
                 : 'Es tu ÚNICO segundo factor. Al retirarla, la cuenta quedará protegida '
                 + 'sólo por la contraseña.')),
    etiqueta: 'Retirar la llave',
    peligro: true,
  });
  if (!sigue) return;
  try {
    await api.borrar(`/api/mfa/llaves/${llave.id}`);
    nota('Llave retirada.');
    if (alTerminar) await alTerminar();
  } catch (e) { notaError(e); }
}


async function activarAplicacion(alTerminar) {
  /* Reutiliza el flujo que ya existía: generar el secreto, mostrar el QR y confirmar con un
     código. No se reescribe porque funciona y está probado. */
  const panel = await panelMiSegundoFactor();
  dialogo({
    titulo: 'Aplicación autenticadora',
    ancho: true,
    contenido: panel,
    acciones: [
      n('button', {
        clase: 'boton', texto: 'Cerrar',
        onClick: async () => { cerrarDialogo(); if (alTerminar) await alTerminar(); },
      }),
    ],
  });
}
