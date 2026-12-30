/* Roles propios y registro de actividad.

   El constructor de roles pregunta lo que el administrador realmente decide —qué puede ver
   y qué puede modificar cada perfil, pantalla por pantalla— en lugar de mostrarle treinta y
   tres permisos cuyo efecto no es obvio. Los permisos resultantes se muestran igual, para
   quien quiera revisarlos, pero no son la forma de trabajar.

   El registro de actividad y la pista de auditoría responden preguntas distintas y por eso
   son dos pantallas: la auditoría dice qué cambió y de qué valor a qué valor; la actividad
   dice qué hizo cada persona, incluidas las consultas y las descargas, que no cambian nada
   y son justamente por donde se fuga la información. */

import { api, puede } from '../api.js';
import {
  area, campo, cargando, chip, confirmar, cuadro, cuadroRemoto, dialogo, dialogoForma,
  entrada, entero, fecha,
  fechaHora, lista, n, nota, notaError, reparto, tarjeta,
} from '../ui.js';

/* ══════════════════════════════════════════════════════════════════════════
   ROLES PROPIOS
   ══════════════════════════════════════════════════════════════════════════ */

/* Cuatro niveles y no tres. «Registro» está entre lectura y escritura porque son cosas
   distintas: reportar el avance de un plan o registrar la medición de un indicador añade
   información, mientras que editarlos cambia lo que ya se registró.

   Sin ese nivel, para que alguien pudiera decir «cómo va mi plan» había que darle también la
   posibilidad de cambiarle el alcance y las fechas. */
const NIVELES = [
  { valor: 'ninguno', texto: 'Sin acceso' },
  { valor: 'lectura', texto: 'Solo lectura' },
  { valor: 'registro', texto: 'Registro — añade sin modificar' },
  { valor: 'escritura', texto: 'Lectura y escritura' },
];

export function panelRoles() {
  const zona = n('div');
  const puedeAdmin = puede('usuario:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const [roles, pantallas] = await Promise.all([
      api.obtener('/api/admin/roles'),
      api.obtener('/api/admin/pantallas'),
    ]);

    const nuevo = puedeAdmin
      ? n('button', {
          clase: 'boton principal menudo', texto: 'Crear rol propio',
          onClick: () => formaRol(null, pantallas, cargar),
        })
      : null;

    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Un rol se define por pantallas, no por permisos' }),
        n('div', { texto: 'Para cada pantalla se decide si el perfil no la ve, solo la '
                        + 'consulta, o también puede modificar. Una pantalla sin acceso '
                        + 'tampoco aparece en el menú de ese usuario, y en las que son de '
                        + 'solo lectura no se muestra ningún botón que modifique.' }),
      ]),

      tarjeta('Roles del sistema', cuadro([
        { titulo: 'Rol', celda: r => n('div', {}, [
            n('div', { estilo: 'font-weight:600', texto: r.nombre }),
            n('span', { clase: 'sub', texto: r.descripcion || '' }),
          ]) },
        { titulo: 'Puede registrar', celda: r => (r.alcance?.registro || []).length
            ? n('div', { clase: 'chips' },
                r.alcance.registro.map(x => chip(x, 'bajo')))
            : n('span', { clase: 'sub', texto: '—' }) },
        { titulo: 'Puede modificar', celda: r => (r.alcance?.escritura || []).length
            ? n('div', { estilo: 'display:flex;gap:4px;flex-wrap:wrap' },
                r.alcance.escritura.map(x => chip(x, 'marca')))
            : n('span', { clase: 'ayuda', texto: 'Nada' }) },
        { titulo: 'Solo consulta', celda: r => (r.alcance?.lectura || []).length
            ? n('div', { estilo: 'display:flex;gap:4px;flex-wrap:wrap' },
                r.alcance.lectura.map(x => n('span', { clase: 'chip neutro', texto: x })))
            : n('span', { clase: 'ayuda', texto: '—' }) },
        { titulo: 'Permisos', clase: 'cifra centro', celda: r => entero(r.permisos.length) },
        { titulo: 'Origen', clase: 'centro',
          celda: r => n('div', {}, [
            r.del_sistema ? chip('Base del sistema', 'marca') : chip('Propio', 'neutro'),
            !r.editable
              ? n('span', { clase: 'sub', title: r.motivo_no_editable,
                            texto: 'no editable' })
              : null,
          ]) },
        { titulo: '', clase: 'derecha', celda: r => n('div', {
            estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
            n('button', { clase: 'boton menudo', texto: 'Ver detalle',
                          onClick: () => verRol(r, pantallas) }),
            puedeAdmin && r.editable ? n('button', {
              clase: 'boton menudo', texto: 'Editar',
              title: 'Modificar el alcance de este rol',
              onClick: () => formaRol(r, pantallas, cargar, false),
            }) : null,
            puedeAdmin ? n('button', {
              clase: 'boton menudo', texto: 'Duplicar',
              title: r.editable
                ? 'Crear un rol nuevo con el mismo alcance'
                : r.motivo_no_editable,
              onClick: () => formaRol(r, pantallas, cargar, true),
            }) : null,
            puedeAdmin && !r.del_sistema ? n('button', {
              clase: 'boton menudo peligro', texto: 'Eliminar',
              onClick: () => eliminarRol(r, cargar),
            }) : null,
          ]) },
      ], roles, { accion: nuevo }), nuevo, true),

      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px', texto: 'Dos roles no se editan' }),
        n('div', { texto: 'El rol que administra usuarios y roles está protegido: si se le '
                        + 'quitara ese permiso, nadie podría devolvérselo y la única salida '
                        + 'sería borrar la base de datos.' }),
        n('div', { estilo: 'margin-top:5px',
                   texto: 'Y nadie puede editar un rol que él mismo tiene. Es separación de '
                        + 'funciones: si pudieras editar tu propio perfil, podrías ampliarte '
                        + 'los permisos y el registro mostraría una operación autorizada. '
                        + 'Pídele el cambio a otro administrador.' }),
      ]),
    ]));
  }

  cargar();
  return zona;
}

