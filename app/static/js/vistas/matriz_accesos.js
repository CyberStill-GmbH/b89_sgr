/* Matriz de accesos: la rejilla, los permisos temporales y las excepciones.

   La decisión que domina esta pantalla es la rejilla. Con cuarenta cargos y treinta aplicativos
   hay mil doscientas celdas, y una tabla normal se vuelve inservible: al desplazarse a la derecha
   se pierde de vista de qué cargo es la fila, y al bajar, de qué aplicativo es la columna. Por eso
   la primera columna y la cabecera quedan fijas.

   La segunda es qué mostrar en una celda estrecha. El nombre del perfil no cabe —«Aprobador de
   desembolsos» son veinticuatro caracteres— así que se recorta y el completo va en el título. Los
   perfiles privilegiados llevan además una marca visual: es lo que se busca al revisar una
   matriz, y no debería depender de leer cada celda. */

import { api, puede } from '../api.js';
import {
  campo, cargando, cerrarDialogo, chip, confirmar, cuadro, dialogo, dialogoForma, entrada,
  sinTildes,
  fecha, fechaHora, lista, n, nota, notaError, pestanas, tarjeta, vistaVacia,
} from '../ui.js';
import { panelEvidencias, tarjetaEvidencias } from './evidencias.js';

const PUEDE_EDITAR = () => puede('acceso:administrar');

export async function vistaMatrizAccesos() {
  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Vigilancia' }),
        n('h1', { texto: 'Matriz de accesos' }),
        n('p', { clase: 'apunte',
                 texto: 'Qué perfil corresponde a cada cargo en cada aplicativo, y los permisos '
                      + 'concedidos temporalmente fuera de esa matriz.' }),
      ]),
      /* El reporte se descarga desde acá y no desde la pantalla de Reportes: quien revisa
         accesos trabaja en esta pantalla, y obligarlo a ir a otra sección para exportar lo que
         está mirando es un paso de más. Va como enlace y no como botón con fetch porque el
         navegador ya sabe descargar un archivo. */
      n('div', { clase: 'acciones-vista' }, [
        /* La columna del propio SGR la calcula el sistema: sabe qué cuentas hay, qué cargo
           tiene cada una y qué perfil se le dio. Mantenerla a mano es copiar un dato que ya
           existe, y una copia se desactualiza el primer día que alguien cambia un perfil sin
           acordarse de la matriz. */
        puede('acceso:administrar')
          ? n('button', {
              clase: 'boton', texto: 'Actualizar la columna del SGR',
              title: 'Rellena el perfil de cada cargo en este sistema, según las cuentas '
                   + 'que lo tienen',
              onClick: async e => {
                const boton = e.currentTarget;
                boton.disabled = true;
                const original = boton.textContent;
                boton.textContent = 'Actualizando…';
                try {
                  const r = await api.crear('/api/accesos/matriz/sincronizar-sgr', {});
                  nota(r.mensaje, 'hecho', 12);
                  location.reload();
                } catch (error) { notaError(error); }
                finally { boton.disabled = false; boton.textContent = original; }
              },
            })
          : null,
        n('a', {
          clase: 'boton', href: '/api/accesos/reporte.xlsx',
          texto: 'Descargar el reporte',
          title: 'Libro de Excel con la matriz, los permisos temporales y las excepciones',
        }),
      ]),
    ]),
    pestanas([
      { clave: 'matriz', titulo: 'Matriz', dibujar: panelMatriz },
      { clave: 'permisos', titulo: 'Permisos temporales', dibujar: panelPermisos },
      { clave: 'excepciones', titulo: 'Excepciones', dibujar: panelExcepciones },
      { clave: 'pantallas', titulo: 'Qué concede cada perfil', dibujar: panelMapeo },
      { clave: 'catalogos', titulo: 'Cargos y aplicativos', dibujar: panelCatalogos },
    ]),
  ]);
}

function cifra(valor, etiqueta, apunte = '', tono = '') {
  return n('div', { clase: 'cifrero ' + tono }, [
    n('div', { clase: 'valor', texto: String(valor) }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
    apunte ? n('div', { clase: 'nota', texto: apunte }) : null,
  ]);
}

/* El diálogo del sustento. Se define acá y no se reutiliza el de tratamiento porque el título
   habla de personas y no de códigos: «Sustento del acceso de Rosa Quispe» es lo que quien revisa
   está buscando, y «Evidencia de #7» no le dice nada. */
function dialogoSustento(entidad, registro, alTerminar) {
  dialogo({
    titulo: `Sustento del acceso de ${registro.persona}`,
    ancho: true,
    contenido: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: 'El correo o documento que autoriza este acceso. Es lo primero que se '
                    + 'pide en una revisión: sin él, el registro dice qué se decidió pero no '
                    + 'prueba que alguien lo haya autorizado.' }),
      panelEvidencias(entidad, registro.id, { alCambiar: alTerminar }),
    ]),
  });
}

function tonoEstado(estado) {
  return { Vigente: 'bajo', Vencido: 'alto', Revocado: 'neutro' }[estado] || 'neutro';
}

/* ── La rejilla ───────────────────────────────────────────────────────────── */

async function panelMatriz() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Armando la matriz…'));
    let datos;
    try {
      datos = await api.obtener('/api/accesos/matriz');
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo cargar la matriz.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }
    if (!datos.cargos.length || !datos.aplicativos.length) {
      zona.replaceChildren(vistaVacia(
        'Todavía no hay con qué armar la matriz.',
        'Registra al menos un cargo y un aplicativo en «Cargos y aplicativos», o cárgalos en '
        + 'bloque desde Administración → Importar.'));
      return;
    }
    zona.replaceChildren(n('div', {}, [
      resumenMatriz(datos.resumen),
      leyenda(datos.perfiles),
      rejilla(datos, cargar),
    ]));
  }

  await cargar();
  return zona;
}

function resumenMatriz(r) {
  /* La cobertura va primero y con su explicación: decide si la matriz sirve para algo. Una matriz
     al 40 % no dice «el 60 % no tiene acceso», dice «el 60 % no se revisó». */
  const baja = r.cobertura_pct < 80;
  return n('div', {}, [
    n('div', { clase: baja ? 'aviso-forma alerta' : 'aviso-forma dato' }, [
      n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                 texto: `Cobertura de la matriz: ${r.cobertura_pct} %` }),
      n('div', { texto: `${r.accesos_declarados} de ${r.combinaciones_posibles} combinaciones `
                      + 'tienen un acceso declarado.'
                      + (baja ? ' Lo que no aparece no significa «sin acceso»: significa que '
                              + 'nadie se pronunció. Para dejar constancia de que un cargo no '
                              + 'debe tener acceso, asígnale el perfil «Sin acceso».' : '') }),
    ]),
    n('div', { clase: 'rejilla c4', estilo: 'margin:14px 0' }, [
      cifra(r.cargos, 'Cargos'),
      cifra(r.aplicativos, 'Aplicativos',
            r.aplicativos_criticos ? `${r.aplicativos_criticos} crítico(s)` : ''),
      cifra(r.accesos_privilegiados, 'Accesos privilegiados',
            'Perfiles de privilegio amplio', r.accesos_privilegiados ? 'aviso' : 'calma'),
      cifra(r.cargos_sin_ningun_acceso, 'Cargos sin nada declarado', '',
            r.cargos_sin_ningun_acceso ? 'aviso' : 'calma'),
    ]),
    r.aplicativos_sin_nadie.length
      ? n('p', { clase: 'aviso-forma alerta',
                 texto: `Sin ningún acceso declarado: ${r.aplicativos_sin_nadie.join(', ')}. `
                      + 'Un aplicativo en uso al que nadie figura con acceso es un hueco de la '
                      + 'matriz, no un sistema sin usuarios.' })
      : null,
  ]);
}

function leyenda(perfiles) {
  return n('div', { clase: 'leyenda-accesos' }, [
    n('span', { clase: 'rotulo', texto: 'Perfiles' }),
    ...perfiles.map(p => n('span', {
      clase: 'perfil-marca' + (p.privilegiado ? ' privilegiado' : ''),
      title: p.descripcion || p.nombre, texto: p.nombre,
    })),
    n('span', { clase: 'perfil-marca vacia', texto: 'sin declarar' }),
  ]);
}

