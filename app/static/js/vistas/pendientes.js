/* Mis pendientes, y la vinculación de responsables con cuentas del sistema.

   Son dos caras de lo mismo. La primera es lo que ve quien tiene que atender una gestión: sin
   ella, atar el responsable a una cuenta no cambia nada para esa persona, que seguiría
   enterándose por correo si el correo llegó.

   La segunda es la que hace que la primera tenga contenido: recorre las gestiones cuyo
   responsable está en texto libre y ofrece vincularlo a su cuenta cuando el nombre coincide. Es
   el camino para lo que ya está registrado, sin teclearlo de nuevo. */

import { api, puede, sesion } from '../api.js';
import {
  bloqueError, campo, cargando, cerrarDialogo, chip, cifrero, cuadro, dialogo,
  dialogoForma, fecha, lista, n, nota, notaError, pestanas, tarjeta, vistaVacia,
} from '../ui.js';

export async function vistaPendientes() {
  const solapas = [
    { clave: 'mios', titulo: 'Lo que tengo asignado', dibujar: panelMios },
  ];
  /* La solapa del equipo NO se ofrece a quien no tiene a nadie a cargo: una pestaña vacía
     hace pensar que falta algo. Se pregunta primero y se añade sólo si hay gente. El derecho
     nace de ser el jefe directo, la misma relación con la que el sistema ya escala los
     atrasos: quien recibe esos avisos tiene que poder mirarlo antes de que lleguen. */
  solapas.push({ clave: 'equipo', titulo: 'Mi equipo', dibujar: panelEquipo, condicional: true });

  /* La vinculación es administrativa: cambia de quién es una gestión. Quien solo consulta ve sus
     pendientes pero no reasigna los de otros. */
  if (puede('plan:editar')) {
    solapas.push({ clave: 'vincular', titulo: 'Vincular responsables', dibujar: panelVincular });
  }

  /* Se resuelve ANTES de pintar: preguntar después obligaría a redibujar las pestañas con el
     panel ya abierto, y la pestaña aparecería de golpe bajo el cursor de quien está leyendo. */
  const marco = n('div');
  (async () => {
    let hayEquipo = false;
    try {
      const datos = await api.obtener('/api/mi-equipo/pendientes');
      hayEquipo = Boolean(datos.resumen.personas);
    } catch { hayEquipo = false; }

    const visibles = solapas.filter(s => !s.condicional || hayEquipo);
    marco.replaceChildren(
      visibles.length > 1 ? pestanas(visibles) : panelMiosDirecto(),
    );
  })();

  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Mi trabajo' }),
        n('h1', { texto: 'Pendientes' }),
        n('p', { clase: 'apunte',
                 texto: 'Los riesgos, controles, indicadores y planes que están a tu cargo.' }),
      ]),
    ]),
    marco,
  ]);
}

function panelMiosDirecto() {
  const zona = n('div');
  panelMios().then(x => zona.replaceChildren(x));
  return zona;
}

/* ── Lo que tengo asignado ─────────────────────────────────────────────────── */

