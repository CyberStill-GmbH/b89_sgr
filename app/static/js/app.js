/* Armazón de la aplicación: ingreso, enrutado por fragmento, riel de
   navegación y bandeja de avisos. El enrutado usa el fragmento de la dirección
   (#/riesgos) para que el sistema funcione sin configurar nada en el servidor
   y para que cada pantalla sea enlazable. */

import {
  api, cambiarClave, ingresar, ingresarConCodigo, ingresarConLlave, puede, recuperarSesion,
  salir, sesion,
} from './api.js';
import {
  bloqueError, cargando, campo, dialogoForma, entrada, entradaClave, fallasDeClave,
  fijarZona,
  haceCuanto, iconoVacio, n, nota, notaError, panelRequisitosClave, vaciar, vistaVacia,
  cerrarDialogo, dialogo,
} from './ui.js';

import { panelVerificacion } from './vistas/segundofactor.js';
import { iniciarAmbiente } from './ambiente.js';
import { vistaTablero } from './vistas/tablero.js';
import { vistaRiesgos, vistaRiesgo } from './vistas/riesgos.js';
import { vistaControles, vistaPlanes } from './vistas/tratamiento.js';
import { vistaProyectos } from './vistas/proyectos.js';
import { vistaTareas } from './vistas/tareas.js';
import { vistaEventos, vistaIndicadores, vistaIndicador } from './vistas/vigilancia.js';
import { vistaMatrizAccesos } from './vistas/matriz_accesos.js';
import { vistaPendientes } from './vistas/pendientes.js';
import { vistaAgenda, vistaAdministracion, vistaAuditoria } from './vistas/gobierno.js';
import { vistaReportes } from './vistas/reportes.js';

/* ── Mapa de secciones ──────────────────────────────────────────────────── */

const SECCIONES = [
  { grupo: 'Panorama' },
  { ruta: 'tablero',    titulo: 'Tablero',         permiso: 'riesgo:ver',       dibujar: vistaTablero },
  { ruta: 'agenda',     titulo: 'Agenda',          permiso: 'seguimiento:ver',  dibujar: vistaAgenda },

  { grupo: 'Matriz' },
  { ruta: 'riesgos',    titulo: 'Riesgos',         permiso: 'riesgo:ver',       dibujar: vistaRiesgos },
  { ruta: 'controles',  titulo: 'Controles',       permiso: 'control:ver',      dibujar: vistaControles },
  { ruta: 'planes',     titulo: 'Planes de acción', permiso: 'plan:ver',        dibujar: vistaPlanes },
  { ruta: 'proyectos',  titulo: 'Proyectos',       permiso: 'proyecto:ver',     dibujar: vistaProyectos },
  { ruta: 'tareas',     titulo: 'Tareas',          permiso: 'tarea:ver',        dibujar: vistaTareas },

  /* «Mis pendientes» no lleva permiso: cada persona ve lo suyo, y no hay nada que autorizar
     para que alguien vea el trabajo que tiene a su cargo. */
  { ruta: 'pendientes', titulo: 'Mis pendientes', dibujar: vistaPendientes },

  { grupo: 'Vigilancia' },
  { ruta: 'eventos',    titulo: 'Eventos de pérdida', permiso: 'evento:ver',    dibujar: vistaEventos },
  { ruta: 'indicadores', titulo: 'Indicadores',    permiso: 'kri:ver',          dibujar: vistaIndicadores },
  { ruta: 'matriz-accesos', titulo: 'Matriz de accesos', permiso: 'acceso:ver',
    dibujar: vistaMatrizAccesos },

  { grupo: 'Gobierno' },
  { ruta: 'reportes',   titulo: 'Reportes',        permiso: 'reporte:ver',      dibujar: vistaReportes },
  { ruta: 'auditoria',  titulo: 'Auditoría',       permiso: 'auditoria:ver',    dibujar: vistaAuditoria },
  { ruta: 'admin',      titulo: 'Administración',  permiso: 'catalogo:ver',     dibujar: vistaAdministracion },
];

/* Rutas con parámetro, que no aparecen en el riel */
const DETALLES = [
  /* «Mi cuenta» no es una sección del menú: no tiene permiso asociado —cada persona
     administra la suya— y aparecería fuera de lugar entre las pantallas de gestión. */
  /* Una sola pantalla para los dos métodos. Tenerlas separadas obligaba a saber de antemano
     cuál se quería antes de poder verlas, y quien entraba a una no se enteraba de que existía
     la otra. «mis-llaves» se conserva para no romper un enlace guardado. */
  { patron: /^mi-cuenta$/, dibujar: () => panelVerificacion() },
  { patron: /^mis-llaves$/, dibujar: () => panelVerificacion() },
  { patron: /^riesgos\/(\d+)$/,     permiso: 'riesgo:ver', dibujar: (m) => vistaRiesgo(Number(m[1])) },
  { patron: /^indicadores\/(\d+)$/, permiso: 'kri:ver',    dibujar: (m) => vistaIndicador(Number(m[1])) },
];

const lienzo = () => document.getElementById('lienzo');

/* ── Ingreso ────────────────────────────────────────────────────────────── */

const forma = document.getElementById('forma-ingreso');
const avisoIngreso = document.getElementById('ingreso-aviso');

/* La vuelta del ingreso con Microsoft llega como una redirección del navegador, así que lo
   que tenga que decir viaja en la dirección: no hay ninguna llamada de la interfaz esperando
   una respuesta. Se lee ANTES de limpiar la barra, y se limpia enseguida para que ni el motivo
   del rechazo ni el testigo de un solo uso queden en el historial. */
const RETORNO_ENTRA = new URLSearchParams(location.search);

/* Si un envío nativo anterior dejó ?usuario=&clave= en la barra, quítalo del historial. */
if (location.search) {
  history.replaceState(null, '', location.pathname + location.hash);
}

document.getElementById('ver-clave')?.addEventListener('click', () => {
  const clave = document.getElementById('clave');
  const boton = document.getElementById('ver-clave');
  if (!clave || !boton) return;
  const mostrar = clave.type === 'password';
  clave.type = mostrar ? 'text' : 'password';
  boton.setAttribute('aria-label', mostrar ? 'Ocultar contraseña' : 'Mostrar contraseña');
});