/* ── Constructor de roles ───────────────────────────────────────────────── */

function formaRol(rol, catalogo, alTerminar, duplicando = false) {
  const esNuevo = !rol || duplicando;
  const seleccion = { ...(rol?.pantallas || {}) };
  for (const p of catalogo.pantallas) {
    if (!seleccion[p.clave]) seleccion[p.clave] = 'ninguno';
  }

  const resumen = n('div', { clase: 'aviso-forma dato', estilo: 'margin-top:4px' });

  function refrescarResumen() {
    const escritura = catalogo.pantallas.filter(p => seleccion[p.clave] === 'escritura');
    const lectura = catalogo.pantallas.filter(p => seleccion[p.clave] === 'lectura');
    resumen.replaceChildren(
      n('div', { estilo: 'font-weight:600;margin-bottom:5px', texto: 'Alcance del rol' }),
      n('div', {}, [
        n('b', { texto: 'Puede modificar: ' }),
        n('span', { texto: escritura.length
          ? escritura.map(p => p.nombre).join(', ') : 'nada' }),
      ]),
      n('div', { estilo: 'margin-top:3px' }, [
        n('b', { texto: 'Solo consulta: ' }),
        n('span', { texto: lectura.length ? lectura.map(p => p.nombre).join(', ') : 'nada' }),
      ]),
      escritura.length === 0 && lectura.length === 0
        ? n('div', { estilo: 'margin-top:6px;color:var(--rojo)',
                     texto: 'Un rol sin ningún acceso dejaría al usuario sin pantallas.' })
        : null,
    );
  }

  /* Una fila por pantalla, con los tres niveles como botones: se ve de un golpe
     el alcance completo del perfil, que es lo que hay que revisar antes de guardar. */
  const filas = catalogo.pantallas.map(pantalla => {
    const botones = NIVELES
      .filter(nivel => nivel.valor !== 'escritura' || pantalla.admite_escritura)
      .map(nivel => n('button', {
        type: 'button',
        clase: 'boton menudo' + (seleccion[pantalla.clave] === nivel.valor ? ' principal' : ''),
        datos: { nivel: nivel.valor },
        texto: nivel.texto,
      }));

    const grupo = n('div', { estilo: 'display:flex;gap:5px;flex-wrap:wrap' }, botones);
    botones.forEach(boton => boton.addEventListener('click', () => {
      seleccion[pantalla.clave] = boton.dataset.nivel;
      botones.forEach(b => b.classList.toggle('principal', b.dataset.nivel === boton.dataset.nivel));
      refrescarResumen();
    }));

    return n('div', { clase: 'fila-pantalla' }, [
      n('div', {}, [
        n('div', { estilo: 'font-weight:600;font-size:13px', texto: pantalla.nombre }),
        n('span', { clase: 'sub', texto: pantalla.descripcion }),
        !pantalla.admite_escritura
          ? n('span', { clase: 'sub', texto: 'Esta pantalla solo admite consulta.' })
          : null,
      ]),
      grupo,
    ]);
  });

  refrescarResumen();

  dialogoForma({
    titulo: esNuevo
      ? (duplicando ? `Crear un rol a partir de «${rol.nombre}»` : 'Crear un rol propio')
      : `Editar el rol «${rol.nombre}»`,
    ancho: true,
    etiquetaGuardar: esNuevo ? 'Crear rol' : 'Guardar cambios',
    campos: [
      duplicando
        ? n('p', { clase: 'aviso-forma alerta',
                   texto: `Se creará un rol nuevo con el alcance que definas, partiendo de `
                        + `«${rol.nombre}». El original queda intacto.`
                        + (rol.motivo_no_editable ? ` ${rol.motivo_no_editable}` : '') })
        : null,
      campo('Nombre del rol', entrada('nombre', {
        valor: duplicando ? `${rol.nombre} (adaptado)` : (rol?.nombre || ''), requerido: true,
      }), 'Como aparecerá al asignar el perfil a un usuario.'),
      campo('Descripción', area('descripcion', { valor: rol?.descripcion || '' }),
        'Para qué sirve este perfil y a quién se le asigna.'),
      n('div', { clase: 'rotulo', estilo: 'margin:18px 0 8px',
                 texto: 'Acceso pantalla por pantalla' }),
      n('div', { clase: 'pantallas-rol' }, filas),
      resumen,
    ],
    alGuardar: async datos => {
      datos.pantallas = seleccion;
      if (esNuevo) {
        const creado = await api.crear('/api/admin/roles', datos);
        nota(`Rol «${creado.nombre}» creado con ${creado.permisos.length} permiso(s).`);
      } else {
        await api.ajustar(`/api/admin/roles/${rol.id}`, datos);
        nota(`Rol «${datos.nombre || rol.nombre}» actualizado.`);
      }
      if (alTerminar) await alTerminar();
    },
  });
}