function nombreApp(datos, id) {
  const app = datos.aplicativos.find(a => a.id === id);
  return app ? app.nombre : '';
}

function rejilla(datos, alCambiar) {
  const editable = PUEDE_EDITAR();

  /* ── Filtros de la sábana ──────────────────────────────────────────────────

     Uno recorta filas y otro columnas, y la rejilla sigue siendo una rejilla: no se convierte
     en una lista de cruces. Esa vista general es lo que hace útil una matriz de accesos —se
     ven los huecos de un vistazo— y perderla al filtrar sería cambiar el problema por otro.

     Con cincuenta cargos y ochenta aplicativos, encontrar un cruce concreto exige desplazarse
     en dos direcciones a la vez, que es donde se pierde la referencia de qué fila se estaba
     mirando. */
  const bCargo = entrada('filtro_cargo', { pista: 'Filtrar cargos…' });
  bCargo.type = 'search';
  const bApp = entrada('filtro_aplicativo', { pista: 'Filtrar aplicativos…' });
  bApp.type = 'search';

  const soloConAcceso = n('input', { type: 'checkbox', id: 'solo-con-acceso' });
  const conteo = n('span', { clase: 'ayuda paginacion-cuenta' });

  const limpiar = n('button', {
    clase: 'boton menudo', texto: 'Limpiar', hidden: true,
    onClick: () => {
      bCargo.value = ''; bApp.value = ''; soloConAcceso.checked = false;
      aplicar();
    },
  });

  function aplicar() {
    const porCargo = sinTildes(bCargo.value.trim());
    const porApp = sinTildes(bApp.value.trim());
    const soloLlenas = soloConAcceso.checked;

    const appsVisibles = new Set(datos.aplicativos
      .filter(a => !porApp || sinTildes(a.nombre).includes(porApp))
      .map(a => a.id));

    let filasVisibles = 0;
    for (const tr of cuerpo.children) {
      const fila = tr._fila;
      const coincide = !porCargo
        || sinTildes(`${fila.cargo} ${fila.area || ''}`).includes(porCargo);
      const tieneAlguno = !soloLlenas
        || fila.accesos.some(c => c.perfil_id && appsVisibles.has(c.aplicativo_id));
      const mostrar = coincide && tieneAlguno;
      tr.hidden = !mostrar;
      if (mostrar) filasVisibles += 1;
    }

    // Las columnas se ocultan por índice, cabecera y celdas a la vez.
    datos.aplicativos.forEach((a, i) => {
      const oculta = !appsVisibles.has(a.id);
      cabecera.children[i + 1].hidden = oculta;
      for (const tr of cuerpo.children) tr.children[i + 1].hidden = oculta;
    });

    const filtrando = porCargo || porApp || soloLlenas;
    conteo.textContent = filtrando
      ? `${filasVisibles} de ${datos.filas.length} cargos · `
        + `${appsVisibles.size} de ${datos.aplicativos.length} aplicativos`
      : `${datos.filas.length} cargos × ${datos.aplicativos.length} aplicativos`;
    limpiar.hidden = !filtrando;

    vacio.hidden = filasVisibles > 0 && appsVisibles.size > 0;
  }

  const vacio = n('p', { clase: 'ayuda', hidden: true, estilo: 'padding:14px 2px',
    texto: 'Ningún cargo o aplicativo coincide con el filtro.' });

  bCargo.addEventListener('input', aplicar);
  bApp.addEventListener('input', aplicar);
  soloConAcceso.addEventListener('change', aplicar);

  const barra = n('div', { clase: 'barra-busqueda' }, [
    bCargo,
    bApp,
    n('label', { clase: 'ayuda', estilo: 'display:flex;align-items:center;gap:6px' }, [
      soloConAcceso,
      document.createTextNode('Solo cargos con algún acceso'),
    ]),
    limpiar,
    conteo,
  ]);

  const cabecera = n('tr', {}, [
    n('th', { clase: 'esquina', texto: 'Cargo' }),
    ...datos.aplicativos.map(a => n('th', {
      clase: 'columna-app' + (a.critico ? ' critico' : ''),
      title: (a.responsable ? `Responsable: ${a.responsable}. ` : '')
           + (a.critico ? 'Aplicativo crítico.' : ''),
    }, [n('span', { clase: 'nombre-app', texto: a.nombre })])),
  ]);

  const filas = datos.filas.map(fila => Object.assign(n('tr', {}, [
    n('th', { clase: 'fila-cargo', title: fila.area ? `Área: ${fila.area}` : '' }, [
      n('span', { texto: fila.cargo }),
      fila.area ? n('span', { clase: 'sub', texto: fila.area }) : null,
    ]),
    ...fila.accesos.map(celda => n('td', {
      clase: 'celda-acceso' + (celda.perfil_id ? '' : ' vacia')
           + (celda.privilegiado ? ' privilegiado' : ''),
    }, [
      n('button', {
        clase: 'boton-celda', disabled: !editable,
        title: celda.perfil
          ? `${fila.cargo} — ${nombreApp(datos, celda.aplicativo_id)}: ${celda.perfil}`
            + (celda.observacion ? `\n${celda.observacion}` : '')
            + (celda.aprobado_por ? `\nAprobado por ${celda.aprobado_por}` : '')
          : `${fila.cargo} — ${nombreApp(datos, celda.aplicativo_id)}: sin declarar.`
            + (editable ? ' Pulsa para asignar un perfil.' : ''),
        texto: celda.perfil || '·',
        onClick: () => editable && dialogoCelda(datos, fila, celda, alCambiar),
      }),
    ])),
  ]), { _fila: fila }));

  const cuerpo = n('tbody', {}, filas);
  aplicar();

  return n('div', {}, [
    barra,
    vacio,
    n('div', { clase: 'envoltura-matriz' }, [
      n('table', { clase: 'matriz-accesos' }, [
        n('thead', {}, [cabecera]),
        cuerpo,
      ]),
    ]),
    n('p', { clase: 'ayuda', estilo: 'margin-top:10px',
             texto: editable
               ? 'Pulsa una celda para asignar o cambiar el perfil. La primera columna y la '
               + 'cabecera quedan fijas al desplazarse.'
               : 'Tu perfil puede consultar la matriz pero no modificarla.' }),
  ]);
}