forma.addEventListener('submit', async e => {
  e.preventDefault();
  const boton = document.getElementById('boton-ingresar');
  vaciar(avisoIngreso);
  boton.disabled = true;
  boton.textContent = 'Ingresando…';
  try {
    const datos = await ingresar(
      document.getElementById('usuario').value.trim(),
      document.getElementById('clave').value,
    );
    /* Si la cuenta tiene segundo factor, el primer paso solo devolvió un testigo: la sesión
       no existe todavía y hay que pedir el código antes de abrir la aplicación. */
    if (datos.segundo_factor_requerido) {
      forma.reset();
      pedirSegundoFactor(datos);
      return;
    }
    forma.reset();
    abrirAplicacion();
    if (datos.debe_cambiar_clave) exigirCambioDeClave();
  } catch (error) {
    avisoIngreso.appendChild(bloqueError(error));
  } finally {
    boton.disabled = false;
    boton.textContent = 'Ingresar';
  }
});

/* El botón nace deshabilitado hasta que este módulo (y sus vistas) terminó de cargar. */
const botonIngresar = document.getElementById('boton-ingresar');
if (botonIngresar) {
  botonIngresar.disabled = false;
  botonIngresar.textContent = 'Ingresar';
}

/* ── Ingreso con la cuenta corporativa ──────────────────────────────────── */

/* El botón solo aparece si el servidor confirma que la conexión está completa. Se consulta en
   vez de deducirlo de la configuración local porque la interfaz no la conoce: la ruta pública
   contesta únicamente sí o no, sin revelar el inquilino, la aplicación ni el nombre del grupo
   a alguien que todavía no ha entrado. */
async function prepararIngresoCorporativo() {
  const caja = document.getElementById('ingreso-corporativo');
  const boton = document.getElementById('entrar-microsoft');
  if (!caja || !boton) return;
  try {
    const estado = await api.obtener('/api/auth/entra/estado');
    if (!estado.habilitado) return;      // sin Entra, el formulario se queda como estaba
    const rotulo = boton.querySelector('span');
    if (rotulo && estado.etiqueta) rotulo.textContent = estado.etiqueta;
    caja.hidden = false;

    /* Con Entra disponible, el formulario se repliega: la entidad entra por Microsoft y
       quien lo hace no tiene por qué mirar dos campos que no va a usar. Pero sigue a UN
       clic y el enlace está siempre a la vista, porque es la vía que funciona cuando Azure
       no responde. Esconderlo del todo dejaría a la entidad sin forma de entrar durante una
       caída de Microsoft, que es justo cuando hace falta. */
    const forma = document.getElementById('forma-ingreso');
    const abrir = document.getElementById('mostrar-formulario');
    if (forma && abrir) {
      forma.hidden = true;
      abrir.addEventListener('click', () => {
        forma.hidden = false;
        abrir.closest('.ingreso-recordatorio')?.remove();
        forma.querySelector('input')?.focus();
      });
    }
    boton.addEventListener('click', () => {
      boton.disabled = true;
      /* Navegación completa y no fetch: el ingreso de Microsoft ocurre en su propio dominio,
         donde la persona escribe su contraseña y resuelve su segundo factor. Traerlo por
         detrás sería, además de imposible, exactamente lo que enseña a la gente a escribir
         sus credenciales corporativas en cualquier pantalla que se lo pida. */
      location.href = '/api/auth/entra/inicio';
    });
  } catch { /* sin conexión con el servidor: el formulario de siempre sigue ahí */ }
}

/* Lo que Microsoft haya dejado dicho en la dirección al devolver el navegador. */
function atenderRetornoDeMicrosoft() {
  const acceso = RETORNO_ENTRA.get('acceso');
  if (!acceso) return;

  if (acceso === 'segundo-factor') {
    /* La identidad la validó Microsoft, pero esta cuenta además tiene verificación en dos
       pasos configurada acá y la entidad decidió exigirla. Se reutiliza el mismo panel del
       ingreso con contraseña: es el mismo paso y no tiene por qué verse distinto. */
    const testigo = RETORNO_ENTRA.get('testigo');
    if (testigo) pedirSegundoFactor({ testigo });
    return;
  }

  if (acceso === 'fallo') {
    const motivo = RETORNO_ENTRA.get('motivo') || 'No se pudo completar el ingreso.';
    const detalle = RETORNO_ENTRA.get('detalle') || '';
    vaciar(avisoIngreso);
    avisoIngreso.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
      n('b', { texto: motivo }),
      detalle ? n('div', { estilo: 'margin-top:6px', texto: detalle }) : null,
    ]));
  }
}

/* Segundo paso del ingreso.

   El panel de ingreso se transforma en lugar de abrirse un diálogo. La razón es concreta: en
   este punto la contraseña ya se validó pero no hay sesión, así que un diálogo que se pudiera
   cerrar con Escape dejaría la pantalla en un estado sin salida, y uno que no se pudiera cerrar
   atraparía a quien se equivocó de cuenta. Transformar el panel deja el camino de vuelta a la
   vista y no necesita ninguna mecánica especial. */