function verRol(rol, catalogo) {
  const porClave = Object.fromEntries(catalogo.pantallas.map(p => [p.clave, p]));
  const filas = Object.entries(rol.pantallas || {}).map(([clave, nivel]) => ({
    nombre: porClave[clave]?.nombre || clave, nivel,
  }));

  dialogo({
    titulo: rol.nombre,
    ancho: true,
    contenido: n('div', {}, [
      rol.descripcion ? n('p', { texto: rol.descripcion }) : null,
      cuadro([
        { titulo: 'Pantalla', celda: f => f.nombre },
        { titulo: 'Acceso', clase: 'centro', celda: f => f.nivel === 'escritura'
            ? chip('Lectura y escritura', 'marca')
            : f.nivel === 'lectura' ? n('span', { clase: 'chip neutro', texto: 'Solo lectura' })
            : n('span', { clase: 'ayuda', texto: 'Sin acceso' }) },
      ], filas),
      n('div', { clase: 'rotulo', estilo: 'margin:18px 0 8px',
                 texto: `Permisos que otorga · ${rol.permisos.length}` }),
      n('div', { estilo: 'display:flex;gap:5px;flex-wrap:wrap' },
        rol.permisos.map(p => n('span', { clase: 'chip neutro', texto: p }))),
    ]),
  });
}

async function eliminarRol(rol, alTerminar) {
  if (!await confirmar({
    titulo: `Eliminar el rol «${rol.nombre}»`,
    mensaje: 'Si algún usuario lo tiene asignado, la operación se rechazará: primero hay que '
           + 'reasignar esos usuarios a otro perfil.',
    etiqueta: 'Eliminar', peligro: true,
  })) return;
  try {
    await api.borrar(`/api/admin/roles/${rol.id}`);
    nota(`Rol «${rol.nombre}» eliminado.`);
    await alTerminar();
  } catch (error) { notaError(error); }
}

/* ══════════════════════════════════════════════════════════════════════════
   REGISTRO DE ACTIVIDAD
   ══════════════════════════════════════════════════════════════════════════ */

const TONO_NATURALEZA = {
  escritura: 'marca',
  descarga: 'moderado',
  seguridad: 'muyalto',
  configuracion: 'moderado',
  acceso: 'neutro',
  lectura: 'neutro',
  sistema: 'neutro',
};