function dialogoCelda(datos, fila, celda, alTerminar) {
  const app = datos.aplicativos.find(a => a.id === celda.aplicativo_id);
  const selector = lista('perfil_id',
    datos.perfiles.map(p => ({
      valor: String(p.id), texto: p.nombre + (p.privilegiado ? '  (privilegiado)' : ''),
    })),
    celda.perfil_id ? String(celda.perfil_id) : '', { vacio: 'Elige un perfil' });

  const quitar = celda.perfil_id
    ? n('button', {
        clase: 'boton peligro', type: 'button', texto: 'Quitar de la matriz',
        onClick: async () => {
          if (!await confirmar({
            titulo: 'Quitar el acceso de la matriz',
            mensaje: `El cruce «${fila.cargo}» × «${app.nombre}» quedará sin declarar.\n\n`
                   + 'Ojo con la diferencia: sin declarar significa que nadie se pronunció. Si '
                   + 'quieres dejar constancia de que este cargo NO debe tener acceso, asígnale '
                   + 'el perfil «Sin acceso» en lugar de quitarlo.',
            etiqueta: 'Quitar', peligro: true,
          })) return;
          try {
            await api.borrar(`/api/accesos/matriz/${fila.cargo_id}/${celda.aplicativo_id}`);
            nota('Acceso retirado de la matriz.', 'hecho');
            await alTerminar();
          } catch (error) { notaError(error); }
        },
      })
    : null;

  dialogoForma({
    titulo: `${fila.cargo} — ${app.nombre}`,
    etiquetaGuardar: 'Guardar',
    campos: n('div', {}, [
      app.critico
        ? n('p', { clase: 'aviso-forma alerta',
                   texto: 'Es un aplicativo crítico: conviene que el perfil sea el mínimo '
                        + 'necesario para la función del cargo.' })
        : null,
      campo('Perfil de acceso', selector,
            'Si el que necesitas no está, créalo en «Cargos y aplicativos».'),
      campo('Observación', entrada('observacion', { valor: celda.observacion || '' }),
            'Por qué este cargo necesita este perfil. Es lo que se lee en una revisión.'),
      n('div', { clase: 'fila c2' }, [
        campo('Aprobado por', entrada('aprobado_por', { valor: celda.aprobado_por || '' })),
        campo('Fecha de aprobación', entrada('fecha_aprobacion', {
          tipo: 'date', valor: celda.fecha_aprobacion || '' })),
      ]),
      /* El sustento del cambio permanente. Solo se ofrece si la celda ya existe: la evidencia
         se adjunta a un registro, y hasta que se guarde no hay a qué adjuntarla. */
      /* Se comprueba el identificador de la celda y no su perfil: es lo que necesita el módulo
         de evidencias, y condicionarlo al perfil dejaba pasar el caso en que la celda existe sin
         id —porque la API no lo enviaba— y la petición acababa en «/undefined». */
      celda.id
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Sustento del acceso' }),
            n('p', { clase: 'ayuda', estilo: 'margin:3px 0 8px',
                     texto: 'El correo o documento que autoriza que este cargo tenga este '
                          + 'perfil. Es lo que se pide en una revisión de accesos.' }),
            tarjetaEvidencias('acceso_matriz', celda.id, { compacto: true }),
          ])
        : n('p', { clase: 'ayuda', estilo: 'margin-top:14px',
                   texto: 'Guarda el acceso y vuelve a abrir esta celda para adjuntar el '
                        + 'correo que lo autoriza.' }),
      quitar ? n('div', { estilo: 'margin-top:14px' }, [quitar]) : null,
    ]),
    alGuardar: async valores => {
      if (!valores.perfil_id) {
        throw Object.assign(new Error('Elige un perfil de acceso.'), { codigo: 422 });
      }
      const r = await api.poner('/api/accesos/matriz', {
        cargo_id: fila.cargo_id,
        aplicativo_id: celda.aplicativo_id,
        perfil_id: Number(valores.perfil_id),
        observacion: valores.observacion || null,
        aprobado_por: valores.aprobado_por || null,
        fecha_aprobacion: valores.fecha_aprobacion || null,
      });
      nota(`${r.cargo} en ${r.aplicativo}: ${r.perfil}.`, 'hecho');
      await alTerminar();
    },
  });
}

/* ── Permisos temporales ──────────────────────────────────────────────────── */

async function panelPermisos() {
  const zona = n('div');
  const filtros = { estado: '', persona: '' };

  async function cargar() {
    zona.replaceChildren(cargando('Consultando los permisos…'));
    let resumen; let filas; let catalogos;
    try {
      [resumen, filas, catalogos] = await Promise.all([
        api.obtener('/api/accesos/permisos/resumen'),
        api.obtener('/api/accesos/permisos', filtros),
        api.obtener('/api/accesos/catalogos'),
      ]);
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo consultar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }

    const nombres = {
      aplicativos: Object.fromEntries(catalogos.aplicativos.map(a => [a.id, a.nombre])),
      perfiles: Object.fromEntries(catalogos.perfiles.map(p => [p.id, p])),
      cargos: Object.fromEntries(catalogos.cargos.map(x => [x.id, x.nombre])),
    };

    const selEstado = lista('estado', ['Vigente', 'Vencido', 'Revocado'], filtros.estado,
                            { vacio: 'Todos los estados' });
    const entPersona = entrada('persona', {
      valor: filtros.persona, pista: 'Buscar por persona…' });
    selEstado.addEventListener('change', () => { filtros.estado = selEstado.value; cargar(); });
    entPersona.addEventListener('change', () => {
      filtros.persona = entPersona.value.trim(); cargar();
    });

    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
        cifra(resumen.vigentes, 'Vigentes'),
        cifra(resumen.por_vencer_7_dias, 'Vencen en 7 días', '',
              resumen.por_vencer_7_dias ? 'aviso' : 'calma'),
        cifra(resumen.vencidos_sin_revocar, 'Vencidos sin revocar',
              'El plazo terminó y nadie confirmó el retiro',
              resumen.vencidos_sin_revocar ? 'alerta' : 'calma'),
        cifra(resumen.privilegiados_vigentes, 'Privilegiados vigentes', '',
              resumen.privilegiados_vigentes ? 'aviso' : 'calma'),
      ]),
      n('div', { clase: 'filtros' }, [
        selEstado, entPersona,
        PUEDE_EDITAR()
          ? n('button', {
              clase: 'boton principal', estilo: 'margin-left:auto',
              texto: 'Conceder un permiso',
              onClick: () => dialogoPermiso(catalogos, cargar),
            })
          : null,
      ]),
      cuadro([
        { titulo: 'Persona', celda: p => p.persona },
        { titulo: 'Cargo', celda: p => nombres.cargos[p.cargo_id] || '—' },
        { titulo: 'Aplicativo', celda: p => nombres.aplicativos[p.aplicativo_id] || '—' },
        { titulo: 'Perfil', celda: p => {
            const perfil = nombres.perfiles[p.perfil_id];
            return perfil
              ? n('span', { clase: 'perfil-marca' + (perfil.privilegiado ? ' privilegiado' : ''),
                            texto: perfil.nombre })
              : '—';
          } },
        { titulo: 'Desde', clase: 'cifra', celda: p => fecha(p.fecha_inicio) },
        { titulo: 'Hasta', clase: 'cifra', celda: p => fecha(p.fecha_fin) },
        { titulo: 'Faltan', clase: 'cifra derecha',
          celda: p => p.dias_restantes === null ? '—' : `${p.dias_restantes} d` },
        { titulo: 'Estado', clase: 'centro', celda: p => chip(p.estado, tonoEstado(p.estado)) },
        /* El sustento tiene columna propia y no un icono discreto: en una revisión de accesos
           es lo primero que se pide, y un permiso sin respaldo debe verse de un vistazo. */
        { titulo: 'Sustento', clase: 'centro', celda: p => n('button', {
            clase: 'boton menudo' + (p.tiene_sustento ? '' : ' peligro'),
            texto: p.tiene_sustento ? 'Ver' : 'Falta',
            title: p.tiene_sustento
              ? 'Ver o añadir el correo u otro documento que autoriza este acceso'
              : 'Sin sustento adjunto. Adjunta el correo que autoriza este acceso.',
            onClick: () => dialogoSustento('permiso_temporal', p, cargar),
          }) },
        { titulo: '', clase: 'derecha', celda: p =>
            (PUEDE_EDITAR() && p.estado !== 'Revocado')
              ? n('button', {
                  clase: 'boton menudo', texto: 'Registrar retiro',
                  title: 'Anota que el acceso se retiró del aplicativo',
                  onClick: () => dialogoRevocar(p, cargar),
                })
              : (p.constancia_revocacion
                  ? n('span', { clase: 'sub', title: p.constancia_revocacion,
                                texto: 'con constancia' })
                  : '') },
      ], filas, {
        vacio: 'No hay permisos que cumplan el filtro.',
        /* La fila abre el detalle. La tabla no puede mostrar quince campos, y las preguntas que
           se hacen al revisar un acceso —quién lo solicitó, quién lo aprobó, quién registró el
           retiro— estaban en la base sin forma de consultarlas. */
        alPulsar: p => dialogoDetalle(p.id, cargar),
      }),
      n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
               texto: 'Un permiso vencido sin revocar significa que el plazo terminó y nadie '
                    + 'confirmó que el acceso se retirara. El sistema avisa 7 días antes y de '
                    + 'nuevo, como crítico, al vencerse.' }),
    ]));
  }

  await cargar();
  return zona;
}