function pedirSegundoFactor(inicial) {
  const cuerpo = forma.parentElement;
  const titulo = cuerpo.querySelector('h1');
  const apunte = cuerpo.querySelector('p.apunte');
  const tituloOriginal = titulo ? titulo.textContent : '';
  const apunteOriginal = apunte ? apunte.textContent : '';

  forma.hidden = true;
  if (titulo) titulo.textContent = 'Verificación en dos pasos';
  if (apunte) {
    apunte.textContent = 'Abre tu aplicación autenticadora y escribe el código de seis '
                       + 'dígitos que muestra para esta cuenta.';
  }

  const entradaCodigo = entrada('codigo', {
    requerido: true, maximo: 20, autocomplete: 'one-time-code', pista: '000000',
  });
  entradaCodigo.setAttribute('inputmode', 'numeric');
  entradaCodigo.classList.add('cifra');
  entradaCodigo.style.cssText = 'font-size:22px;letter-spacing:.24em;text-align:center';

  const avisoCodigo = n('div');
  const boton = n('button', { clase: 'boton ancho', type: 'submit', texto: 'Verificar' });

  function volver() {
    panel.remove();
    forma.hidden = false;
    if (titulo) titulo.textContent = tituloOriginal;
    if (apunte) apunte.textContent = apunteOriginal;
    vaciar(avisoIngreso);
    const campoUsuario = document.getElementById('usuario');
    if (campoUsuario) campoUsuario.focus();
  }

  /* ── Elegir el método ─────────────────────────────────────────────────────

     Quien tiene llave y aplicación tiene DOS formas de entrar, y antes el sistema decidía por
     él: mostraba el campo del código y ponía la llave como un botón más. Ahora elige.

     El método se recuerda entre ingresos porque casi nadie alterna: quien usa llave la usa
     siempre. Recordarlo evita dos clics diarios, y el enlace para cambiar sigue a la vista
     por si ese día olvidó la llave en casa. */
  const zonaLlave = n('div');
  const zonaCodigo = n('div');
  const MEMORIA = 'sgr_metodo_2fa';

  function recordado() {
    try { return localStorage.getItem(MEMORIA); } catch { return null; }
  }
  function recordar(metodo) {
    try { localStorage.setItem(MEMORIA, metodo); } catch { /* modo privado: da igual */ }
  }

  const botonLlave = n('button', {
    clase: 'boton principal ancho', type: 'button',
    texto: 'Usar mi llave de seguridad',
    onClick: async () => {
      vaciar(avisoCodigo);
      botonLlave.disabled = true;
      botonLlave.textContent = 'Toca la llave cuando parpadee…';
      try {
        const { firmarDesafio } = await import('./llaves.js');
        const opciones = await api.crear('/api/mfa/llaves/desafio',
                                         { testigo: inicial.testigo });
        const firmada = await ingresarConLlave(
          inicial.testigo, await firmarDesafio(opciones));
        recordar('llave');
        panel.remove();
        forma.hidden = false;
        if (titulo) titulo.textContent = tituloOriginal;
        if (apunte) apunte.textContent = apunteOriginal;
        abrirAplicacion();
        if (firmada.debe_cambiar_clave) exigirCambioDeClave();
      } catch (error) {
        avisoCodigo.appendChild(bloqueError(error));
      } finally {
        botonLlave.disabled = false;
        botonLlave.textContent = 'Usar mi llave de seguridad';
      }
    },
  });

  function mostrarLlave() {
    zonaLlave.replaceChildren(
      botonLlave,
      hayCodigo
        ? n('p', { clase: 'ayuda', estilo: 'margin-top:10px;text-align:center' }, [
            n('a', {
              href: '#', texto: 'Prefiero usar el código de la aplicación',
              onClick: e => { e.preventDefault(); recordar('codigo'); mostrarCodigo(); },
            }),
          ])
        : n('p', { clase: 'ayuda', estilo: 'margin-top:10px;text-align:center',
                   texto: 'Esta cuenta se acredita sólo con llave de seguridad.' }),
    );
    zonaCodigo.replaceChildren();
    // El campo del código deja de ser obligatorio mientras no se muestre: si no, el
    // formulario se niega a enviarse por un campo que la persona no está viendo.
    entradaCodigo.required = false;
    setTimeout(() => botonLlave.focus(), 0);
  }

  function mostrarCodigo() {
    zonaLlave.replaceChildren();
    entradaCodigo.required = true;
    zonaCodigo.replaceChildren(...[
      campo('Código de verificación', entradaCodigo,
            'Cambia cada 30 segundos. Si está a punto de cambiar, espera al siguiente.'),
      boton,
      n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
               texto: 'Si no tienes el teléfono a mano, escribe uno de tus códigos de '
                    + 'recuperación. Cada uno sirve una sola vez.' }),
      tieneLlaves
        ? n('p', { clase: 'ayuda', estilo: 'margin-top:8px;text-align:center' }, [
            n('a', {
              href: '#', texto: 'Prefiero usar mi llave de seguridad',
              onClick: e => { e.preventDefault(); recordar('llave'); mostrarLlave(); },
            }),
          ])
        : null,
    // replaceChildren pinta la palabra «null» si le llega un null suelto: n() lo ignora,
    // pero esto va directo al DOM. Se filtra.
    ].filter(Boolean));
    setTimeout(() => entradaCodigo.focus(), 0);
  }

  /* Se ofrece la llave sólo si la cuenta tiene alguna REGISTRADA y el navegador la admite.
     Ofrecerla a quien no tiene ninguna es prometer algo que sólo puede fallar. */
  let tieneLlaves = false;
  let hayCodigo = true;

  (async () => {
    const { hayLlaves } = await import('./llaves.js');

    /* Los métodos se le PREGUNTAN al servidor con el testigo, en vez de fiarse de lo que
       devolvió el primer paso. Al sistema se entra por dos puertas —con contraseña y
       volviendo de Microsoft— y sólo la primera devolvía esta información. Por la segunda,
       la pantalla creía que la cuenta no tenía llaves y pedía un código que la persona no
       tiene. Preguntar funciona igual por las dos. */
    let metodos = {
      codigo: inicial.admite_codigo !== false,
      llaves: inicial.llaves_registradas || 0,
    };
    try {
      metodos = await api.crear('/api/mfa/metodos', { testigo: inicial.testigo });
      if (apunte && metodos.mensaje) apunte.textContent = metodos.mensaje;
    } catch (error) {
      /* NO se calla. El respaldo de aquí —lo que trajo el primer paso— es precisamente lo
         que no sirve cuando se entra volviendo de Microsoft, así que tragarse el error
         reproduce el fallo que esta consulta vino a resolver, y encima sin dejar rastro. */
      avisoCodigo.appendChild(bloqueError(error));
    }

    hayCodigo = metodos.codigo !== false;
    tieneLlaves = Boolean(metodos.llaves) && hayLlaves();

    /* Si el navegador admite llaves y el servidor dice que esta cuenta no tiene ninguna, se
       dice. Es la diferencia entre «el sistema está roto» y «registraste la llave en otra
       cuenta», y sólo la segunda tiene arreglo por parte de quien lo sufre. */
    if (!metodos.llaves && hayLlaves()) {
      avisoCodigo.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
        n('span', {
          texto: `La cuenta «${metodos.cuenta || '?'}» no tiene ninguna llave de seguridad `
               + 'registrada. Si registraste una, fue con otro usuario: las llaves '
               + 'pertenecen a la cuenta, no al navegador ni al equipo. Entrar unas veces '
               + 'con usuario local y otras por Microsoft son DOS cuentas distintas para el '
               + 'sistema.',
        }),
      ]));
    }
    if (!hayCodigo && !tieneLlaves) {
      /* Caso incómodo pero real: la cuenta sólo tiene llave y este navegador no la admite.
         Decirlo es mejor que mostrar un campo de código que nunca va a validar. */
      zonaCodigo.replaceChildren(n('div', { clase: 'aviso-forma alerta' }, [
        n('span', {
          texto: 'Esta cuenta se acredita con llave de seguridad y este navegador no las '
               + 'admite. Entra desde Chrome, Edge, Firefox o Safari actualizados, o pide a '
               + 'un administrador que restablezca tu segundo factor.',
        }),
      ]));
      return;
    }
    if (tieneLlaves && (!hayCodigo || recordado() !== 'codigo')) mostrarLlave();
    else mostrarCodigo();
  })();

  const panel = n('form', { autocomplete: 'off' }, [
    avisoCodigo,
    zonaLlave,
    zonaCodigo,
    n('button', {
      clase: 'boton menudo', type: 'button', texto: 'Volver al ingreso',
      estilo: 'margin-top:6px', onClick: volver,
    }),
  ]);

  panel.addEventListener('submit', async e => {
    e.preventDefault();
    vaciar(avisoCodigo);
    boton.disabled = true;
    boton.textContent = 'Verificando…';
    try {
      const nueva = await ingresarConCodigo(inicial.testigo, entradaCodigo.value.trim());
      panel.remove();
      forma.hidden = false;
      if (titulo) titulo.textContent = tituloOriginal;
      if (apunte) apunte.textContent = apunteOriginal;
      abrirAplicacion();
      if (nueva.aviso) nota(nueva.aviso, 'alerta', 14);
      if (nueva.debe_cambiar_clave) exigirCambioDeClave();
    } catch (error) {
      /* Un testigo caducado no admite reintento: hay que volver a escribir la contraseña. Se
         distingue del código errado, que sí admite otro intento. */
      const texto = String((error && error.detalles) || '');
      if (error && error.codigo === 401 && /caduc/i.test(texto)) {
        volver();
        avisoIngreso.appendChild(n('div', {
          clase: 'aviso-forma alerta',
          texto: 'Pasó demasiado tiempo entre la contraseña y el código. Ingresa de nuevo.',
        }));
        return;
      }
      avisoCodigo.appendChild(bloqueError(error));
      entradaCodigo.select();
    } finally {
      boton.disabled = false;
      boton.textContent = 'Verificar';
    }
  });

  cuerpo.appendChild(panel);
  entradaCodigo.focus();
}