async function panelMios() {
  const zona = n('div');
  zona.replaceChildren(cargando('Consultando tus pendientes…'));

  let d;
  try {
    d = await api.obtener('/api/mis-pendientes');
  } catch (error) {
    zona.replaceChildren(vistaVacia('No se pudo consultar.',
      (error && error.message) || 'Inténtalo de nuevo.'));
    return zona;
  }

  if (!d.resumen.total) {
    /* Se explica POR QUÉ está vacío con los datos del propio sistema. Un «no tienes nada» a
       alguien que sí tiene gestiones no parece un defecto: parece que el sistema no sirve. */
    const g = d.diagnostico || {};
    zona.replaceChildren(n('div', {}, [
      n('div', { clase: g.con_mi_nombre_sin_vincular?.length
        ? 'aviso-forma alerta' : 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'No tienes gestiones asignadas' }),
        n('div', { texto: g.causa || 'Cuando alguien te asigne un riesgo, un control, un '
                        + 'indicador o un plan de acción, aparecerá acá.' }),
      ]),

      g.mi_nombre
        ? n('div', { clase: 'rejilla-detalle', estilo: 'margin-top:16px' }, [
            n('div', { clase: 'dato-detalle' }, [
              n('div', { clase: 'rotulo', texto: 'Tu cuenta' }),
              n('div', { texto: g.mi_nombre }),
              n('div', { clase: 'sub',
                         texto: `usuario ${g.mi_usuario} · es este nombre el que se compara` }),
            ]),
            n('div', { clase: 'dato-detalle' }, [
              n('div', { clase: 'rotulo', texto: 'Gestiones sin cuenta vinculada' }),
              n('div', { texto: String(g.gestiones_sin_vincular ?? 0) }),
            ]),
          ])
        : null,

      g.con_mi_nombre_sin_vincular?.length
        ? n('div', { estilo: 'margin-top:16px' }, [
            n('div', { clase: 'rotulo', texto: 'Estas dicen tu nombre pero no están vinculadas' }),
            n('ul', { estilo: 'margin:6px 0 0;padding-left:18px' },
              g.con_mi_nombre_sin_vincular.map(x => n('li', { texto: x }))),
          ])
        : null,

      g.nombres_escritos?.length
        ? n('div', { estilo: 'margin-top:16px' }, [
            n('div', { clase: 'rotulo',
                       texto: 'Nombres que figuran como responsables, sin cuenta vinculada' }),
            cuadro([
              { titulo: 'Nombre escrito', celda: x => x.nombre },
              { titulo: 'Gestiones', clase: 'cifra derecha',
                celda: x => String(x.gestiones) },
            ], g.nombres_escritos, {}),
            puede('plan:editar')
              ? n('p', { clase: 'ayuda', estilo: 'margin-top:10px',
                         texto: 'Vincúlalos a sus cuentas en la pestaña «Vincular '
                              + 'responsables»: el sistema sugiere la cuenta cuando el nombre '
                              + 'coincide.' })
              : n('p', { clase: 'ayuda', estilo: 'margin-top:10px',
                         texto: 'Pide a quien administra el sistema que los vincule a sus '
                              + 'cuentas.' }),
          ])
        : null,
    ]));
    return zona;
  }

  zona.replaceChildren(n('div', {}, [
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
      cifra(d.resumen.total, 'Gestiones a mi cargo'),
      cifra(d.resumen.atrasados, 'Atrasadas', '', d.resumen.atrasados ? 'alerta' : 'calma'),
      cifra(d.resumen.al_dia, 'Al día', '', 'calma'),
    ]),

    ...d.grupos.map(g => tarjeta(
      `${g.etiqueta} — ${g.cantidad}`
        + (g.atrasados ? `  ·  ${g.atrasados} atrasada(s)` : ''),
      n('div', {}, [
        cuadro([
          { titulo: 'Qué', celda: x => x.titulo },
          { titulo: 'Estado', clase: 'centro', celda: x => chip(x.estado, tono(x.estado)) },
          { titulo: 'Vence', clase: 'cifra', celda: x => x.vence ? fecha(x.vence) : '—' },
          { titulo: 'Plazo', clase: 'cifra derecha', celda: x => {
              if (x.dias === null) return '—';
              if (x.atrasado) return n('span', { clase: 'atraso',
                                                 texto: `${Math.abs(x.dias)} d de atraso` });
              return `en ${x.dias} d`;
            } },
          /* El enlace sale de la FILA, no del grupo. Con el del grupo, «Abrir» llevaba a la
             lista de indicadores y había que buscar entre cuarenta el que se acababa de
             pulsar: justo lo que una bandeja de pendientes existe para ahorrar. */
          { titulo: '', clase: 'derecha', celda: x => n('a', {
              clase: 'boton menudo', href: x.enlace || g.ruta, texto: 'Abrir' }) },
        ], g.filas, {}),
      ]),
    )),

    n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
             texto: 'Un indicador no muestra fecha de vencimiento porque su próxima medición se '
                  + 'deduce de la última y su frecuencia; eso se ve en su propia pantalla.' }),
  ]));
  return zona;
}