export function panelActividad() {
  const filtros = { usuario: '', naturaleza: '', operacion: '', solo_denegadas: '', limite: 300 };
  const zona = n('div');
  const cabecera = n('div');

  const barra = n('div', { clase: 'filtros' }, [
    campo('Usuario', entrada('usuario', { pista: 'Nombre de usuario' })),
    campo('Naturaleza', lista('naturaleza', [
      { valor: 'lectura', texto: 'Consultas' },
      { valor: 'escritura', texto: 'Modificaciones' },
      { valor: 'descarga', texto: 'Descargas' },
      { valor: 'acceso', texto: 'Accesos' },
      { valor: 'seguridad', texto: 'Seguridad' },
      { valor: 'configuracion', texto: 'Configuración' },
    ], '', { vacio: 'Todas' })),
    campo('Operación', entrada('operacion', { pista: 'Texto de la operación' })),
    campo('Ver', lista('vista', [{ valor: 'denegadas', texto: 'Solo accesos denegados' }], '',
      { vacio: 'Todo' })),
  ]);
  barra.querySelectorAll('select, input').forEach(control =>
    control.addEventListener('change', () => {
      if (control.name === 'vista') filtros.solo_denegadas = control.value === 'denegadas';
      else filtros[control.name] = control.value;
      cargar();
    }));

  async function cargar() {
    zona.replaceChildren(cargando());
    // Solo el resumen se pide entero: son cifras agregadas, no filas. El detalle lo pide la
    // tabla por tramos, que es la parte que crece sin techo.
    const resumen = await api.obtener('/api/actividad/resumen', { dias: 7 });

    const cfg = resumen.configuracion;
    cabecera.replaceChildren(n('div', {}, [
      !cfg.habilitado
        ? n('div', { clase: 'aviso-forma alerta',
                     texto: 'El registro de actividad está desactivado en el archivo .env. '
                          + 'Mientras lo esté, el sistema no anota lo que hace cada usuario.' })
        : null,
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: entero(resumen.operaciones) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Operaciones en 7 días' }),
          n('div', { clase: 'nota',
                     texto: `Se conservan ${entero(cfg.retencion_dias)} días` }),
        ]),
        n('div', { clase: 'cifrero' + (resumen.descargas ? ' aviso' : '') }, [
          n('div', { clase: 'valor', texto: entero(resumen.descargas) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Descargas completadas' }),
          n('div', { clase: 'nota',
                     texto: 'Información que salió del sistema'
                          + (resumen.descargas_denegadas
                              ? `. ${entero(resumen.descargas_denegadas)} intento(s) denegado(s).`
                              : '') }),
        ]),
        n('div', { clase: 'cifrero' + (resumen.accesos_denegados ? ' alerta' : ' calma') }, [
          n('div', { clase: 'valor', texto: entero(resumen.accesos_denegados) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Accesos denegados' }),
          n('div', { clase: 'nota', texto: 'Intentos sin el permiso necesario' }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: entero(Object.keys(resumen.por_usuario).length) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Usuarios activos' }),
        ]),
      ]),
      n('div', { clase: 'rejilla c3', estilo: 'margin-bottom:18px' }, [
        tarjeta('Por usuario', reparto(resumen.por_usuario)),
        tarjeta('Por naturaleza', reparto(resumen.por_naturaleza)),
        tarjeta('Operaciones más frecuentes', reparto(resumen.por_operacion)),
      ]),
    ]));

    zona.replaceChildren(tarjeta(
      'Operaciones registradas',
      cuadroRemoto([
        { titulo: 'Cuándo', clase: 'cifra', celda: r => fechaHora(r.creado_en) },
        { titulo: 'Usuario', celda: r => r.usuario_texto
            ? n('button', {
                clase: 'boton menudo', texto: r.usuario_texto,
                title: 'Ver toda la actividad de esta cuenta',
                onClick: () => verUsuario(r.usuario_texto),
              })
            : n('span', { clase: 'ayuda', texto: 'sin sesión' }) },
        { titulo: 'Operación', celda: r => r.operacion || '—' },
        { titulo: 'Naturaleza', clase: 'centro',
          celda: r => chip(r.naturaleza, TONO_NATURALEZA[r.naturaleza] || 'neutro') },
        { titulo: 'Resultado', clase: 'centro',
          celda: r => r.estado_http >= 400
            ? chip(String(r.estado_http), r.estado_http < 500 ? 'moderado' : 'muyalto')
            : n('span', { clase: 'ayuda cifra', texto: String(r.estado_http) }) },
        { titulo: 'Filtros usados', celda: r => r.consulta
            ? n('span', { clase: 'sub cifra', texto: decodeURIComponent(r.consulta) })
            : '—' },
        { titulo: 'Origen', clase: 'cifra', celda: r => r.origen_ip || '—' },
        { titulo: 'ms', clase: 'cifra derecha', celda: r => entero(r.duracion_ms) },
      ], tramo => api.obtener('/api/actividad', { ...filtros, ...tramo }), {
        vacio: 'No hay actividad que coincida con los filtros.',
      }), null, true));
  }

  cargar();
  return n('div', {}, [
    n('div', { clase: 'aviso-forma dato' }, [
      n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                 texto: 'Qué registra esta pantalla y qué no' }),
      n('div', { texto: 'Anota toda operación de cada usuario, incluidas las consultas y las '
                      + 'descargas. La pista de auditoría, en la pestaña anterior, guarda en '
                      + 'cambio el antes y el después de cada modificación. Las dos hacen '
                      + 'falta: una fuga de información no deja rastro en la auditoría, '
                      + 'porque no modifica nada.' }),
      n('div', { estilo: 'margin-top:6px',
                 texto: 'No se guarda el contenido de lo enviado, solo la ruta, los filtros '
                      + 'usados y el resultado: conservar los cuerpos de cada petición '
                      + 'duplicaría información sensible durante meses.' }),
    ]),
    cabecera,
    tarjeta(null, barra),
    zona,
  ]);
}