/* ── Contraseña olvidada ──────────────────────────────────────────────────
   Se ofrecen las vías que la instalación tiene puestas, consultadas al servidor: si el correo
   no está configurado, anunciarlo sería prometer algo que no ocurre. La tercera vía —pedirlo a
   un administrador— aparece siempre, porque es la que funciona sin depender de nada. */

const enlaceOlvide = document.getElementById('olvide-clave');
if (enlaceOlvide) {
  enlaceOlvide.addEventListener('click', async () => {
    let opciones;
    try {
      opciones = await api.obtener('/api/recuperacion/opciones');
    } catch (error) {
      notaError(error);
      return;
    }

    const identificador = entrada('identificador', {
      requerido: true, pista: 'tu.usuario o tu.correo@b89.io', maximo: 160,
    });
    const avisoPedido = n('div');

    dialogoForma({
      titulo: 'Recuperar el acceso',
      etiquetaGuardar: opciones.por_correo.disponible ? 'Enviarme una temporal' : 'Continuar',
      campos: n('div', {}, [
        avisoPedido,

        opciones.por_correo.disponible
          ? n('div', {}, [
              n('p', { estilo: 'margin:0 0 12px', texto: opciones.por_correo.como_funciona }),
              campo('Usuario o correo', identificador,
                    'Se envía a la dirección registrada de la cuenta.'),
            ])
          : n('div', { clase: 'aviso-forma alerta' }, [
              n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                         texto: 'El envío de correo no está configurado' }),
              n('div', { texto: opciones.por_correo.nota || '' }),
            ]),

        n('hr', { estilo: 'margin:18px 0;border:none;border-top:1px solid var(--linea-sua)' }),

        n('div', { clase: 'rotulo', texto: 'Si tienes verificación en dos pasos' }),
        n('p', { clase: 'ayuda', estilo: 'margin:4px 0 8px',
                 texto: opciones.por_segundo_factor.como_funciona }),
        n('button', {
          clase: 'boton menudo', type: 'button', texto: 'Recuperar con mi segundo factor',
          onClick: () => { cerrarDialogo({ forzar: true }); recuperarConSegundoFactor(); },
        }),

        n('p', { clase: 'ayuda', estilo: 'margin-top:16px',
                 texto: 'Si ninguna de las dos te sirve, pide el restablecimiento a un '
                      + 'administrador del sistema: puede emitirte una contraseña temporal.' }),
      ]),
      alGuardar: async datos => {
        if (!opciones.por_correo.disponible) {
          cerrarDialogo({ forzar: true });
          return;
        }
        const r = await api.crear('/api/recuperacion/por-correo',
                                  { identificador: datos.identificador });
        cerrarDialogo({ forzar: true });
        nota(r.mensaje + (r.aviso_de_instalacion ? ` ${r.aviso_de_instalacion}` : ''),
             r.aviso_de_instalacion ? 'alerta' : 'hecho', 16);
      },
    });
  });
}

