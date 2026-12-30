/* Directorio corporativo · Microsoft Entra ID.

   La pantalla está ordenada como la conversación que hay que tener para poner esto en marcha,
   y no como el modelo de datos: primero «¿está conectado?», después «¿de dónde salen las
   personas?», después «¿con qué perfil entran?», y solo al final el botón que escribe.

   Dos decisiones que explican su forma:

   *Nada se sincroniza sin haberlo podido ver antes.* El botón grande no es «Sincronizar»: es
   «Ver qué cambiaría». La sincronización real aparece después, con el recuento delante. Una
   operación que da de alta y de baja cuentas de un sistema supervisado no debería poder
   ejecutarse sin que quien la lanza sepa exactamente qué va a pasar.

   *El secreto no tiene campo.* No se puede escribir desde acá a propósito, y la pantalla lo
   dice con todas sus letras en lugar de mostrar una casilla que no guarda nada. */

import { api, puede } from '../api.js';
import {
  campo, cargando, chip, confirmar, cuadro, dialogoForma, entrada, entradaClave, fechaHora,
  lista, n, nota, notaError, tarjeta, vaciar,
} from '../ui.js';

const ETIQUETAS_ACCION = {
  alta: 'Alta',
  vinculacion: 'Se vincula la existente',
  actualizacion: 'Actualización',
  reactivacion: 'Reactivación',
  desactivacion: 'Desactivación',
  sin_cambios: 'Sin cambios',
  conflicto: 'Conflicto',
  omitida: 'Omitida',
  baja: 'Baja',
  baja_bloqueada: 'Baja retenida',
};

const TONOS_ACCION = {
  alta: 'bajo',
  vinculacion: 'bajo',
  reactivacion: 'bajo',
  actualizacion: 'neutro',
  sin_cambios: 'neutro',
  omitida: 'neutro',
  desactivacion: 'moderado',
  baja: 'moderado',
  conflicto: 'alto',
  baja_bloqueada: 'alto',
};