/* ── Actividad de una cuenta ────────────────────────────────────────────── */

async function verUsuario(usuario) {
  const caja = dialogo({
    titulo: `Actividad de ${usuario}`,
    ancho: true,
    contenido: cargando('Reuniendo la actividad de la cuenta…'),
  });

  let datos;
  try {
    datos = await api.obtener(`/api/actividad/usuario/${encodeURIComponent(usuario)}`,
                              { dias: 30 });
  } catch (error) {
    caja.querySelector('.contenido').replaceChildren(
      n('div', { clase: 'aviso-forma error',
                 texto: (error && error.message) || 'No se pudo consultar la actividad.' }));
    return;
  }

  const horas = Object.entries(datos.por_hora);
  const maximo = Math.max(1, ...horas.map(([, v]) => v));

  caja.querySelector('.contenido').replaceChildren(n('div', {}, [
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(datos.operaciones) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Operaciones en 30 días' }),
      ]),
      n('div', { clase: 'cifrero' + (datos.descargas ? ' aviso' : '') }, [
        n('div', { clase: 'valor', texto: entero(datos.descargas) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Descargas' }),
      ]),
      n('div', { clase: 'cifrero' + (datos.accesos_denegados ? ' alerta' : ' calma') }, [
        n('div', { clase: 'valor', texto: entero(datos.accesos_denegados) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Accesos denegados' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(Object.keys(datos.por_origen_ip).length) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Direcciones de origen' }),
      ]),
    ]),

    n('div', { clase: 'rotulo', estilo: 'margin-bottom:6px',
               texto: 'Reparto por hora del día' }),
    n('div', { clase: 'serie', estilo: 'height:64px' }, horas.map(([hora, total]) =>
      n('div', { clase: 'punto', title: `${hora}:00 — ${total} operación(es)` }, [
        n('i', { estilo: `height:${(total / maximo) * 100}%;background:var(--grafito)` }),
      ]))),
    n('div', { clase: 'serie-pie' }, [
      n('span', { texto: horas.length ? `${horas[0][0]}:00` : '' }),
      n('span', { texto: 'actividad fuera del horario habitual es lo que conviene mirar' }),
      n('span', { texto: horas.length ? `${horas[horas.length - 1][0]}:00` : '' }),
    ]),

    n('div', { clase: 'rejilla c2', estilo: 'margin-top:16px' }, [
      tarjeta('Qué hizo', reparto(datos.por_operacion)),
      tarjeta('Desde dónde', reparto(datos.por_origen_ip)),
    ]),

    tarjeta('Últimas operaciones', cuadro([
      { titulo: 'Cuándo', clase: 'cifra', celda: r => fechaHora(r.creado_en) },
      { titulo: 'Operación', celda: r => r.operacion || '—' },
      { titulo: 'Naturaleza', clase: 'centro',
        celda: r => chip(r.naturaleza, TONO_NATURALEZA[r.naturaleza] || 'neutro') },
      { titulo: 'Resultado', clase: 'cifra centro', celda: r => String(r.estado_http) },
    ], datos.ultimas_operaciones), null, true),
  ]));
}