/* Recuperación con el segundo factor: exige los dos códigos. */
function recuperarConSegundoFactor() {
  const usuario = entrada('identificador', { requerido: true, pista: 'tu.usuario', maximo: 60 });
  const codigoApp = entrada('codigo_aplicacion', {
    requerido: true, pista: '000000', maximo: 10,
  });
  codigoApp.setAttribute('inputmode', 'numeric');
  codigoApp.classList.add('cifra');
  const codigoRespaldo = entrada('codigo_respaldo', {
    requerido: true, pista: 'ABCDE-FGHIJ', maximo: 20,
  });
  codigoRespaldo.classList.add('cifra');

  dialogoForma({
    titulo: 'Recuperar con la verificación en dos pasos',
    etiquetaGuardar: 'Verificar',
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Hacen falta los dos códigos' }),
        n('div', { texto: 'El de la aplicación y uno de los de recuperación que guardaste al '
                        + 'activarla. Con el de la aplicación solo, quien tuviera tu teléfono '
                        + 'podría tomar tu cuenta.' }),
      ]),
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Usuario', usuario),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Código de la aplicación', codigoApp, 'Los seis dígitos de ahora mismo.'),
        campo('Código de recuperación', codigoRespaldo, 'Uno de los que guardaste. Sirve una vez.'),
      ]),
    ]),
    alGuardar: async datos => {
      const r = await api.crear('/api/recuperacion/por-segundo-factor', {
        identificador: datos.identificador,
        codigo_aplicacion: datos.codigo_aplicacion,
        codigo_respaldo: datos.codigo_respaldo,
      });
      cerrarDialogo({ forzar: true });
      dialogo({
        titulo: 'Identidad verificada',
        contenido: n('div', {}, [
          n('p', { estilo: 'margin:0 0 10px', texto: r.mensaje }),
          n('div', { clase: 'cifra',
                     estilo: 'font-size:19px;letter-spacing:.06em;text-align:center;padding:14px;'
                           + 'background:var(--arena);border-radius:var(--radio);user-select:all',
                     texto: r.clave_temporal }),
          n('ul', { clase: 'ayuda', estilo: 'margin:14px 0 0;padding-left:18px' },
            (r.detalles || []).map(x => n('li', { texto: x }))),
        ]),
        acciones: [n('button', { clase: 'boton principal', texto: 'Ingresar',
                                 onClick: () => cerrarDialogo({ forzar: true }) })],
      });
    },
  });
}

function exigirCambioDeClave() {
  const claveNueva = entradaClave('clave_nueva', {
    requerido: true, autocomplete: 'new-password',
  });
  const claveRepite = entradaClave('clave_repite', {
    requerido: true, autocomplete: 'new-password',
  });
  const usuario = (sesion.usuario && sesion.usuario.usuario) || '';
  dialogoForma({
    titulo: 'Define tu contraseña',
    campos: [
      n('p', {
        clase: 'aviso-forma dato',
        texto: 'La contraseña de instalación no queda vigente. Elige una propia para continuar.',
      }),
      campo('Contraseña actual',
        entradaClave('clave_actual', { requerido: true, autocomplete: 'current-password' })),
      campo('Contraseña nueva', claveNueva),
      campo('Repetir contraseña nueva', claveRepite),
      panelRequisitosClave(claveNueva, { minimo: 10, usuario }),
    ],
    etiquetaGuardar: 'Guardar contraseña',
    alGuardar: async datos => {
      if (!datos.clave_actual) {
        throw Object.assign(new Error('Indica la contraseña actual.'), { detalles: [] });
      }
      if (!datos.clave_nueva) {
        throw Object.assign(new Error('Indica la contraseña nueva.'), { detalles: [] });
      }
      if (datos.clave_nueva !== datos.clave_repite) {
        throw Object.assign(new Error('Las contraseñas nuevas no coinciden.'), {
          detalles: ['Escribe la misma contraseña en «Contraseña nueva» y «Repetir contraseña nueva».'],
        });
      }
      const fallas = fallasDeClave(datos.clave_nueva || '', { minimo: 10, usuario });
      if (fallas.length) {
        throw Object.assign(
          new Error('La contraseña no cumple la política de seguridad.'),
          { detalles: fallas },
        );
      }
      await cambiarClave(datos.clave_actual, datos.clave_nueva);
      if (sesion.usuario) sesion.usuario.debe_cambiar_clave = false;
      nota('Contraseña actualizada.');
      enrutar();
    },
  });
}

function esClavePendiente(error) {
  if (!error) return false;
  const detalle = error.cuerpo && error.cuerpo.error;
  if (detalle && typeof detalle === 'object' && detalle.debe_cambiar_clave) return true;
  if (error.cuerpo && error.cuerpo.debe_cambiar_clave) return true;
  return error.codigo === 403 && /contraseña/i.test(error.message || '');
}

function pantallaClavePendiente() {
  return vistaVacia(
    'Cambia tu contraseña para continuar',
    'La contraseña con la que ingresaste está marcada para renovación. '
      + 'Hasta que la cambies, el sistema no puede cargar el resto de pantallas.',
    n('button', {
      clase: 'boton principal',
      texto: 'Cambiar contraseña',
      onClick: exigirCambioDeClave,
    }),
    { clase: 'clave-pendiente', icono: iconoVacio('llave') },
  );
}

/* Pantalla de quien entró pero todavía no tiene ningún perfil.

   Es el pendiente que deja el diseño del directorio corporativo: las cuentas nacen sin rol
   —estar en un grupo de Azure no dice qué puede hacer alguien dentro de la matriz de riesgos—
   y un administrador se lo asigna después. Entre una cosa y la otra, la persona entra y no
   tiene ninguna sección visible.

   Sin esta pantalla vería un sistema en blanco y llamaría a soporte convencida de que algo se
   rompió. Con ella sabe que su cuenta funciona, que el trámite que falta no es suyo, y a quién
   pedírselo. La diferencia entre un sistema roto y uno que está esperando es que lo diga. */
function pantallaSinPerfil() {
  return vistaVacia(
    'Tu cuenta todavía no tiene un perfil asignado',
    'Entraste correctamente: el sistema reconoce tu cuenta. Lo que falta es que un '
      + 'administrador defina qué puedes ver y hacer, y eso no se decide automáticamente por '
      + 'estar en el directorio de la entidad.\n\n'
      + 'Escríbele al administrador del sistema indicándole tu usuario. En cuanto te asigne un '
      + 'perfil, vuelve a entrar y verás tus pantallas.',
    n('button', {
      clase: 'boton principal',
      texto: 'Volver a comprobar',
      onClick: async () => {
        try {
          await recuperarSesion();
          if (sesion.permisos.length) { abrirAplicacion(); return; }
          nota('Todavía no tienes un perfil asignado.', 'alerta');
        } catch { nota('No se pudo comprobar. Vuelve a intentarlo.', 'falla'); }
      },
    }),
    { mascota: true },
  );
}