function dialogoPermiso(catalogos, alTerminar) {
  const hoy = new Date().toISOString().slice(0, 10);

  /* El tipo decide de qué lista se elige. Se piden las dos al abrir y se cambia el selector sin
     volver a consultar: son listas cortas y así el cambio es instantáneo. */
  const zonaEjecutor = n('div');
  const tipoEjecutor = lista('ejecutor_tipo', [
    { valor: '', texto: 'Sin designar — el aviso irá al responsable del aplicativo' },
    { valor: 'area', texto: 'Un área' },
    { valor: 'usuario', texto: 'Una persona' },
  ], '');
  const zonaDestino = n('div');

  function pintarDestino(ejecutores) {
    if (!tipoEjecutor.value) {
      zonaDestino.replaceChildren(n('p', { clase: 'ayuda',
        texto: 'Sin nadie designado, el aviso irá a quien figure como responsable del '
             + 'aplicativo. Si tampoco lo hay, quedará solo en la bandeja del sistema.' }));
      return;
    }
    const esArea = tipoEjecutor.value === 'area';
    const opciones = (esArea ? ejecutores.areas : ejecutores.usuarios).map(x => ({
      valor: String(x.id),
      texto: x.nombre + (x.sin_correo ? '  (sin correo registrado)' : ''),
    }));
    const selector = lista(esArea ? 'ejecutor_area_id' : 'ejecutor_usuario_id',
                           opciones, '', { vacio: esArea ? 'Elige un área' : 'Elige una persona' });
    zonaDestino.replaceChildren(campo(esArea ? 'Área encargada' : 'Persona encargada', selector,
      esArea
        ? 'El aviso va al correo del responsable del área, tomado de su registro.'
        : 'El aviso va al correo de su cuenta.'));
  }

  zonaEjecutor.replaceChildren(
    campo('Tipo de encargado', tipoEjecutor), zonaDestino);
  api.obtener('/api/accesos/ejecutores').then(ejecutores => {
    pintarDestino(ejecutores);
    tipoEjecutor.addEventListener('change', () => pintarDestino(ejecutores));
  }).catch(() => {
    zonaDestino.replaceChildren(n('p', { clase: 'ayuda',
      texto: 'No se pudieron cargar las áreas ni las cuentas. Puedes designar el encargado '
           + 'después, desde la lista de permisos.' }));
  });
  dialogoForma({
    titulo: 'Conceder un permiso temporal',
    etiquetaGuardar: 'Conceder',
    ancho: true,
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: 'Esto registra una excepción, no la ejecuta' }),
        n('div', { texto: 'El acceso se concede en el aplicativo; acá queda documentado con su '
                        + 'plazo para que el sistema avise cuando toque retirarlo.' }),
      ]),
      n('div', { clase: 'fila c2', estilo: 'margin-top:14px' }, [
        campo('Persona', entrada('persona', { requerido: true, maximo: 160 }),
              'Quien recibe el acceso. Puede no tener cuenta en el SGR.'),
        campo('Cargo', lista('cargo_id',
          catalogos.cargos.map(x => ({ valor: String(x.id), texto: x.nombre })), '',
          { vacio: 'Sin indicar' }),
          'Si lo indicas, el sistema lo contrasta con la matriz.'),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Aplicativo', lista('aplicativo_id',
          catalogos.aplicativos.map(a => ({
            valor: String(a.id), texto: a.nombre + (a.critico ? '  (crítico)' : ''),
          })), '', { vacio: 'Elige uno' })),
        campo('Perfil', lista('perfil_id',
          catalogos.perfiles.map(p => ({
            valor: String(p.id), texto: p.nombre + (p.privilegiado ? '  (privilegiado)' : ''),
          })), '', { vacio: 'Elige uno' })),
      ]),
      campo('Motivo', entrada('motivo', { requerido: true, maximo: 2000 }),
            'Por qué se concede. Al menos 10 caracteres: es lo que se lee en una revisión.'),
      n('div', { clase: 'fila c2' }, [
        campo('Solicitado por', entrada('solicitado_por', { maximo: 160 })),
        campo('Aprobado por', entrada('aprobado_por', {
          requerido: true, maximo: 160, valor: 'Gerencia de Riesgos' })),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Desde', entrada('fecha_inicio', { tipo: 'date', requerido: true, valor: hoy })),
        campo('Hasta', entrada('fecha_fin', { tipo: 'date', requerido: true }),
              'El sistema avisará 7 días antes y al vencerse.'),
      ]),

      /* Quién ejecuta el retiro. El aviso de vencimiento va acá y no a quien aprobó: retirar un
         acceso lo hace mesa de ayuda o infraestructura, y avisar a la gerencia que lo autorizó
         no consigue que el acceso se retire. */
      n('hr', { estilo: 'margin:18px 0;border:none;border-top:1px solid var(--linea-sua)' }),
      n('div', { clase: 'rotulo', texto: 'Quién retira el acceso al vencer' }),
      n('p', { clase: 'ayuda', estilo: 'margin:3px 0 10px',
               texto: 'El recordatorio llega a quien lo retira, no a quien lo aprobó. Puede ser '
                    + 'un área —mesa de ayuda, infraestructura— o una persona concreta.' }),
      zonaEjecutor,
    ]),
    alGuardar: async datos => {
      if (!datos.aplicativo_id || !datos.perfil_id) {
        throw Object.assign(new Error('Elige el aplicativo y el perfil.'), { codigo: 422 });
      }
      await api.crear('/api/accesos/permisos', {
        ...datos,
        cargo_id: datos.cargo_id ? Number(datos.cargo_id) : null,
        aplicativo_id: Number(datos.aplicativo_id),
        perfil_id: Number(datos.perfil_id),
        ejecutor_tipo: datos.ejecutor_tipo || null,
        ejecutor_area_id: datos.ejecutor_area_id ? Number(datos.ejecutor_area_id) : null,
        ejecutor_usuario_id: datos.ejecutor_usuario_id
          ? Number(datos.ejecutor_usuario_id) : null,
      });
      nota('Permiso registrado. El sistema avisará antes del vencimiento.', 'hecho', 9);
      await alTerminar();
    },
  });
}

function dialogoRevocar(permiso, alTerminar) {
  dialogoForma({
    titulo: `Registrar el retiro del acceso de ${permiso.persona}`,
    etiquetaGuardar: 'Registrar',
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: 'El acceso se retira en el aplicativo; esto lo documenta' }),
        n('div', { texto: 'Por eso conviene la constancia: sin decir quién lo hizo y con qué '
                        + 'respaldo, la anotación no prueba nada ante una revisión.' }),
      ]),
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Constancia', entrada('constancia', {
          maximo: 2000, pista: 'Retirado en el core por TI, ticket SD-4471' }),
          'Quién lo retiró y con qué respaldo.'),
      ]),
    ]),
    alGuardar: async datos => {
      await api.crear(`/api/accesos/permisos/${permiso.id}/revocar`, datos);
      nota('Retiro registrado.', 'hecho');
      await alTerminar();
    },
  });
}

/* El detalle de un permiso. Se pide al servidor en lugar de reusar la fila de la tabla porque
   el detalle trae cosas que la lista no: el contraste con la matriz, los días de exceso y el
   momento en que se registró. */