function cifra(valor, etiqueta, apunte = '', tono_ = '') {
  return n('div', { clase: 'cifrero ' + tono_ }, [
    n('div', { clase: 'valor', texto: String(valor) }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
    apunte ? n('div', { clase: 'nota', texto: apunte }) : null,
  ]);
}

function tono(estado) {
  const t = String(estado || '').toLowerCase();
  if (/inacept|cr[íi]tic|alto/.test(t)) return 'alto';
  if (/modera|medio|ámbar|ambar/.test(t)) return 'moderado';
  if (/acept|bajo|vigente|cerrad/.test(t)) return 'bajo';
  return 'neutro';
}

/* ── Vincular responsables con cuentas ────────────────────────────────────── */

async function panelVincular() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Buscando responsables sin cuenta vinculada…'));
    let huecos;
    let asignables;
    try {
      [huecos, asignables] = await Promise.all([
        api.obtener('/api/asignaciones/huecos'),
        api.obtener('/api/asignaciones/asignables'),
      ]);
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo consultar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }

    const r = huecos.resumen;
    const conSugerencia = huecos.grupos.reduce(
      (total, g) => total + g.registros.filter(x => x.cuenta_sugerida).length, 0);

    zona.replaceChildren(n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'Una gestión cuyo responsable está solo en texto queda documentada, pero '
                    + 'esa persona no puede verla al entrar ni recibir los recordatorios. Acá se '
                    + 'vinculan a su cuenta.' }),

      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:14px' }, [
        cifra(r.gestiones, 'Gestiones en total'),
        cifra(r.con_cuenta_vinculada, 'Con cuenta vinculada', '', 'calma'),
        cifra(r.sin_cuenta, 'Solo con texto', '', r.sin_cuenta ? 'aviso' : 'calma'),
        cifra(`${r.cobertura_pct} %`, 'Cobertura', '',
              r.cobertura_pct < 80 ? 'aviso' : 'calma'),
      ]),

      n('p', { clase: 'aviso-forma dato', texto: huecos.nota }),

      conSugerencia
        ? n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:12px' }, [
            n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                       texto: `${conSugerencia} gestión(es) con cuenta sugerida` }),
            n('div', { texto: 'El nombre escrito coincide con una cuenta del sistema. Puedes '
                            + 'vincularlas de una vez.' }),
            n('button', {
              clase: 'boton principal', estilo: 'margin-top:10px',
              texto: 'Vincular todas las sugeridas',
              onClick: () => vincularSugeridas(huecos, cargar),
            }),
          ])
        : null,

      ...(huecos.grupos.length
        ? huecos.grupos.map(g => tarjeta(`${g.etiqueta} — ${g.cantidad} sin vincular`,
            cuadro([
              { titulo: 'Qué', celda: x => x.titulo },
              { titulo: 'Responsable en texto', celda: x => x.responsable_texto || '—' },
              { titulo: 'Correo', clase: 'centro', celda: x => x.tiene_correo
                  ? chip('Tecleado', 'moderado') : chip('Sin correo', 'alto') },
              { titulo: 'Cuenta sugerida', celda: x => x.cuenta_sugerida
                  ? n('span', { clase: 'perfil-marca',
                                texto: x.cuenta_sugerida.nombre })
                  : n('span', { clase: 'sub', texto: 'ninguna coincide' }) },
              { titulo: '', clase: 'derecha', celda: x => n('div', {
                  estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
                  x.cuenta_sugerida
                    ? n('button', {
                        clase: 'boton menudo', texto: 'Vincular',
                        title: `Dejar a ${x.cuenta_sugerida.nombre} a cargo`,
                        onClick: () => vincular(g.entidad, x.id,
                                                x.cuenta_sugerida.id, cargar),
                      })
                    : null,
                  n('button', {
                    clase: 'boton menudo', texto: 'Elegir…',
                    onClick: () => dialogoElegir(g, x, asignables.usuarios, cargar),
                  }),
                ]) },
            ], g.registros, {})))
        /* Acá la mascota SÍ corresponde: no es un vacío por falta de datos, es que el
           trabajo está hecho. Remi es la de «despegamos» en el manual de marca. */
        : [vistaVacia('Todas las gestiones tienen su responsable vinculado a una cuenta.',
            'Cada persona puede ver lo que tiene asignado al entrar, y los recordatorios salen '
            + 'al correo de su cuenta.', null, { mascota: 'remi' })]),
    ]));
  }

  await cargar();
  return zona;
}

async function vincular(entidad, id, usuarioId, alTerminar) {
  try {
    const r = await api.poner(`/api/asignaciones/${entidad}/${id}`, { usuario_id: usuarioId });
    nota(r.mensaje, 'hecho');
    if (r.aviso) nota(r.aviso, 'alerta', 12);
    await alTerminar();
  } catch (error) { notaError(error); }
}

/* Vincula de una vez las que tienen sugerencia. Se hacen en serie y no en paralelo: son
   escrituras sobre SQLite, que no admite concurrencia, y una ráfaga produciría bloqueos. */
async function vincularSugeridas(huecos, alTerminar) {
  let hechas = 0;
  let fallidas = 0;
  for (const grupo of huecos.grupos) {
    for (const registro of grupo.registros) {
      if (!registro.cuenta_sugerida) continue;
      try {
        await api.poner(`/api/asignaciones/${grupo.entidad}/${registro.id}`,
                        { usuario_id: registro.cuenta_sugerida.id });
        hechas += 1;
      } catch {
        fallidas += 1;
      }
    }
  }
  nota(`Se vincularon ${hechas} gestión(es).`
       + (fallidas ? ` ${fallidas} no se pudieron vincular.` : ''),
       fallidas ? 'alerta' : 'hecho', 10);
  await alTerminar();
}