/* ── Arranque y cierre de sesión ────────────────────────────────────────── */

function abrirAplicacion() {
  document.getElementById('ingreso').style.display = 'none';
  document.getElementById('armazon').classList.add('visible');
  document.getElementById('sesion-nombre').textContent = sesion.usuario.nombre;
  document.getElementById('sesion-rol').textContent =
    (sesion.usuario.roles || []).map(r => r.nombre).join(' · ');
  const avatar = document.getElementById('sesion-avatar');
  if (avatar) {
    avatar.textContent = iniciales(sesion.usuario.nombre);
    avatar.title = `${sesion.usuario.nombre} — mi cuenta`;
    avatar.setAttribute('aria-label', `Mi cuenta: ${sesion.usuario.nombre}`);
  }
  construirRiel();
  refrescarAvisos();
  clearInterval(temporizadorAvisos);
  temporizadorAvisos = setInterval(refrescarAvisos, 120000);
  enrutar();
}

/* ── Menú de la cuenta, en el círculo del membrete ────────────────────────
   Se cierra al pulsar fuera, con Escape y al elegir una opción. Las tres vías hacen falta:
   sin la primera el menú se queda abierto estorbando, sin la segunda no hay salida por
   teclado, y sin la tercera queda abierto sobre la pantalla que se acaba de abrir. */

const botonCuenta = document.getElementById('sesion-avatar');
const menuCuenta = document.getElementById('cuenta-menu');

function cerrarMenuCuenta() {
  if (!menuCuenta || menuCuenta.hidden) return;
  menuCuenta.hidden = true;
  if (botonCuenta) botonCuenta.setAttribute('aria-expanded', 'false');
}

function alternarMenuCuenta() {
  if (!menuCuenta) return;
  const abierto = !menuCuenta.hidden;
  if (abierto) {
    cerrarMenuCuenta();
    return;
  }
  menuCuenta.hidden = false;
  if (botonCuenta) botonCuenta.setAttribute('aria-expanded', 'true');
  const primera = menuCuenta.querySelector('.cuenta-opcion');
  if (primera) primera.focus();
}

if (botonCuenta && menuCuenta) {
  botonCuenta.addEventListener('click', evento => {
    evento.stopPropagation();
    alternarMenuCuenta();
  });
  /* Al pulsar fuera. Se escucha en el documento y se comprueba que el clic no haya caído
     dentro del propio menú ni en el botón que lo abre. */
  document.addEventListener('click', evento => {
    if (menuCuenta.hidden) return;
    if (menuCuenta.contains(evento.target) || botonCuenta.contains(evento.target)) return;
    cerrarMenuCuenta();
  });
  document.addEventListener('keydown', evento => {
    if (evento.key === 'Escape' && !menuCuenta.hidden) {
      cerrarMenuCuenta();
      botonCuenta.focus();
    }
  });
  /* Al elegir una opción. El enlace navega por su cuenta; solo hay que retirar el menú. */
  menuCuenta.addEventListener('click', evento => {
    if (evento.target.closest('.cuenta-opcion')) cerrarMenuCuenta();
  });
}

function iniciales(nombre) {
  const partes = String(nombre || '').trim().split(/\s+/).filter(Boolean);
  if (!partes.length) return '—';
  if (partes.length === 1) return partes[0].slice(0, 2).toUpperCase();
  return (partes[0][0] + partes[partes.length - 1][0]).toUpperCase();
}

function cerrarAplicacion() {
  cerrarMenuCuenta();
  clearInterval(temporizadorAvisos);
  document.getElementById('armazon').classList.remove('visible');
  document.getElementById('ingreso').style.display = '';
  document.getElementById('usuario').focus();
}

document.getElementById('salir').addEventListener('click', async () => {
  await salir();
  location.hash = '';
  cerrarAplicacion();
});

/* Durante el arranque no hay sesión que expirar: si la recuperación falla es
   simplemente la primera visita, y anunciar una expiración sería confuso. */
let arrancando = true;

window.addEventListener('sgr:sin-sesion', evento => {
  if (arrancando) return;
  cerrarAplicacion();
  vaciar(avisoIngreso);

  /* Se dice por qué se cerró. «La sesión expiró» sin más parece un fallo del sistema; saber
     que fue por inactividad, y que es una medida deliberada, cambia por completo cómo se lee. */
  const porInactividad = Boolean(evento && evento.detail && evento.detail.porInactividad);
  avisoIngreso.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
    n('div', { estilo: 'font-weight:600;margin-bottom:3px',
               texto: porInactividad
                 ? 'La sesión se cerró por inactividad'
                 : 'La sesión ya no está activa' }),
    n('div', { texto: porInactividad
      ? 'Es una medida de seguridad: el sistema cierra la sesión cuando pasa un rato sin '
        + 'actividad, para que nadie pueda usar tu pantalla si te alejas del equipo. Ingresa '
        + 'de nuevo para continuar.'
      : 'Expiró, se cerró desde otro equipo, o cambiaste tu contraseña. Ingresa de nuevo.' }),
  ]));
});

/* ── Riel ───────────────────────────────────────────────────────────────── */

function construirRiel() {
  const riel = document.getElementById('riel');
  vaciar(riel);
  let grupoPendiente = null;

  /* Sin ningún permiso, el menú queda vacío salvo por «Mis pendientes», que no lleva permiso
     asociado. Mostrar ese único enlace a quien todavía no tiene perfil sería peor que no
     mostrar nada: sugiere que el sistema cargó bien y que esa es toda su cuenta, cuando lo
     que pasa es que falta un trámite. Se deja el riel en blanco y habla la pantalla. */
  if (!sesion.permisos.length) return;

  for (const seccion of SECCIONES) {
    if (seccion.grupo) { grupoPendiente = seccion.grupo; continue; }
    if (seccion.permiso && !puede(seccion.permiso)) continue;
    if (grupoPendiente) {
      riel.appendChild(n('div', { clase: 'grupo', texto: grupoPendiente }));
      grupoPendiente = null;
    }
    riel.appendChild(n('a', {
      href: '#/' + seccion.ruta,
      datos: { ruta: seccion.ruta },
      onClick: () => document.getElementById('barra-lateral').classList.remove('abierto'),
    }, [
      n('span', { texto: seccion.titulo }),
      n('span', { clase: 'conteo', datos: { conteo: seccion.ruta } }),
    ]));
  }
}