async function dialogoDetalle(permisoId, alTerminar) {
  let d;
  try {
    d = await api.obtener(`/api/accesos/permisos/${permisoId}`);
  } catch (error) { notaError(error); return; }

  const dato = (etiqueta, valor, apunte) => n('div', { clase: 'dato-detalle' }, [
    n('div', { clase: 'rotulo', texto: etiqueta }),
    n('div', { texto: valor || '—' }),
    apunte ? n('div', { clase: 'sub', texto: apunte }) : null,
  ]);

  dialogo({
    titulo: `Acceso temporal de ${d.persona}`,
    ancho: true,
    contenido: n('div', {}, [
      n('div', { clase: 'aviso-forma ' + (d.excede_la_matriz ? 'alerta' : 'dato') }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: d.excede_la_matriz
                     ? 'Este permiso excede lo que la matriz prevé para el cargo'
                     : 'Coincide con lo que la matriz prevé para el cargo' }),
        n('div', { texto: d.perfil_previsto_en_matriz
          ? `La matriz prevé «${d.perfil_previsto_en_matriz}» y el permiso concede `
            + `«${d.perfil}».`
          : 'La matriz no prevé ningún acceso de este cargo a este aplicativo.' }),
      ]),

      n('div', { clase: 'rejilla-detalle' }, [
        dato('Persona', d.persona),
        dato('Cargo', d.cargo),
        dato('Aplicativo', d.aplicativo,
             (d.aplicativo_critico ? 'Aplicativo crítico. ' : '')
             + (d.responsable_aplicativo ? `Responsable: ${d.responsable_aplicativo}` : '')),
        dato('Perfil concedido', d.perfil, d.privilegiado ? 'Privilegio amplio' : ''),
        dato('Solicitado por', d.solicitado_por, 'Quien pidió el acceso'),
        dato('Aprobado por', d.aprobado_por, 'Quien lo autorizó'),
        dato('Desde', fecha(d.fecha_inicio)),
        dato('Hasta', fecha(d.fecha_fin),
             d.dias_restantes !== null ? `Faltan ${d.dias_restantes} día(s)` : ''),
        dato('Estado', d.estado,
             d.dias_de_exceso ? `Se excedió ${d.dias_de_exceso} día(s) del plazo` : ''),
        dato('Registrado el', fechaHora(d.registrado_en)),
        dato('Retiro registrado por', d.revocado_por,
             d.revocado_en ? `El ${fecha(d.revocado_en)}` : 'Todavía no se registró el retiro'),
        dato('Sustento adjunto', d.tiene_sustento ? 'Sí' : 'Falta'),
      ]),

      n('div', { estilo: 'margin-top:16px' }, [
        n('div', { clase: 'rotulo', texto: 'Motivo' }),
        n('p', { estilo: 'margin:3px 0 0', texto: d.motivo }),
      ]),

      d.constancia_revocacion
        ? n('div', { estilo: 'margin-top:14px' }, [
            n('div', { clase: 'rotulo', texto: 'Constancia del retiro' }),
            n('p', { estilo: 'margin:3px 0 0', texto: d.constancia_revocacion }),
          ])
        : null,

      n('div', { estilo: 'margin-top:18px' }, [
        n('div', { clase: 'rotulo', texto: 'Sustento del acceso' }),
        n('p', { clase: 'ayuda', estilo: 'margin:3px 0 8px',
                 texto: 'El correo o documento que autoriza este acceso.' }),
        tarjetaEvidencias('permiso_temporal', d.id, { compacto: true }),
      ]),
    ]),
    acciones: [
      n('button', { clase: 'boton', texto: 'Cerrar',
                    onClick: () => cerrarDialogo({ forzar: true }) }),
      (PUEDE_EDITAR() && d.estado !== 'Revocado')
        ? n('button', {
            clase: 'boton principal', texto: 'Registrar retiro',
            onClick: () => {
              cerrarDialogo({ forzar: true });
              dialogoRevocar({ id: d.id, persona: d.persona }, alTerminar);
            },
          })
        : null,
    ],
  });
}

/* ── Excepciones ──────────────────────────────────────────────────────────── */

async function panelExcepciones() {
  const zona = n('div');
  zona.replaceChildren(cargando('Contrastando los permisos con la matriz…'));
  let datos;
  try {
    datos = await api.obtener('/api/accesos/permisos/excepciones');
  } catch (error) {
    zona.replaceChildren(vistaVacia('No se pudo consultar.',
      (error && error.message) || 'Inténtalo de nuevo.'));
    return zona;
  }

  zona.replaceChildren(n('div', {}, [
    n('p', { estilo: 'margin:0 0 12px',
             texto: 'Permisos temporales que conceden algo que la matriz no prevé para el cargo. '
                  + 'Son los que importa revisar: uno que coincide con lo que el cargo ya '
                  + 'tendría no cambia nada.' }),
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
      cifra(datos.total, 'Excepciones', '', datos.total ? 'aviso' : 'calma'),
      cifra(datos.privilegiadas, 'Con perfil privilegiado', '',
            datos.privilegiadas ? 'alerta' : 'calma'),
      cifra(datos.vencidas_sin_revocar, 'Vencidas sin revocar', '',
            datos.vencidas_sin_revocar ? 'alerta' : 'calma'),
    ]),
    datos.total
      ? cuadro([
          { titulo: 'Persona', celda: x => x.persona },
          { titulo: 'Cargo', celda: x => x.cargo || '—' },
          { titulo: 'Aplicativo', celda: x => x.aplicativo },
          { titulo: 'Perfil', celda: x => n('span', {
              clase: 'perfil-marca' + (x.privilegiado ? ' privilegiado' : ''),
              texto: x.perfil }) },
          { titulo: 'En qué excede', celda: x => x.motivo },
          { titulo: 'Hasta', clase: 'cifra', celda: x => fecha(x.fecha_fin) },
          { titulo: 'Estado', clase: 'centro', celda: x => chip(x.estado, tonoEstado(x.estado)) },
        ], datos.excepciones)
      : vistaVacia('Ningún permiso temporal excede lo que prevé la matriz.',
          'Todos los vigentes coinciden con el perfil que el cargo ya tendría, o no hay '
          + 'permisos registrados.'),
  ]));
  return zona;
}

/* ── Qué pantallas concede cada perfil, por aplicativo ────────────────────
   Es el nivel que falta para poder juzgar la matriz: saber que el Cajero tiene perfil «Usuario»
   en el core no permite decidir si el acceso es adecuado, hay que saber qué permite ese perfil.

   Se arma por aplicativo y no en una rejilla global porque las pantallas son de cada sistema: una
   tabla que juntara las de todos tendría la mayoría de celdas vacías por definición. */

async function panelMapeo() {
  const zona = n('div');
  const selector = n('div');
  let elegido = null;

  async function pintarSelector() {
    let cat;
    try {
      cat = await api.obtener('/api/accesos/catalogos');
    } catch (error) { notaError(error); return; }

    const activos = cat.aplicativos.filter(a => a.activo);
    if (!activos.length) {
      selector.replaceChildren(vistaVacia('Todavía no hay aplicativos.',
        'Registra al menos uno en «Cargos y aplicativos».'));
      return;
    }
    if (!elegido) elegido = String(activos[0].id);

    const lista_ = lista('aplicativo',
      activos.map(a => ({
        valor: String(a.id), texto: a.nombre + (a.critico ? '  (crítico)' : ''),
      })), elegido);
    lista_.addEventListener('change', () => { elegido = lista_.value; cargar(); });

    selector.replaceChildren(n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'Qué pantallas de cada aplicativo concede cada perfil, y con qué nivel. '
                    + 'Es lo que permite juzgar si un acceso de la matriz es adecuado: sin esto, '
                    + 'aprobar la matriz es aprobar nombres de perfiles cuyo contenido nadie '
                    + 'documentó.' }),
      n('div', { clase: 'filtros' }, [
        n('span', { clase: 'rotulo', texto: 'Aplicativo' }),
        lista_,
      ]),
    ]));
  }

  async function cargar() {
    zona.replaceChildren(cargando('Armando el mapeo…'));
    let m;
    try {
      m = await api.obtener(`/api/accesos/aplicativos/${elegido}/mapeo`);
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo cargar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }
    const editable = PUEDE_EDITAR();
    const r = m.resumen;

    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:14px' }, [
        cifra(r.pantallas, 'Pantallas registradas'),
        cifra(r.perfiles, 'Perfiles que aplican',
              'Los que la matriz usa en este aplicativo'),
        cifra(`${r.cobertura_pct} %`, 'Cobertura del mapeo', '',
              r.cobertura_pct < 80 ? 'aviso' : 'calma'),
        cifra(r.escrituras_sobre_sensibles, 'Escrituras sobre pantallas sensibles', '',
              r.escrituras_sobre_sensibles ? 'aviso' : 'calma'),
      ]),

      editable
        ? n('button', {
            clase: 'boton', texto: 'Añadir una pantalla', estilo: 'margin-bottom:12px',
            onClick: () => dialogoPantalla(m.aplicativo, null, cargar),
          })
        : null,

      m.pantallas.length
        ? (m.perfiles.length
            ? rejillaMapeo(m, editable, cargar)
            : vistaVacia('Ningún perfil aplica todavía a este aplicativo.',
                'Asigna algún perfil a este aplicativo en la matriz, y aparecerá acá para '
                + 'detallar qué pantallas concede.'))
        : vistaVacia('Este aplicativo no tiene pantallas registradas.',
            'Añade sus pantallas, módulos o funciones para poder detallar qué concede cada '
            + 'perfil.'),

      m.pantallas.length
        ? n('div', { estilo: 'margin-top:16px' }, [
            n('div', { clase: 'rotulo', texto: 'Pantallas de este aplicativo' }),
            cuadro([
              { titulo: 'Pantalla', celda: x => x.nombre },
              { titulo: 'Sensible', clase: 'centro', celda: x => x.sensible
                  ? chip('Sensible', 'alto') : chip('No', 'neutro') },
              { titulo: 'Descripción', celda: x => x.descripcion || '—' },
              { titulo: '', clase: 'derecha', celda: x => editable
                  ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
                      n('button', { clase: 'boton menudo', texto: 'Editar',
                                    onClick: () => dialogoPantalla(m.aplicativo, x, cargar) }),
                      n('button', { clase: 'boton menudo peligro', texto: 'Eliminar',
                                    onClick: () => eliminarPantalla(x, cargar) }),
                    ])
                  : '' },
            ], m.pantallas, {}),
          ])
        : null,
    ]));
  }

  await pintarSelector();
  if (elegido) await cargar();
  return n('div', {}, [selector, zona]);
}