export async function panelDirectorio() {
  const puedeEditar = puede('usuario:administrar');
  const [info, roles, areas] = await Promise.all([
    api.obtener('/api/directorio/estado'),
    api.obtener('/api/admin/roles').catch(() => []),
    api.obtener('/api/areas').catch(() => []),
  ]);

  const cfg = info.configuracion;
  const contenedor = n('div');

  /* ── Estado de la conexión ───────────────────────────────────────────── */

  function panelEstado(datos) {
    const listo = datos.listo;
    const cuerpo = [
      n('div', { clase: 'reparto' }, [
        n('div', {}, [
          chip(listo ? 'Conexión completa' : 'Falta configuración',
               listo ? 'bajo' : 'moderado'),
          datos.configuracion.habilitado
            ? chip('Sincronización activa', 'bajo')
            : chip('Sincronización inactiva', 'neutro'),
          datos.configuracion.sso
            ? chip('Ingreso con Microsoft activo', 'bajo')
            : chip('Ingreso con Microsoft apagado', 'neutro'),
        ]),
      ]),
      n('p', { clase: 'apunte', estilo: 'margin-top:10px', texto:
        `${datos.cuentas_del_directorio} cuenta(s) del directorio `
        + `(${datos.cuentas_del_directorio_activas} activa(s)) y `
        + `${datos.cuentas_locales} cuenta(s) local(es) administradas acá.` }),
    ];

    if (!listo) {
      cuerpo.push(n('ul', { clase: 'ayuda', estilo: 'margin:10px 0 0;padding-left:18px' },
        datos.faltan.map(f => n('li', { texto: f, estilo: 'margin-bottom:4px' }))));
    }

    const esperando = datos.cuentas_sin_perfil || [];
    if (esperando.length) {
      cuerpo.push(n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:14px' }, [
        n('b', { texto: `${esperando.length} cuenta(s) esperan un perfil. ` }),
        n('span', { texto:
          'Pueden entrar pero no ven ninguna pantalla. Asígnales uno en «Cuentas por '
          + 'procedencia», al final de esta página.' }),
        n('div', { clase: 'reparto', estilo: 'margin-top:10px' },
          esperando.slice(0, 8).map(u => chip(u.usuario, 'moderado'))
            .concat(esperando.length > 8
              ? [chip(`y ${esperando.length - 8} más`, 'neutro')] : [])),
      ]));
    }

    cuerpo.push(n('p', { clase: 'ayuda', estilo: 'margin-top:12px', texto:
      'El sistema lee únicamente los miembros del grupo indicado. No consulta el resto del '
      + 'inquilino en ningún momento, y las cuentas creadas a mano en el SGR quedan siempre '
      + 'fuera del alcance de la sincronización.' }));

    return tarjeta('Estado de la conexión', cuerpo);
  }

  /* ── Credenciales y grupo ────────────────────────────────────────────── */

  function panelConexion(datos) {
    const cfgActual = datos.configuracion;
    const eTenant = entrada('tenant_id', {
      valor: cfgActual.tenant_id, pista: '00000000-0000-0000-0000-000000000000',
    });
    const eCliente = entrada('client_id', {
      valor: cfgActual.client_id, pista: '00000000-0000-0000-0000-000000000000',
    });
    const eGrupo = entrada('grupo_id', {
      valor: cfgActual.grupo_id, pista: '00000000-0000-0000-0000-000000000000',
    });
    const eNombreGrupo = entrada('grupo_nombre', {
      valor: cfgActual.grupo_nombre, pista: 'SGR · Acceso',
    });
    for (const e of [eTenant, eCliente, eGrupo]) {
      e.disabled = !puedeEditar;
      e.setAttribute('spellcheck', 'false');
    }
    eNombreGrupo.disabled = !puedeEditar;

    const resultado = n('div', { estilo: 'margin-top:12px' });

    const buscador = entrada('busqueda_grupo', { pista: 'Escribe el nombre del grupo…' });
    buscador.disabled = !puedeEditar;

    const eDiagnostico = entrada('diagnostico_cuenta', { pista: 'persona@dominio.com' });
    eDiagnostico.disabled = !puedeEditar;
    const salidaDiagnostico = n('div', { estilo: 'margin-top:10px' });

    async function diagnosticar() {
      vaciar(salidaDiagnostico);
      const cuenta = eDiagnostico.value.trim();
      if (!cuenta) {
        salidaDiagnostico.appendChild(n('p', { clase: 'ayuda',
          texto: 'Escribe el correo o el usuario corporativo de la persona.' }));
        return;
      }
      salidaDiagnostico.appendChild(cargando('Consultando el grupo en Entra ID…'));
      try {
        const d = await api.obtener('/api/directorio/diagnostico', { cuenta });
        vaciar(salidaDiagnostico);
        salidaDiagnostico.appendChild(n('div', {
          clase: 'aviso-forma' + (d.en_el_grupo ? '' : ' alerta'),
        }, [
          n('div', { clase: 'reparto', estilo: 'margin-bottom:8px' }, [
            chip(d.en_el_grupo ? 'Está en el grupo' : 'No está en el grupo',
                 d.en_el_grupo ? 'bajo' : 'alto'),
            chip(`Grupo leído: ${d.grupo.nombre || '—'}`, 'neutro'),
            chip(`${d.grupo.miembros} miembro(s)`, d.grupo.miembros ? 'neutro' : 'alto'),
            d.grupo.pertenencia_oculta ? chip('Pertenencia oculta', 'alto') : null,
          ]),
          n('ul', { estilo: 'margin:0;padding-left:18px' },
            d.conclusiones.map(c => n('li', { texto: c, estilo: 'margin-bottom:6px' }))),
        ]));
      } catch (error) {
        vaciar(salidaDiagnostico);
        salidaDiagnostico.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
          n('b', { texto: (error.message || 'No se pudo comprobar.') + ' ' }),
          n('span', { texto: (error.detalles || []).join(' ') }),
        ]));
      }
    }

    async function buscarGrupo() {
      vaciar(resultado);
      const texto = buscador.value.trim();
      if (texto.length < 2) {
        resultado.appendChild(n('p', { clase: 'ayuda',
          texto: 'Escribe al menos dos letras del nombre del grupo.' }));
        return;
      }
      resultado.appendChild(cargando('Consultando el directorio…'));
      try {
        const datos = await api.obtener('/api/directorio/grupos', { texto });
        vaciar(resultado);
        if (!datos.grupos.length) {
          resultado.appendChild(n('p', { clase: 'ayuda',
            texto: 'Ningún grupo empieza por ese texto.' }));
          return;
        }
        resultado.appendChild(cuadro([
          { titulo: 'Grupo', celda: g => g.displayName || '—' },
          { titulo: 'Descripción', celda: g => g.description || '—' },
          {
            titulo: '', clase: 'estrecha', celda: g => n('button', {
              clase: 'boton menudo', texto: 'Usar este',
              onClick: () => {
                eGrupo.value = g.id;
                eNombreGrupo.value = g.displayName || '';
                nota(`Grupo «${g.displayName}» seleccionado. Recuerda guardar.`, 'hecho');
              },
            }),
          },
        ], datos.grupos));
      } catch (error) {
        vaciar(resultado);
        resultado.appendChild(n('div', { clase: 'aviso-forma alerta',
          texto: error.message || 'No se pudo consultar.' }));
      }
    }

    const cuerpo = [
      n('p', { clase: 'apunte', texto:
        'Los tres identificadores salen del portal de Azure, en Registros de aplicaciones → '
        + 'la aplicación que se creó para el SGR.' }),

      campo('Identificador del inquilino (Directory / tenant ID)', eTenant,
            'Portal de Azure → Microsoft Entra ID → Información general.'),
      campo('Identificador de la aplicación (Application / client ID)', eCliente,
            'Portal de Azure → Registros de aplicaciones → tu aplicación → Información general.'),

      n('div', { clase: 'aviso-forma ' + (datos.secreto_presente ? '' : 'alerta') }, [
        n('b', { texto: datos.secreto_presente
          ? 'El secreto de la aplicación está configurado. '
          : 'Falta el secreto de la aplicación. ' }),
        n('span', { texto:
          'No se escribe desde esta pantalla: va en el archivo .env del servidor, en '
          + 'ENTRA_CLIENT_SECRET, y hay que reiniciar el sistema después de cambiarlo. Se hace '
          + 'así para que no viaje en los respaldos de la base ni en las copias que se llevan '
          + 'a un entorno de pruebas.' }),
      ]),

      n('hr'),
      n('h3', { texto: 'El grupo autorizado' }),
      n('p', { clase: 'apunte', texto:
        'Solo las personas de este grupo tendrán cuenta. Las que estén en el inquilino pero no '
        + 'en el grupo no se leen, no se crean y no pueden entrar.' }),

      campo('Buscar el grupo por nombre', n('div', { clase: 'reparto' }, [
        buscador,
        n('button', { clase: 'boton menudo', texto: 'Buscar', onClick: buscarGrupo }),
      ]), 'Requiere que el inquilino, la aplicación y el secreto ya estén configurados.'),
      resultado,

      campo('Identificador del grupo', eGrupo,
            'Portal de Azure → Grupos → el grupo → Object ID.'),
      campo('Nombre del grupo (solo para mostrarlo)', eNombreGrupo),

      n('hr'),
      n('h3', { texto: '¿Por qué esta persona no puede entrar?' }),
      n('p', { clase: 'apunte', texto:
        'El mensaje que ve quien intenta entrar tiene que ser parco: no puede nombrar el grupo '
        + 'ni confirmar si esa cuenta existe, porque quien lo lee todavía no se ha acreditado. '
        + 'Acá se dice todo.' }),
      campo('Correo o usuario corporativo', n('div', { clase: 'reparto' }, [
        eDiagnostico,
        n('button', { clase: 'boton menudo', texto: 'Comprobar',
                      onClick: diagnosticar }),
      ]), 'Por ejemplo: ana.torres@b89.io'),
      salidaDiagnostico,
    ];

    const acciones = puedeEditar ? [
      n('button', {
        clase: 'boton', texto: 'Probar conexión',
        onClick: async (e) => {
          const boton = e.currentTarget;
          boton.disabled = true;
          boton.textContent = 'Probando…';
          try {
            const r = await api.crear('/api/directorio/probar', {});
            nota(`Conexión correcta con «${r.grupo.nombre}»: ${r.miembros} miembro(s), `
                 + `${r.miembros_habilitados} habilitado(s) en Entra ID.`, 'hecho', 12);
            /* Un grupo vacío casi nunca es un grupo vacío: es el identificador de otro
               grupo. Se dice en el acto, porque el siguiente síntoma será que nadie
               puede entrar y ese síntoma no apunta acá. */
            if (!r.miembros) {
              nota(`El grupo «${r.grupo.nombre}» no tiene ningún miembro. Con un grupo vacío `
                   + 'nadie podrá entrar con Microsoft. Confirma que sea el grupo correcto.',
                   'alerta', 16);
            }
            await recargar();
          } catch (error) { notaError(error); }
          finally { boton.disabled = false; boton.textContent = 'Probar conexión'; }
        },
      }),
      n('button', {
        clase: 'boton principal', texto: 'Guardar',
        onClick: () => guardar({
          tenant_id: eTenant.value.trim(),
          client_id: eCliente.value.trim(),
          grupo_id: eGrupo.value.trim(),
          grupo_nombre: eNombreGrupo.value.trim(),
        }),
      }),
    ] : null;

    return tarjeta('Conexión con Entra ID', cuerpo, acciones);
  }

  /* ── Reglas de acceso ────────────────────────────────────────────────── */

  function panelReglas(datos) {
    const cfgActual = datos.configuracion;

    const lArea = lista('area_id', (areas || []).map(a => ({ valor: a.id, texto: a.nombre })),
                        cfgActual.area_id, { vacio: 'Sin área asignada' });
    const lSalida = lista('al_salir', [
      { valor: 'desactivar', texto: 'Desactivar la cuenta' },
      { valor: 'conservar', texto: 'Dejarla como está' },
    ], cfgActual.al_salir, { vacio: false });

    const cAlta = casilla('alta_en_ingreso', cfgActual.alta_en_ingreso);
    const cDatos = casilla('actualizar_datos', cfgActual.actualizar_datos);
    const cMfa = casilla('exigir_segundo_factor', cfgActual.exigir_segundo_factor);
    const cSso = casilla('sso', cfgActual.sso);
    const cSync = casilla('habilitado', cfgActual.habilitado);

    for (const c of [lArea, lSalida, cAlta, cDatos, cMfa, cSso, cSync]) {
      c.disabled = !puedeEditar;
    }

    const cuerpo = [
      n('div', { clase: 'aviso-forma' }, [
        n('b', { texto: 'Las cuentas nacen sin perfil. ' }),
        n('span', { texto:
          'Estar en el grupo de Azure prueba que la persona trabaja en la entidad; no dice qué '
          + 'puede hacer dentro de la matriz de riesgos. El perfil se lo asignas tú, cuenta por '
          + 'cuenta, más abajo. Hasta entonces la persona puede entrar pero no ve ninguna '
          + 'pantalla, y el sistema se lo explica.' }),
      ]),
      campo('Área que se les asigna', lArea,
            'Opcional. Se puede cambiar después en cada cuenta.'),
      campo('Cuando alguien sale del grupo', lSalida,
            'Desactivar cierra sus sesiones abiertas en el acto y conserva su historial, sus '
            + 'riesgos asignados y su rastro de auditoría. Las cuentas no se borran nunca.'),

      n('hr'),
      conCasilla(cAlta, 'Crear la cuenta al primer ingreso',
                 'Quien esté en el grupo y todavía no tenga cuenta puede crearla entrando con '
                 + 'Microsoft, sin esperar a la próxima sincronización. La pertenencia al grupo '
                 + 'se comprueba contra Azure en ese mismo instante.'),
      conCasilla(cDatos, 'Refrescar nombre, correo y cargo desde el directorio',
                 'Evita que el sistema muestre el cargo que la persona tenía hace seis meses.'),
      conCasilla(cMfa, 'Exigir además el segundo factor propio del SGR',
                 'Solo afecta a quien tenga configurada la verificación en dos pasos en este '
                 + 'sistema. Si se apaga, para esas cuentas el único factor pasa a ser el de '
                 + 'Microsoft.'),

      n('hr'),
      conCasilla(cSso, 'Mostrar «Entrar con Microsoft» en la pantalla de ingreso'),
      conCasilla(cSync, 'Sincronización habilitada'),

      n('div', { clase: 'aviso-forma' }, [
        n('b', { texto: 'La cuenta de administración local no se toca. ' }),
        n('span', { texto:
          'Nada de lo que se configure acá puede desactivarla, cambiarle la contraseña ni '
          + 'quitarle el acceso. Es la que permite entrar si Azure no responde, el secreto '
          + 'vence o el grupo desaparece.' }),
      ]),
    ];

    const acciones = puedeEditar ? [
      n('button', {
        clase: 'boton principal', texto: 'Guardar',
        onClick: () => guardar({
          area_id: lArea.value ? Number(lArea.value) : null,
          al_salir: lSalida.value,
          alta_en_ingreso: cAlta.checked,
          actualizar_datos: cDatos.checked,
          exigir_segundo_factor: cMfa.checked,
          sso: cSso.checked,
          habilitado: cSync.checked,
        }),
      }),
    ] : null;

    return tarjeta('Cómo entran las personas del grupo', cuerpo, acciones);
  }

  /* ── Sincronización ──────────────────────────────────────────────────── */

  function panelSincronizacion(datos) {
    const salida = n('div', { estilo: 'margin-top:14px' });
    const ultima = datos.ultima_sincronizacion;

    async function verPrevia() {
      vaciar(salida);
      salida.appendChild(cargando('Leyendo el grupo en Entra ID…'));
      try {
        const previa = await api.obtener('/api/directorio/vista-previa');
        vaciar(salida);
        salida.appendChild(resumenPrevia(previa));
      } catch (error) {
        vaciar(salida);
        salida.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
          n('b', { texto: (error.message || 'No se pudo consultar.') + ' ' }),
          n('span', { texto: (error.detalles || []).join(' ') }),
        ]));
      }
    }

    function resumenPrevia(previa) {
      const filas = [...previa.cambios, ...previa.salidas]
        .filter(f => f.accion !== 'sin_cambios');

      const encabezado = n('div', { clase: 'reparto' },
        Object.entries(previa.resumen).map(([accion, cuantos]) =>
          chip(`${ETIQUETAS_ACCION[accion] || accion}: ${cuantos}`, TONOS_ACCION[accion])));

      const bloques = [
        n('p', { clase: 'apunte', texto:
          `El grupo «${previa.grupo.nombre || previa.grupo.id}» tiene `
          + `${previa.miembros_en_el_grupo} miembro(s).` }),
        encabezado,
      ];

      if (!filas.length) {
        bloques.push(n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
          texto: 'No hay nada que cambiar: el sistema ya refleja el grupo.' }));
      } else {
        bloques.push(cuadro([
          { titulo: 'Qué pasaría', clase: 'estrecha',
            celda: f => chip(ETIQUETAS_ACCION[f.accion] || f.accion, TONOS_ACCION[f.accion]) },
          { titulo: 'Usuario', celda: f => f.usuario || '—' },
          { titulo: 'Persona', celda: f => f.nombre || '—' },
          { titulo: 'Motivo', celda: f => f.motivo || '—' },
        ], filas));
      }

      if (puedeEditar) {
        bloques.push(n('button', {
          clase: 'boton principal', estilo: 'margin-top:14px',
          texto: 'Aplicar estos cambios',
          onClick: async (e) => {
            const cuantas = filas.filter(f => ['alta', 'baja', 'desactivacion'].includes(f.accion));
            const seguir = await confirmar({
              titulo: 'Aplicar la sincronización',
              mensaje: (cuantas.length
                ? `Se van a crear, activar o desactivar ${cuantas.length} cuenta(s).`
                : 'Se actualizarán los datos de las cuentas del directorio.')
                + '\n\nLas cuentas locales no se tocan, incluida la de administración.',
              etiqueta: 'Sincronizar',
            });
            if (!seguir) return;
            e.currentTarget.disabled = true;
            try {
              const r = await api.crear('/api/directorio/sincronizar', {});
              nota(`Sincronización aplicada: ${r.altas.length} alta(s), `
                   + `${(r.vinculadas || []).length} cuenta(s) existente(s) vinculada(s), `
                   + `${r.actualizadas.length} actualización(es), `
                   + `${r.desactivadas.length} desactivación(es).`, 'hecho', 12);
              await recargar();
            } catch (error) { notaError(error); }
          },
        }));
      }

      return n('div', {}, bloques);
    }

    const cuerpo = [
      n('p', { clase: 'apunte', texto:
        'La sincronización siempre se puede ver antes de aplicarla. Nada se escribe hasta que '
        + 'lo apruebes con el detalle delante.' }),
      n('button', {
        clase: 'boton', texto: 'Ver qué cambiaría', onClick: verPrevia,
      }),
      salida,
    ];

    if (ultima) {
      cuerpo.push(n('hr'));
      cuerpo.push(n('h3', { texto: 'Última sincronización' }));
      cuerpo.push(n('p', { clase: 'apunte', texto:
        `${fechaHora(ultima.momento)} · la ejecutó ${ultima.ejecutada_por} · `
        + `${ultima.miembros_en_el_grupo} miembro(s) en el grupo.` }));
      cuerpo.push(n('div', { clase: 'reparto' }, [
        chip(`Altas: ${(ultima.altas || []).length}`, 'bajo'),
        chip(`Vinculadas: ${(ultima.vinculadas || []).length}`, 'bajo'),
        chip(`Actualizaciones: ${(ultima.actualizadas || []).length}`, 'neutro'),
        chip(`Reactivaciones: ${(ultima.reactivadas || []).length}`, 'bajo'),
        chip(`Desactivaciones: ${(ultima.desactivadas || []).length}`, 'moderado'),
        chip(`Conflictos: ${(ultima.conflictos || []).length}`,
             (ultima.conflictos || []).length ? 'alto' : 'neutro'),
      ]));
      if ((ultima.bajas_bloqueadas || []).length) {
        cuerpo.push(n('div', { clase: 'aviso-forma alerta', texto:
          'Hubo bajas que NO se aplicaron porque dejarían al sistema sin ninguna cuenta activa '
          + 'capaz de administrarlo. Asigna la administración a otra cuenta y vuelve a '
          + 'sincronizar.' }));
      }
    }

    return tarjeta('Sincronizar el grupo', cuerpo);
  }

  /* ── Cuentas ─────────────────────────────────────────────────────────── */

  async function panelCuentas() {
    const usuarios = await api.obtener('/api/admin/usuarios');
    const delDirectorio = usuarios.filter(u => u.origen === 'entra');
    const locales = usuarios.filter(u => u.origen !== 'entra');

    return tarjeta('Cuentas por procedencia', [
      n('p', { clase: 'apunte', texto:
        'Las del directorio entran con Microsoft y no tienen contraseña en este sistema. Las '
        + 'locales entran con contraseña y quedan fuera del alcance de la sincronización.' }),

      n('h3', { texto: `Del directorio (${delDirectorio.length})` }),
      cuadro([
        { titulo: 'Usuario', celda: u => u.usuario },
        { titulo: 'Persona', celda: u => u.nombre },
        { titulo: 'Cuenta corporativa', celda: u => u.entra_upn || '—' },
        { titulo: 'Perfil', celda: celdaPerfil },
        { titulo: 'Estado', clase: 'estrecha',
          celda: u => chip(u.activo ? 'Activa' : 'Desactivada', u.activo ? 'bajo' : 'moderado') },
        {
          titulo: '', clase: 'estrecha',
          celda: u => puedeEditar ? n('div', { clase: 'reparto' }, [
            n('button', {
              clase: 'boton menudo' + ((u.roles || []).length ? '' : ' principal'),
              texto: (u.roles || []).length ? 'Cambiar perfil' : 'Asignar perfil',
              onClick: () => pedirPerfil(u),
            }),
            n('button', {
              clase: 'boton menudo', texto: 'Volver a local',
              title: 'Le devuelve una contraseña propia y la saca del alcance del directorio',
              onClick: () => pedirDesvinculo(u),
            }),
          ]) : n('span', { texto: '' }),
        },
      ], delDirectorio, { vacio: 'Todavía no hay cuentas traídas del directorio.' }),

      n('hr'),
      n('h3', { texto: `Locales (${locales.length})` }),
      cuadro([
        { titulo: 'Usuario', celda: u => u.usuario },
        { titulo: 'Persona', celda: u => u.nombre },
        { titulo: 'Perfil', celda: celdaPerfil },
        { titulo: 'Estado', clase: 'estrecha',
          celda: u => chip(u.activo ? 'Activa' : 'Desactivada', u.activo ? 'bajo' : 'moderado') },
        {
          titulo: '', clase: 'estrecha',
          celda: u => puedeEditar ? n('button', {
            clase: 'boton menudo', texto: 'Vincular a Entra ID',
            title: 'Ata esta cuenta a una identidad de Microsoft. Su contraseña dejará de servir',
            onClick: () => pedirVinculo(u),
          }) : n('span', { texto: '' }),
        },
      ], locales, { vacio: 'No hay cuentas locales.' }),
    ]);
  }

  /* La celda de perfil es la misma en las dos tablas: una cuenta sin rol es igual de ciega
     venga de donde venga, y distinguirlas visualmente sugeriría que una importa más. */
  function celdaPerfil(usuario) {
    const nombres = (usuario.roles || []).map(r => r.nombre);
    if (!nombres.length) return chip('Sin perfil', 'alto');
    return n('div', { clase: 'reparto' }, nombres.map(x => chip(x, 'neutro')));
  }

  /* Asignar el perfil desde acá y no obligar a ir a la pestaña de Usuarios: quien acaba de
     sincronizar tiene la lista de cuentas nuevas delante, y mandarlo a otra pantalla a
     buscarlas de una en una es cómo un paso manual se convierte en un paso que no se hace. */
  function pedirPerfil(usuario) {
    const actuales = new Set((usuario.roles || []).map(r => r.id));
    const casillas = (roles || []).map(rol => {
      const control = n('input', {
        type: 'checkbox', name: `rol_${rol.id}`, checked: actuales.has(rol.id),
      });
      const administra = (rol.permisos || []).includes('usuario:administrar');
      return {
        rol, control,
        nodo: n('div', {}, [
          n('label', { clase: 'casilla' }, [
            control,
            n('span', {}, [
              n('b', { texto: rol.nombre }),
              administra
                ? n('span', { clase: 'chip alto', estilo: 'margin-left:8px',
                              texto: 'Administra usuarios' })
                : null,
              rol.descripcion
                ? n('div', { clase: 'ayuda', estilo: 'margin-top:2px',
                             texto: rol.descripcion })
                : null,
            ]),
          ]),
        ]),
      };
    });

    dialogoForma({
      titulo: `Perfil de «${usuario.usuario}»`,
      etiquetaGuardar: 'Asignar',
      ancho: true,
      campos: n('div', {}, [
        n('p', { clase: 'apunte', texto:
          `${usuario.nombre}. Sin ningún perfil marcado, la cuenta existe pero no ve ninguna `
          + 'pantalla del sistema.' }),
        n('div', { clase: 'casillas', estilo: 'max-height:320px' },
          casillas.map(c => c.nodo)),
      ]),
      alGuardar: async () => {
        const elegidos = casillas.filter(c => c.control.checked).map(c => c.rol.id);
        await api.ajustar(`/api/admin/usuarios/${usuario.id}`, { roles: elegidos });
        nota(elegidos.length
          ? `Perfil asignado a «${usuario.usuario}».`
          : `«${usuario.usuario}» quedó sin ningún perfil.`, 'hecho');
        await recargar();
      },
    });
  }

  function pedirVinculo(usuario) {
    dialogoForma({
      titulo: `Vincular «${usuario.usuario}» al directorio`,
      etiquetaGuardar: 'Vincular',
      campos: n('div', {}, [
        n('div', { clase: 'aviso-forma alerta' }, [
          n('b', { texto: 'Su contraseña actual dejará de funcionar. ' }),
          n('span', { texto:
            'Es justamente lo que hace que sacarla del grupo en Azure le cierre el acceso de '
            + 'verdad: si conservara contraseña local, seguiría entrando por esa vía.' }),
        ]),
        campo('Identificador de objeto en Entra ID',
              entrada('entra_oid', {
                requerido: true, pista: '00000000-0000-0000-0000-000000000000',
              }),
              'Portal de Azure → Usuarios → la persona → Object ID. Se prefiere al correo '
              + 'porque el correo cambia y el identificador no.'),
      ]),
      alGuardar: async datos => {
        const r = await api.crear(`/api/directorio/usuarios/${usuario.id}/vincular`,
                                  { entra_oid: (datos.entra_oid || '').trim() });
        nota(r.mensaje, 'hecho', 10);
        await recargar();
      },
    });
  }

  function pedirDesvinculo(usuario) {
    const eClave = entradaClave('clave_nueva', { autocomplete: 'new-password' });
    dialogoForma({
      titulo: `Devolver «${usuario.usuario}» a la administración local`,
      etiquetaGuardar: 'Desvincular',
      campos: n('div', {}, [
        n('p', { clase: 'apunte', texto:
          'La cuenta dejará de depender de Azure y entrará con una contraseña de este sistema, '
          + 'que tendrá que cambiar en su primer ingreso.' }),
        campo('Contraseña de tránsito', eClave,
              'Es de un solo uso: el sistema le exigirá cambiarla al entrar.'),
      ]),
      alGuardar: async datos => {
        const r = await api.crear(`/api/directorio/usuarios/${usuario.id}/desvincular`,
                                  { clave_nueva: datos.clave_nueva });
        nota(r.mensaje, 'hecho', 12);
        await recargar();
      },
    });
  }

  /* ── Utilidades y armado ─────────────────────────────────────────────── */

  function casilla(nombre, marcada) {
    return n('input', { type: 'checkbox', name: nombre, checked: !!marcada });
  }

  /* Se reutiliza la clase «casilla» de la hoja de estilos, la misma que usan el constructor
     de roles y la matriz de accesos. Inventar una clase nueva para lo mismo es cómo una hoja
     de estilos termina con cuatro formas de dibujar una casilla que se parecen pero no son
     iguales. */
  function conCasilla(control, etiqueta, ayuda) {
    return n('div', { estilo: 'margin-top:12px' }, [
      n('label', { clase: 'casilla' }, [control, n('span', { texto: etiqueta })]),
      ayuda ? n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0 27px', texto: ayuda }) : null,
    ]);
  }

  async function guardar(cambios) {
    try {
      await api.poner('/api/directorio/configuracion', cambios);
      nota('Configuración guardada.', 'hecho');
      await recargar();
    } catch (error) { notaError(error); }
  }

  async function recargar() {
    const datos = await api.obtener('/api/directorio/estado');
    vaciar(contenedor);
    contenedor.appendChild(panelEstado(datos));
    contenedor.appendChild(panelConexion(datos));
    contenedor.appendChild(panelReglas(datos));
    contenedor.appendChild(panelSincronizacion(datos));
    const cuentas = await panelCuentas();
    contenedor.appendChild(cuentas);
  }

  contenedor.appendChild(panelEstado(info));
  contenedor.appendChild(panelConexion(info));
  contenedor.appendChild(panelReglas(info));
  contenedor.appendChild(panelSincronizacion(info));
  contenedor.appendChild(await panelCuentas());

  return contenedor;
}