function marcarActivo(ruta) {
  const raiz = ruta.split('/')[0];
  document.querySelectorAll('#riel a').forEach(a =>
    a.classList.toggle('activo', a.dataset.ruta === raiz));
}

/* ── Menú en pantalla estrecha ─────────────────────────────────────────────
   Se abre con ☰ y se cierra de cuatro formas: la cruz del propio menú, pulsar el velo, elegir
   una sección y Escape. Antes solo se alternaba con ☰, que queda tapado por el menú abierto:
   una vez abierto no había forma visible de cerrarlo. */

const rielLateral = document.getElementById('barra-lateral');
const veloRiel = document.getElementById('velo-riel');

function cerrarRiel() {
  rielLateral.classList.remove('abierto');
  if (veloRiel) veloRiel.hidden = true;
}

function alternarRiel() {
  const abierto = rielLateral.classList.toggle('abierto');
  if (veloRiel) veloRiel.hidden = !abierto;
}

document.getElementById('menu').addEventListener('click', alternarRiel);
document.getElementById('cerrar-riel').addEventListener('click', cerrarRiel);
if (veloRiel) veloRiel.addEventListener('click', cerrarRiel);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && rielLateral.classList.contains('abierto')) cerrarRiel();
});
/* Elegir una sección cierra el menú: en pantalla estrecha queda encima del contenido que se
   acaba de abrir. */
rielLateral.addEventListener('click', e => {
  if (e.target.closest('.riel-nav a')) cerrarRiel();
});

/* ── Enrutado ───────────────────────────────────────────────────────────── */