function rejillaMapeo(m, editable, alCambiar) {
  const cabecera = n('tr', {}, [
    n('th', { clase: 'esquina', texto: 'Perfil' }),
    ...m.pantallas.map(p => n('th', {
      clase: 'columna-app' + (p.sensible ? ' critico' : ''),
      title: (p.descripcion || '') + (p.sensible ? ' · Pantalla sensible' : ''),
    }, [n('span', { clase: 'nombre-app', texto: p.nombre })])),
  ]);

  const filas = m.filas.map(fila => n('tr', {}, [
    n('th', { clase: 'fila-cargo' }, [
      n('span', { texto: fila.perfil }),
      fila.privilegiado ? n('span', { clase: 'sub', texto: 'privilegiado' }) : null,
    ]),
    ...fila.accesos.map((celda, indice) => {
      const pantalla = m.pantallas[indice];
      const sospechoso = celda.nivel === 'escritura' && pantalla.sensible;
      return n('td', {
        clase: 'celda-acceso' + (celda.nivel ? '' : ' vacia')
             + (sospechoso ? ' privilegiado' : ''),
      }, [
        n('button', {
          clase: 'boton-celda', disabled: !editable,
          title: `${fila.perfil} — ${pantalla.nombre}: `
               + (celda.nivel ? ETIQUETA_MAPEO[celda.nivel] : 'sin acceso')
               + (pantalla.sensible ? '\nPantalla sensible.' : '')
               + (celda.observacion ? `\n${celda.observacion}` : '')
               + (editable ? '\nPulsa para cambiarlo.' : ''),
          texto: celda.nivel ? ETIQUETA_CORTA[celda.nivel] : '·',
          onClick: () => editable && dialogoNivel(fila, pantalla, celda, alCambiar),
        }),
      ]);
    }),
  ]));

  return n('div', {}, [
    n('div', { clase: 'leyenda-accesos' }, [
      n('span', { clase: 'rotulo', texto: 'Niveles' }),
      n('span', { clase: 'perfil-marca', texto: 'L — solo lectura' }),
      n('span', { clase: 'perfil-marca privilegiado', texto: 'E — lectura y escritura' }),
      n('span', { clase: 'perfil-marca vacia', texto: 'sin acceso' }),
    ]),
    n('div', { clase: 'envoltura-matriz' }, [
      n('table', { clase: 'matriz-accesos' }, [
        n('thead', {}, [cabecera]),
        n('tbody', {}, filas),
      ]),
    ]),
    n('p', { clase: 'ayuda', estilo: 'margin-top:10px',
             texto: 'Las columnas con fondo rojizo son pantallas sensibles. Una escritura sobre '
                  + 'una pantalla sensible se resalta: es lo que conviene revisar primero.' }),
  ]);
}

const ETIQUETA_MAPEO = { lectura: 'solo lectura', escritura: 'lectura y escritura' };
const ETIQUETA_CORTA = { lectura: 'L', escritura: 'E' };

function dialogoNivel(fila, pantalla, celda, alTerminar) {
  const selector = lista('nivel', [
    { valor: '', texto: 'Sin acceso' },
    { valor: 'lectura', texto: 'Solo lectura' },
    { valor: 'escritura', texto: 'Lectura y escritura' },
  ], celda.nivel || '');

  dialogoForma({
    titulo: `${fila.perfil} — ${pantalla.nombre}`,
    campos: n('div', {}, [
      pantalla.sensible
        ? n('p', { clase: 'aviso-forma alerta',
                   texto: 'Es una pantalla sensible: su uso indebido tiene consecuencia directa. '
                        + 'Conceder escritura acá conviene justificarlo.' })
        : null,
      pantalla.descripcion
        ? n('p', { clase: 'ayuda', estilo: 'margin:0 0 10px', texto: pantalla.descripcion })
        : null,
      campo('Nivel de acceso', selector,
            'Elegir «Sin acceso» retira la asignación.'),
      campo('Observación', entrada('observacion', { valor: celda.observacion || '' }),
            'Por qué este perfil necesita este nivel.'),
    ]),
    alGuardar: async datos => {
      const r = await api.poner('/api/accesos/mapeo', {
        perfil_id: fila.perfil_id,
        pantalla_id: pantalla.pantalla_id || pantalla.id,
        nivel: datos.nivel || '',
        observacion: datos.observacion || null,
      });
      nota(`${r.perfil} en ${r.pantalla}: ${r.nivel ? ETIQUETA_MAPEO[r.nivel] : 'sin acceso'}.`,
           'hecho');
      await alTerminar();
    },
  });
}

function dialogoPantalla(aplicativo, pantalla, alTerminar) {
  const editando = Boolean(pantalla);
  const sensible = n('input', { type: 'checkbox', name: 'sensible' });
  const activa = n('input', { type: 'checkbox', name: 'activa' });
  if (editando && pantalla.sensible) sensible.checked = true;
  if (!editando || pantalla.activa !== false) activa.checked = true;

  dialogoForma({
    titulo: editando
      ? `Modificar «${pantalla.nombre}»`
      : `Añadir una pantalla a «${aplicativo.nombre}»`,
    etiquetaGuardar: editando ? 'Guardar' : 'Añadir',
    campos: n('div', {}, [
      campo('Nombre de la pantalla', entrada('nombre', {
        requerido: true, maximo: 160, valor: editando ? pantalla.nombre : '' }),
        'Como se llame en el aplicativo: una pantalla, un módulo o una función.'),
      campo('Descripción', entrada('descripcion', {
        maximo: 500, valor: editando ? (pantalla.descripcion || '') : '' })),
      campo('Orden', entrada('orden', {
        tipo: 'number', paso: '1', min: 0,
        valor: editando ? pantalla.orden : 100 }),
        'Para ordenar las columnas de la rejilla.'),
      n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
        sensible, n('span', { texto: 'Es una pantalla sensible' }),
      ]),
      n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0',
               texto: 'Sensible es aquella cuyo uso indebido tiene consecuencia directa: aprobar '
                    + 'un desembolso, modificar una tasa, cerrar un periodo.' }),
      editando
        ? n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
            activa, n('span', { texto: 'La pantalla está activa' }),
          ])
        : null,
    ]),
    alGuardar: async datos => {
      const cuerpo = {
        nombre: datos.nombre,
        descripcion: datos.descripcion || null,
        orden: Number(datos.orden) || 100,
        sensible: sensible.checked,
      };
      if (editando) {
        await api.ajustar(`/api/accesos/pantallas/${pantalla.id}`,
                          { ...cuerpo, activa: activa.checked });
        nota('Pantalla actualizada.', 'hecho');
      } else {
        await api.crear(`/api/accesos/aplicativos/${aplicativo.id}/pantallas`, cuerpo);
        nota('Pantalla registrada.', 'hecho');
      }
      await alTerminar();
    },
  });
}