function dialogoElegir(grupo, registro, usuarios, alTerminar) {
  const selector = lista('usuario_id',
    usuarios.map(u => ({
      valor: String(u.id),
      texto: u.nombre + (u.sin_correo ? '  (sin correo)' : ''),
    })),
    registro.cuenta_sugerida ? String(registro.cuenta_sugerida.id) : '',
    { vacio: 'Sin vincular — dejarlo solo en texto' });

  dialogoForma({
    titulo: `Responsable de ${registro.titulo}`,
    etiquetaGuardar: 'Guardar',
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: `Ahora dice: ${registro.responsable_texto || '—'}` }),
        n('div', { texto: 'Al vincular una cuenta, el nombre y el correo del registro pasan a '
                        + 'salir de ella, así que el recordatorio deja de depender de un correo '
                        + 'tecleado.' }),
      ]),
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Cuenta responsable', selector,
              'Si la persona no tiene cuenta, déjalo sin vincular: la gestión queda documentada '
              + 'igual, pero no podrá verla acá.'),
      ]),
    ]),
    alGuardar: async datos => {
      const r = await api.poner(`/api/asignaciones/${grupo.entidad}/${registro.id}`,
                                { usuario_id: datos.usuario_id ? Number(datos.usuario_id) : null });
      nota(r.mensaje, 'hecho');
      if (r.aviso) nota(r.aviso, 'alerta', 12);
      await alTerminar();
    },
  });
}


/* ── El panel del equipo ────────────────────────────────────────────────────

   Muestra QUIÉN tiene qué y cuánto va atrasado, no el detalle de cada gestión. Un jefe
   necesita saber por dónde empezar la conversación; para leer un plan concreto entra a su
   pantalla, donde los permisos deciden qué puede ver. Enseñar aquí el contenido de todo lo
   del equipo convertiría una vista de seguimiento en un atajo para saltarse esos permisos. */

async function panelEquipo() {
  const zona = n('div');
  let profundo = false;

  async function cargar() {
    zona.replaceChildren(cargando('Consultando a tu equipo…'));
    let datos;
    try {
      datos = await api.obtener('/api/mi-equipo/pendientes', { profundo });
    } catch (error) { zona.replaceChildren(bloqueError(error)); return; }

    const r = datos.resumen;
    if (!r.personas) {
      zona.replaceChildren(vistaVacia(
        'No tienes a nadie reportando a ti.',
        'Esta vista sale de la línea de reporte, la misma con la que el sistema escala un '
      + 'atraso al jefe directo. Se configura en Administración → Usuarios.',
      ));
      return;
    }

    const alternar = n('button', {
      clase: 'boton menudo' + (profundo ? ' activo' : ''),
      texto: profundo ? 'Toda la línea' : 'Sólo mis directos',
      title: 'Con jefaturas intermedias, «sólo directos» muestra a los jefes y no el trabajo '
           + 'real, que es donde están los atrasos',
      onClick: () => { profundo = !profundo; cargar(); },
    });

    zona.replaceChildren(
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
        cifrero(String(r.personas),
                profundo ? 'Personas en la línea' : 'Reportes directos'),
        cifrero(String(r.total), 'Gestiones del equipo'),
        cifrero(String(r.atrasados), 'Atrasadas',
                { tono: r.atrasados ? 'alerta' : 'calma' }),
        cifrero(String(r.con_atraso), 'Personas con atraso',
                { tono: r.con_atraso ? 'aviso' : 'calma' }),
      ]),
      n('div', { clase: 'barra-filtros' }, [alternar]),
      cuadro([
        { titulo: 'Persona', celda: p => n('div', {}, [
            n('div', { texto: p.nombre }),
            n('span', { clase: 'sub', texto: p.cargo || p.usuario }),
          ]) },
        { titulo: 'A su cargo', clase: 'cifra derecha',
          orden: p => p.total, celda: p => String(p.total) },
        { titulo: 'Atrasadas', clase: 'cifra derecha',
          orden: p => p.atrasados,
          celda: p => (p.atrasados
            ? n('span', { clase: 'alerta', texto: String(p.atrasados) })
            : '—') },
        { titulo: 'Qué tiene', celda: p => {
            const partes = Object.entries(p.por_gestion || {});
            if (!partes.length) return n('span', { clase: 'sub', texto: 'nada asignado' });
            return n('div', { clase: 'fila-chips' },
              partes.map(([etiqueta, cuantos]) => chip(`${etiqueta}: ${cuantos}`)));
          } },
        { titulo: 'Lo próximo que vence', celda: p => (p.proximo
            ? n('div', {}, [
                n('div', { texto: p.proximo.titulo }),
                n('span', {
                  clase: 'sub' + (p.proximo.atrasado ? ' alerta' : ''),
                  texto: (p.proximo.atrasado ? 'Venció el ' : 'Vence el ')
                       + fecha(p.proximo.vence),
                }),
              ])
            : n('span', { clase: 'sub', texto: '—' })) },
      ], datos.personas, { paginar: false }),
      n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
               texto: 'Se muestra el recuento, no el contenido de cada gestión: para leer un '
                    + 'plan concreto entra a su pantalla, donde tus permisos deciden qué ves.' }),
    );
  }

  await cargar();
  return zona;
}