async function enrutar() {
  if (!sesion.usuario) return;
  if (sesion.usuario.debe_cambiar_clave) {
    pintar(pantallaClavePendiente());
    return;
  }
  /* Sin ningún permiso no hay ninguna sección que dibujar, así que se corta acá en vez de
     dejar que el enrutador termine en «esa pantalla no existe», que sería cierto y además
     inútil. Se comprueba sobre los permisos efectivos y no sobre los roles: un rol que
     existiera sin ningún permiso dejaría el mismo sistema vacío. */
  if (!sesion.permisos.length) {
    pintar(pantallaSinPerfil());
    return;
  }
  /* La dirección puede traer filtros —«#/riesgos?valoracion=Inaceptable»— para que una cifra
     del tablero lleve al listado ya acotado a lo que esa cifra cuenta. Se separan antes de
     resolver la ruta, y llegan a la pantalla como un objeto. */
  const completa = location.hash.replace(/^#\/?/, '') || 'tablero';
  const corte = completa.indexOf('?');
  const ruta = corte === -1 ? completa : completa.slice(0, corte);
  const filtros = corte === -1
    ? {}
    : Object.fromEntries(new URLSearchParams(completa.slice(corte + 1)).entries());
  marcarActivo(ruta);

  const detalle = DETALLES.map(d => ({ d, m: ruta.match(d.patron) })).find(x => x.m);
  const seccion = SECCIONES.find(s => s.ruta === ruta);

  const destino = detalle ? detalle.d : seccion;
  if (!destino) {
    pintar(n('div', { clase: 'vacio' }, [
      n('div', { clase: 'titular', texto: 'Esa pantalla no existe.' }),
      n('div', { texto: 'Elige una sección del menú de la izquierda.' }),
    ]));
    return;
  }
  if (destino.permiso && !puede(destino.permiso)) {
    pintar(n('div', { clase: 'vacio' }, [
      n('div', { clase: 'titular', texto: 'No tienes acceso a esta sección.' }),
      n('div', { texto: 'Tu perfil no incluye el permiso necesario. Consulta al administrador.' }),
    ]));
    return;
  }

  vaciar(lienzo());
  lienzo().appendChild(cargando());
  try {
    const nodo = await destino.dibujar(detalle ? detalle.m : filtros);
    pintar(nodo);
  } catch (error) {
    if (esClavePendiente(error)) {
      pintar(pantallaClavePendiente());
      return;
    }
    pintar(vistaVacia(
      'No se pudo cargar la pantalla.',
      (error && error.message) || 'Revisa la conexión e inténtalo de nuevo.',
      n('button', { clase: 'boton', texto: 'Reintentar', onClick: enrutar }),
      { icono: iconoVacio('aviso') },
    ));
  }
}

function pintar(nodo) {
  vaciar(lienzo());
  if (nodo) lienzo().appendChild(nodo);
  lienzo().scrollTo?.({ top: 0 });
  window.scrollTo({ top: 0 });
}

window.addEventListener('hashchange', enrutar);

/* Permite que una vista se refresque a sí misma tras guardar algo */
window.addEventListener('sgr:recargar', enrutar);
export function recargar() { window.dispatchEvent(new CustomEvent('sgr:recargar')); }

/* ── Contexto del membrete ──────────────────────────────────────────────── */

/* Se arma con nodos y textContent, no con innerHTML: aunque estos dos valores hoy vengan
   del archivo de configuración y no de la base, asignar texto ajeno como HTML es un patrón
   que se convierte en inyección en cuanto alguien cambie de dónde sale el dato. */
/* Logotipo y textos del membrete. Si la entidad no cargó nada, el membrete queda tal como
   está definido en el armazón: esta función solo reemplaza lo que exista. */
api.obtener('/api/apariencia').then(apariencia => {
  const textos = apariencia.texto || {};
  const sigla = document.getElementById('sigla-membrete');
  const sufijo = document.getElementById('sufijo-membrete');
  if (sigla && textos.sigla) sigla.textContent = textos.sigla;
  if (sufijo && textos.sufijo) sufijo.textContent = textos.sufijo;
}).catch(() => {});

/* La versión que está corriendo, en la barra lateral.

   No es adorno: cuando un arreglo «no funciona», la primera pregunta es si el código nuevo
   llegó a ejecutarse, y responderla obligaba a revisar archivos en el servidor. Acá se lee. */
fetch('/api/estado').then(r => r.json()).then(estado => {
  const marca = document.getElementById('version-sistema');
  if (marca && estado.version) marca.textContent = `v${estado.version}`;
}).catch(() => {});

fetch('/api/apariencia/logo', { credentials: 'same-origin' }).then(respuesta => {
  if (respuesta.status !== 200) return;
  const imagen = document.getElementById('logo-membrete');
  const sigla = document.getElementById('sigla-membrete');
  if (!imagen) return;
  imagen.src = `/api/apariencia/logo?v=${Date.now()}`;
  imagen.hidden = false;
  if (sigla) sigla.hidden = true;
}).catch(() => {});

api.obtener('/api/estado').then(estado => {
  /* Las marcas de tiempo de la API son instantes UTC. La zona en que se muestran la define
     la entidad y no el equipo de quien mira: la hora de un asiento de auditoría no puede
     depender de cómo tenga configurado el reloj el usuario que abre la pantalla. */
  fijarZona(estado.zona_horaria);

  const destino = document.getElementById('titulo-contexto');
  if (!destino) return;
  const miga = document.createElement('span');
  miga.className = 'miga';
  const entidad = document.createElement('b');
  entidad.textContent = estado.entidad || '';
  const sep = document.createElement('span');
  sep.className = 'miga-sep';
  sep.textContent = '/';
  /* El membrete lleva la entidad y el nombre del sistema, y nada más. La referencia
     metodológica vive en Administración → Metodología y en la portada de los reportes: en
     una barra que se ve en todas las pantallas solo estorba. */
  const sistema = document.createElement('span');
  sistema.className = 'miga-suave';
  sistema.textContent = 'Sistema de Gestión de Riesgos';
  miga.append(entidad, sep, sistema);
  destino.replaceChildren(miga);
}).catch(() => {});

/* ── Bandeja de avisos ──────────────────────────────────────────────────── */

let temporizadorAvisos = null;
const cajon = document.getElementById('cajon-avisos');

document.getElementById('campana').addEventListener('click', () => {
  cajon.classList.toggle('abierto');
  if (cajon.classList.contains('abierto')) refrescarAvisos();
});
document.getElementById('cerrar-avisos').addEventListener('click', () =>
  cajon.classList.remove('abierto'));

document.getElementById('leer-todos').addEventListener('click', async () => {
  try {
    const r = await api.crear('/api/notificaciones/leer-todas');
    nota(r.mensaje);
    refrescarAvisos();
  } catch (error) { notaError(error); }
});

async function refrescarAvisos() {
  if (!sesion.usuario) return;
  try {
    const [contador, avisos] = await Promise.all([
      /* Sondeo: la campana se refresca sola cada dos minutos y eso no es actividad de la
         persona. Si contara como actividad, la sesión no expiraría nunca. */
      api.sondear('/api/notificaciones/contador'),
      api.sondear('/api/notificaciones', { limite: 40 }),
    ]);

    const marca = document.getElementById('marca-avisos');
    marca.textContent = contador.sin_leer > 99 ? '99+' : String(contador.sin_leer || '');
    marca.hidden = !contador.sin_leer;

    const lista = document.getElementById('lista-avisos');
    vaciar(lista);

    if (!avisos.length) {
      lista.appendChild(n('div', { clase: 'vacio' }, [
        n('div', { clase: 'titular', texto: 'Nada pendiente de avisar.' }),
        n('div', { texto: 'Aquí aparecerán los vencimientos y los indicadores en alerta.' }),
      ]));
      return;
    }

    for (const aviso of avisos) {
      lista.appendChild(n('div', {
        clase: `aviso ${aviso.criticidad.toLowerCase()}${aviso.leida ? '' : ' sin-leer'}`,
        onClick: () => abrirAviso(aviso),
      }, [
        n('div', { clase: 'asunto', texto: aviso.titulo }),
        n('div', { clase: 'detalle', texto: aviso.mensaje }),
        n('div', { clase: 'cuando', texto: haceCuanto(aviso.creado_en) }),
      ]));
    }
  } catch { /* sin sesión o servidor caído: el propio cliente ya avisa */ }
}

const DESTINO_POR_ENTIDAD = {
  riesgo: id => `#/riesgos/${id}`,
  kri: id => `#/indicadores/${id}`,
  plan_accion: () => '#/planes',
  control: () => '#/controles',
  evento_riesgo: () => '#/eventos',
};

async function abrirAviso(aviso) {
  if (!aviso.leida) {
    try { await api.crear(`/api/notificaciones/${aviso.id}/leer`); refrescarAvisos(); } catch {}
  }
  const destino = DESTINO_POR_ENTIDAD[aviso.entidad];
  if (destino && aviso.entidad_id) {
    cajon.classList.remove('abierto');
    location.hash = destino(aviso.entidad_id);
  }
}

export { refrescarAvisos };

/* ── Inicio ─────────────────────────────────────────────────────────────── */

(async function iniciar() {
  try {
    await recuperarSesion();
    abrirAplicacion();
  } catch {
    /* No hay sesión: se muestra el ingreso. El botón de Microsoft y el mensaje que traiga la
       vuelta de Entra se resuelven acá, y no antes, porque si la sesión estaba viva no hay
       ninguna pantalla de ingreso donde ponerlos. */
    iniciarAmbiente();
    await prepararIngresoCorporativo();
    atenderRetornoDeMicrosoft();
    /* El foco va al formulario SOLO si está a la vista: con Microsoft disponible el
       formulario nace replegado, y enfocar un campo oculto hace que el navegador salte a un
       sitio que nadie ve. */
    const campoUsuario = document.getElementById('usuario');
    const formaIngreso = document.getElementById('forma-ingreso');
    if (!RETORNO_ENTRA.get('acceso') && campoUsuario && !formaIngreso?.hidden) {
      campoUsuario.focus();
    }
  } finally {
    arrancando = false;
  }
})();