async function eliminarPantalla(pantalla, alTerminar) {
  if (!await confirmar({
    titulo: `Eliminar la pantalla «${pantalla.nombre}»`,
    mensaje: 'Se retirarán también las asignaciones de perfil que la referencian.\n\nAcá sí se '
           + 'borra en cascada, al contrario que con los cargos: una asignación sobre una '
           + 'pantalla que ya no existe no documenta nada.',
    etiqueta: 'Eliminar', peligro: true,
  })) return;
  try {
    const r = await api.borrar(`/api/accesos/pantallas/${pantalla.id}`);
    nota(`${r.mensaje}${r.asignaciones_retiradas
      ? ` Se retiraron ${r.asignaciones_retiradas} asignación(es).` : ''}`, 'hecho');
    await alTerminar();
  } catch (error) { notaError(error); }
}

/* ── Cargos, aplicativos y perfiles ───────────────────────────────────────── */

async function panelCatalogos() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Cargando los catálogos…'));
    let datos;
    let areas = [];
    try {
      datos = await api.obtener('/api/accesos/catalogos');
      /* Las áreas se piden acá para poder ofrecerlas al crear o editar un cargo. La tabla
         mostraba la columna «Área» y el formulario no la pedía: quedaba siempre en «—». */
      try { areas = await api.obtener('/api/areas'); } catch { areas = []; }
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo cargar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }
    const editable = PUEDE_EDITAR();

    zona.replaceChildren(n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 14px',
               texto: 'Para cargar muchos de una vez, usa las plantillas de Cargos y '
                    + 'Aplicativos en Administración → Importar.' }),

      tarjeta('Cargos — las filas de la matriz', n('div', {}, [
        editable ? n('button', { clase: 'boton', texto: 'Añadir un cargo',
                                 estilo: 'margin-bottom:12px',
                                 onClick: () => dialogoCargo(cargar, null, areas) }) : null,
        cuadro([
          { titulo: 'Cargo', celda: x => x.nombre },
          { titulo: 'Área', celda: x => x.area || '—' },
          { titulo: 'Descripción', celda: x => x.descripcion || '—' },
          { titulo: 'Estado', clase: 'centro', celda: x => x.activo
              ? chip('Activo', 'bajo') : chip('Inactivo', 'neutro') },
          { titulo: '', clase: 'derecha', celda: x => n('div', {
              estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              n('button', {
                clase: 'boton menudo', texto: 'Sustento',
                title: 'La descripción de puesto aprobada, o el correo de recursos humanos',
                onClick: () => dialogoSustentoCargo(x, cargar),
              }),
              editable ? n('button', {
                clase: 'boton menudo', texto: 'Editar',
                onClick: () => dialogoCargo(cargar, x, areas),
              }) : null,
              editable ? n('button', {
                clase: 'boton menudo peligro', texto: 'Eliminar',
                onClick: () => eliminarDelCatalogo('cargos', x, cargar),
              }) : null,
            ]) },
        ], datos.cargos, { vacio: 'Todavía no hay cargos registrados.' }),
      ])),

      tarjeta('Aplicativos — las columnas', n('div', {}, [
        editable ? n('button', { clase: 'boton', texto: 'Añadir un aplicativo',
                                 estilo: 'margin-bottom:12px',
                                 onClick: () => dialogoAplicativo(cargar) }) : null,
        cuadro([
          { titulo: 'Aplicativo', celda: x => x.nombre },
          { titulo: 'Responsable', celda: x => x.responsable || '—' },
          { titulo: 'Crítico', clase: 'centro',
            celda: x => x.critico ? chip('Crítico', 'alto') : chip('No', 'neutro') },
          { titulo: 'Descripción', celda: x => x.descripcion || '—' },
          { titulo: 'Estado', clase: 'centro', celda: x => x.activo
              ? chip('Activo', 'bajo') : chip('Inactivo', 'neutro') },
          { titulo: '', clase: 'derecha', celda: x => n('div', {
              estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              editable ? n('button', {
                clase: 'boton menudo', texto: 'Editar',
                onClick: () => dialogoAplicativo(cargar, x),
              }) : null,
              editable ? n('button', {
                clase: 'boton menudo peligro', texto: 'Eliminar',
                onClick: () => eliminarDelCatalogo('aplicativos', x, cargar),
              }) : null,
            ]) },
        ], datos.aplicativos, { vacio: 'Todavía no hay aplicativos registrados.' }),
      ])),

      tarjeta('Perfiles de acceso', n('div', {}, [
        n('p', { estilo: 'margin:0 0 12px',
                 texto: 'Los niveles que pueden asignarse en una celda. Cada aplicativo nombra '
                      + 'los suyos a su manera, así que el catálogo se amplía según haga falta. '
                      + 'Marca como privilegiado el que concede control amplio: eso permite '
                      + 'contar los accesos administrativos sin depender del nombre.' }),
        editable ? n('button', { clase: 'boton', texto: 'Añadir un perfil',
                                 estilo: 'margin-bottom:12px',
                                 onClick: () => dialogoPerfil(cargar) }) : null,
        cuadro([
          { titulo: 'Perfil', celda: x => n('span', {
              clase: 'perfil-marca' + (x.privilegiado ? ' privilegiado' : ''),
              texto: x.nombre }) },
          { titulo: 'Privilegiado', clase: 'centro',
            celda: x => x.privilegiado ? chip('Sí', 'alto') : chip('No', 'neutro') },
          { titulo: 'Descripción', celda: x => x.descripcion || '—' },
          { titulo: '', clase: 'derecha', celda: x => editable
              ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
                  n('button', { clase: 'boton menudo', texto: 'Editar',
                                onClick: () => dialogoPerfil(cargar, x) }),
                  n('button', { clase: 'boton menudo peligro', texto: 'Eliminar',
                                onClick: () => eliminarPerfil(x, cargar) }),
                ])
              : '' },
        ], datos.perfiles),
      ])),
    ]));
  }

  await cargar();
  return zona;
}

/* El mismo diálogo crea y edita. Renombrar un cargo es lo habitual —recursos humanos cambia la
   denominación de los puestos— y con un formulario aparte para editar habría dos sitios donde
   mantener las mismas validaciones. */
function dialogoCargo(alTerminar, cargo = null, areas = []) {
  const editando = Boolean(cargo);
  const activo = n('input', { type: 'checkbox', name: 'activo' });
  if (!editando || cargo.activo) activo.checked = true;

  dialogoForma({
    titulo: editando ? `Modificar «${cargo.nombre}»` : 'Añadir un cargo',
    etiquetaGuardar: editando ? 'Guardar' : 'Añadir',
    campos: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: editando
                 ? 'Renombrarlo no rompe nada: la matriz y los permisos siguen apuntando al '
                 + 'mismo cargo, así que el histórico de lo aprobado se conserva.'
                 : 'La matriz mapea cargos y no personas: describe el acceso que corresponde a '
                 + 'una posición, y lo que tenga cada persona se compara contra eso.' }),
      campo('Nombre del cargo', entrada('nombre', {
        requerido: true, maximo: 160, valor: editando ? cargo.nombre : '' }),
        'Debe ser único. No distingue mayúsculas.'),
      campo('Área', lista('area_id',
        areas.map(a => ({ valor: String(a.id), texto: a.nombre })),
        '', { vacio: 'Sin indicar' }),
        areas.length
          ? 'Permite revisar los accesos por unidad organizativa.'
          : 'Todavía no hay áreas registradas. Se cargan en Administración → Catálogos.'),
      campo('Descripción', entrada('descripcion', {
        maximo: 500, valor: editando ? (cargo.descripcion || '') : '' })),
      editando
        ? n('div', {}, [
            n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
              activo, n('span', { texto: 'El cargo está activo' }),
            ]),
            n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0',
                     texto: 'Desactivarlo lo saca de la matriz vigente sin borrar nada. Es lo '
                          + 'que corresponde cuando un puesto deja de existir pero su historia '
                          + 'debe conservarse.' }),
          ])
        : null,
    ]),
    alGuardar: async datos => {
      const cuerpo = {
        nombre: datos.nombre,
        area_id: datos.area_id ? Number(datos.area_id) : null,
        descripcion: datos.descripcion || null,
      };
      if (editando) {
        await api.ajustar(`/api/accesos/cargos/${cargo.id}`,
                          { ...cuerpo, activo: activo.checked });
        nota('Cargo actualizado.', 'hecho');
      } else {
        await api.crear('/api/accesos/cargos', cuerpo);
        nota('Cargo registrado.', 'hecho');
      }
      await alTerminar();
    },
  });
}

/* El sustento del cargo: la descripción de puesto aprobada, o el correo de recursos humanos que
   define sus funciones. Es lo que justifica los accesos que la matriz le asigna. */
function dialogoSustentoCargo(cargo, alTerminar) {
  dialogo({
    titulo: `Sustento del cargo «${cargo.nombre}»`,
    ancho: true,
    contenido: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: 'La descripción de puesto aprobada, o el correo de recursos humanos que '
                    + 'define sus funciones. Es lo que justifica los accesos que la matriz le '
                    + 'asigna.' }),
      panelEvidencias('cargo', cargo.id, { alCambiar: alTerminar }),
    ]),
  });
}

/* Eliminar consulta antes qué depende del registro: es mejor explicar que no se puede y por qué,
   que dejar intentarlo y devolver un rechazo. */
async function eliminarDelCatalogo(coleccion, registro, alTerminar) {
  const singular = coleccion === 'cargos' ? 'cargo' : 'aplicativo';
  let estado;
  try {
    estado = await api.obtener(`/api/accesos/${coleccion}/${registro.id}/dependencias`);
  } catch (error) { notaError(error); return; }

  if (!estado.eliminable) {
    await confirmar({
      titulo: `No se puede eliminar «${registro.nombre}»`,
      mensaje: `${estado.motivo_no_eliminable}\n\nPara sacarlo de la matriz conservando la `
             + 'historia, edítalo y desmarca «activo».',
      etiqueta: 'Entendido', soloAviso: true,
    });
    return;
  }

  if (!await confirmar({
    titulo: `Eliminar el ${singular} «${registro.nombre}»`,
    mensaje: 'No tiene accesos declarados ni permisos asociados, así que se puede borrar sin '
           + 'perder nada.\n\nSi lo que quieres es retirarlo de la matriz conservando su '
           + 'historia, edítalo y desmarca «activo» en lugar de borrarlo.',
    etiqueta: 'Eliminar', peligro: true,
  })) return;

  try {
    const r = await api.borrar(`/api/accesos/${coleccion}/${registro.id}`);
    nota(r.mensaje, 'hecho');
    await alTerminar();
  } catch (error) { notaError(error); }
}

function dialogoAplicativo(alTerminar, aplicativo = null) {
  const editando = Boolean(aplicativo);
  const critico = n('input', { type: 'checkbox', name: 'critico' });
  const activo = n('input', { type: 'checkbox', name: 'activo' });
  if (editando && aplicativo.critico) critico.checked = true;
  if (!editando || aplicativo.activo) activo.checked = true;

  dialogoForma({
    titulo: editando ? `Modificar «${aplicativo.nombre}»` : 'Añadir un aplicativo',
    etiquetaGuardar: editando ? 'Guardar' : 'Añadir',
    campos: n('div', {}, [
      campo('Nombre del aplicativo', entrada('nombre', {
        requerido: true, maximo: 160, valor: editando ? aplicativo.nombre : '' })),
      campo('Responsable', entrada('responsable', {
        maximo: 160, valor: editando ? (aplicativo.responsable || '') : '' }),
        'Quién administra los accesos de este sistema.'),
      n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
        critico, n('span', { texto: 'Es un aplicativo crítico' }),
      ]),
      n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0',
               texto: 'Crítico es aquel cuya indisponibilidad o mal uso afecta directamente la '
                    + 'operación o la información de los clientes.' }),
      campo('Descripción', entrada('descripcion', {
        maximo: 500, valor: editando ? (aplicativo.descripcion || '') : '' })),
      editando
        ? n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
            activo, n('span', { texto: 'El aplicativo está activo' }),
          ])
        : null,
    ]),
    alGuardar: async datos => {
      const cuerpo = { ...datos, critico: critico.checked };
      if (editando) {
        await api.ajustar(`/api/accesos/aplicativos/${aplicativo.id}`,
                          { ...cuerpo, activo: activo.checked });
        nota('Aplicativo actualizado.', 'hecho');
      } else {
        await api.crear('/api/accesos/aplicativos', cuerpo);
        nota('Aplicativo registrado.', 'hecho');
      }
      await alTerminar();
    },
  });
}

/* Un perfil NO se desactiva, al contrario que un cargo: o está en el catálogo o no. Desactivarlo
   dejaría celdas de la matriz apuntando a un perfil que ya no se puede elegir, que es un estado
   peor que no tenerlo. */
function dialogoPerfil(alTerminar, perfil = null) {
  const editando = Boolean(perfil);
  const privilegiado = n('input', { type: 'checkbox', name: 'privilegiado' });
  if (editando && perfil.privilegiado) privilegiado.checked = true;

  dialogoForma({
    titulo: editando ? `Modificar «${perfil.nombre}»` : 'Añadir un perfil de acceso',
    etiquetaGuardar: editando ? 'Guardar' : 'Añadir',
    campos: n('div', {}, [
      editando
        ? n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
                   texto: 'Renombrarlo no rompe nada: la matriz, los permisos temporales y el '
                        + 'mapeo de pantallas siguen apuntando al mismo perfil.' })
        : null,
      campo('Nombre del perfil', entrada('nombre', {
        requerido: true, maximo: 80, valor: editando ? perfil.nombre : '' }),
        'Como se llame en el aplicativo: «Supervisor», «Aprobador», «Consulta CTS».'),
      n('label', { clase: 'casilla', estilo: 'margin-top:10px' }, [
        privilegiado, n('span', { texto: 'Concede privilegios amplios' }),
      ]),
      n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0',
               texto: 'Márcalo si permite administrar el aplicativo, gestionar otros usuarios o '
                    + 'autorizar operaciones. Es lo que permite contar los accesos '
                    + 'administrativos sin depender de cómo se llame cada perfil.' }),
      campo('Descripción', entrada('descripcion', {
        maximo: 500, valor: editando ? (perfil.descripcion || '') : '' })),
    ]),
    alGuardar: async datos => {
      const cuerpo = { ...datos, privilegiado: privilegiado.checked };
      if (editando) {
        await api.ajustar(`/api/accesos/perfiles/${perfil.id}`, cuerpo);
        nota('Perfil actualizado.', 'hecho');
      } else {
        await api.crear('/api/accesos/perfiles', cuerpo);
        nota('Perfil añadido al catálogo.', 'hecho');
      }
      await alTerminar();
    },
  });
}

async function eliminarPerfil(perfil, alTerminar) {
  let estado;
  try {
    estado = await api.obtener(`/api/accesos/perfiles/${perfil.id}/dependencias`);
  } catch (error) { notaError(error); return; }

  if (!estado.eliminable) {
    await confirmar({
      titulo: `No se puede eliminar «${perfil.nombre}»`,
      mensaje: `${estado.motivo_no_eliminable}\n\nUn perfil no se desactiva: o está en el `
             + 'catálogo o no. Borrarlo con celdas apuntándolo las dejaría sin perfil.',
      etiqueta: 'Entendido', soloAviso: true,
    });
    return;
  }

  if (!await confirmar({
    titulo: `Eliminar el perfil «${perfil.nombre}»`,
    mensaje: 'No lo usa ninguna celda de la matriz, ningún permiso temporal ni ningún mapeo de '
           + 'pantallas, así que se puede borrar sin perder nada.',
    etiqueta: 'Eliminar', peligro: true,
  })) return;

  try {
    const r = await api.borrar(`/api/accesos/perfiles/${perfil.id}`);
    nota(r.mensaje, 'hecho');
    await alTerminar();
  } catch (error) { notaError(error); }
}
