/* Gobierno: agenda de pendientes, administración y pista de auditoría.

   La agenda es la pantalla de arranque del gestor de riesgos: reúne en una sola
   consulta lo que venció y lo que vence pronto, para no tener que recorrer cinco
   pantallas averiguando qué falta. */

import { api, puede, sesion } from '../api.js';
import { panelCobertura } from './evidencias.js';
import { panelApetito } from './apetito.js';
import { panelActividad, panelRoles } from './accesos.js';
import { panelImportacion } from './importacion.js';
import { panelApariencia } from './apariencia.js';
import { panelSegundoFactorAdmin } from './segundofactor.js';
import { panelPerfilesDetalle } from './perfiles_detalle.js';
import { panelSupervision } from './supervision.js';
import { panelDirectorio } from './directorio.js';
import {
  aNumeros, area, buscador, campo, cargando, chip, confirmar, cuadro, cuadroRemoto, dialogo,
  dialogoForma, entrada,
  entradaClave, entero, fallasDeClave, fecha, fechaHora, lista, n, nota, notaError,
  cerrarDialogo, panelRequisitosClave, pestanas, pct, progreso, reparto, score, soles,
  tarjeta, vaciar,
} from '../ui.js';

/* Orden en que se presentan los niveles de criticidad, de menor a mayor gravedad */
const ORDEN_CRITICIDAD = ['Bajo', 'Moderado', 'Alto', 'Muy alto', 'Sin evaluar'];

/* ══════════════════════════════════════════════════════════════════════════
   AGENDA
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaAgenda() {
  const agenda = await api.obtener('/api/seguimiento/agenda', { dias: 30 });
  const v = agenda.vencido;
  const p = agenda.proximo;

  const bloques = [];

  const seccion = (titulo, apunte, columnas, filas, vacio) => {
    if (!filas.length) return null;
    bloques.push(tarjeta(titulo, n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'padding:0 16px 12px', texto: apunte }),
      cuadro(columnas, filas, { vacio }),
    ]), n('span', { clase: 'rotulo', texto: `${entero(filas.length)} pendiente(s)` }), true));
  };

  seccion('Planes de acción vencidos',
    'Superaron su fecha de compromiso sin cerrarse.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Acción', celda: x => x.accion },
      { titulo: 'Responsable', celda: x => x.responsable || '—' },
      { titulo: 'Vencía', clase: 'cifra', celda: x => fecha(x.fecha_compromiso) },
      { titulo: 'Atraso', clase: 'cifra derecha', celda: x => `${entero(Math.abs(x.dias))} d` },
      { titulo: 'Avance', celda: x => progreso(x.avance, 'vencido') },
      { titulo: 'Replanteos', clase: 'cifra centro', celda: x => entero(x.replanteos) },
    ], v.planes_vencidos);

  seccion('Riesgos con reevaluación atrasada',
    'Su fecha de próxima evaluación ya pasó.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Riesgo', celda: x => x.nombre },
      { titulo: 'Criticidad', clase: 'centro', celda: x => chip(x.criticidad_residual || 'Sin evaluar') },
      { titulo: 'Responsable', celda: x => x.responsable || '—' },
      { titulo: 'Vencía', clase: 'cifra', celda: x => fecha(x.fecha) },
      { titulo: 'Atraso', clase: 'cifra derecha', celda: x => `${entero(Math.abs(x.dias))} d` },
    ], v.riesgos_por_reevaluar);

  seccion('Controles con evaluación atrasada',
    'Mientras no se reevalúen, el riesgo residual descansa en una calificación antigua.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Control', celda: x => x.nombre },
      { titulo: 'Efectividad', clase: 'centro', celda: x => chip(x.efectividad || 'Sin evaluar') },
      { titulo: 'Responsable', celda: x => x.responsable || '—' },
      { titulo: 'Vencía', clase: 'cifra', celda: x => fecha(x.fecha) },
      { titulo: '', clase: 'derecha',
        celda: x => n('a', { clase: 'boton menudo', href: `#/riesgos/${x.riesgo_id}`, texto: 'Ver riesgo' }) },
    ], v.controles_por_reevaluar);

  seccion('Indicadores sin medir',
    'La medición del periodo está atrasada, así que el semáforo no refleja la situación actual.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Indicador', celda: x => x.nombre },
      { titulo: 'Frecuencia', celda: x => x.frecuencia },
      { titulo: 'Última medición', clase: 'cifra', celda: x => fecha(x.ultima_medicion) },
      { titulo: 'Vencía', clase: 'cifra', celda: x => fecha(x.vencia) },
      { titulo: '', clase: 'derecha',
        celda: x => n('a', { clase: 'boton menudo', href: `#/indicadores/${x.id}`, texto: 'Medir' }) },
    ], v.indicadores_sin_medir);

  seccion('Eventos sin análisis de causa raíz',
    'El importe quedó registrado, pero no el aprendizaje.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Evento', celda: x => x.titulo },
      { titulo: 'Descubierto', clase: 'cifra', celda: x => fecha(x.fecha_descubrimiento) },
      { titulo: 'Pérdida neta', clase: 'cifra derecha', celda: x => soles(x.perdida_neta) },
    ], v.eventos_sin_causa_raiz);

  seccion('Indicadores en alerta',
    'En ámbar o rojo: exigen decidir si corresponde un plan de acción.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Indicador', celda: x => x.nombre },
      { titulo: 'Valor', clase: 'cifra derecha', celda: x => `${score(x.valor_actual)} ${x.unidad}` },
      { titulo: 'Estado', clase: 'centro', celda: x => chip(x.estado) },
      { titulo: 'Tendencia', celda: x => x.tendencia },
      { titulo: '', clase: 'derecha',
        celda: x => n('a', { clase: 'boton menudo', href: `#/indicadores/${x.id}`, texto: 'Ver' }) },
    ], agenda.alertas.indicadores_en_alerta);

  seccion('Vence en los próximos 30 días',
    'Planes de acción y reevaluaciones con fecha próxima.',
    [
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Qué', celda: x => x.accion || x.nombre },
      { titulo: 'Responsable', celda: x => x.responsable || '—' },
      { titulo: 'Fecha', clase: 'cifra', celda: x => fecha(x.fecha_compromiso || x.fecha) },
      { titulo: 'Faltan', clase: 'cifra derecha', celda: x => `${entero(x.dias)} d` },
    ], [...p.planes_por_vencer, ...p.riesgos_por_reevaluar]);

  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: `Al ${fecha(agenda.fecha)}` }),
        n('h1', { texto: 'Agenda' }),
        n('p', {
          clase: 'apunte',
          texto: agenda.total_pendientes
            ? `${entero(agenda.total_pendientes)} asunto(s) requieren atención.`
            : 'Nada vencido ni en alerta.',
        }),
      ]),
      puede('config:administrar')
        ? n('div', { clase: 'acciones-vista' }, [
            n('button', {
              clase: 'boton', texto: 'Revisar vencimientos ahora',
              onClick: async e => {
                e.target.disabled = true;
                e.target.textContent = 'Revisando…';
                try {
                  const r = await api.crear('/api/notificaciones/vigilancia/ejecutar');
                  nota(r.avisos_emitidos
                    ? `${r.avisos_emitidos} aviso(s) nuevos en la bandeja.`
                    : 'Sin novedades: no hay avisos nuevos que emitir.');
                  window.dispatchEvent(new CustomEvent('sgr:recargar'));
                } catch (error) { notaError(error); }
              },
            }),
          ])
        : null,
    ]),
    ...(bloques.length ? bloques : [tarjeta(null, n('div', { clase: 'vacio' }, [
      n('div', { clase: 'titular', texto: 'La agenda está limpia.' }),
      n('div', { texto: 'No hay planes vencidos, reevaluaciones atrasadas ni indicadores en alerta.' }),
    ]))]),
  ]);
}

/* ══════════════════════════════════════════════════════════════════════════
   AUDITORÍA
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaAuditoria() {
  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Tercera línea de defensa' }),
        n('h1', { texto: 'Auditoría' }),
        n('p', {
          clase: 'apunte',
          texto: 'Cada creación, modificación, evaluación y aprobación queda asentada con su autor, '
               + 'la fecha y los valores anteriores. Las contraseñas nunca se copian a la pista.',
        }),
      ]),
    ]),
    pestanas([
      { clave: 'asientos', titulo: 'Cambios registrados', dibujar: panelAsientos },
      { clave: 'actividad', titulo: 'Actividad de los usuarios', dibujar: panelActividad },
      { clave: 'accesos', titulo: 'Intentos de acceso', dibujar: panelAccesos },
      { clave: 'agregado', titulo: 'Resumen', dibujar: panelResumenAuditoria },
    ]),
  ]);
}

function panelAsientos() {
  const filtros = { entidad: '', accion: '', usuario: '', limite: 200 };
  const zona = n('div');

  const barra = n('div', { clase: 'filtros' }, [
    campo('Entidad', lista('entidad', [
      'riesgo', 'control', 'plan_accion', 'evento_riesgo', 'kri', 'seguimiento',
      'usuario', 'rol', 'configuracion', 'area', 'proceso', 'activo_informacion',
    ], '', { vacio: 'Todas' })),
    campo('Acción', lista('accion', [
      'crear', 'editar', 'eliminar', 'evaluar', 'aprobar', 'validar', 'medir',
      'cerrar', 'acceder', 'cerrar_sesion', 'configurar',
    ], '', { vacio: 'Todas' })),
    campo('Usuario', entrada('usuario', { pista: 'Nombre de usuario' })),
  ]);
  barra.querySelectorAll('select, input').forEach(c =>
    c.addEventListener('change', () => { filtros[c.name] = c.value; cargar(); }));

  /* La pista de auditoría se pide por tramos, no entera.
     Es la tabla que más crece del sistema —una fila por cada cambio, para siempre— y traerla
     completa para que el navegador recorte deja de sostenerse mucho antes de lo que parece.
     El servidor devuelve el total, y con eso se navega sin pedir nada más. */
  const tabla = cuadroRemoto([
    { titulo: 'Cuándo', clase: 'cifra', celda: a => fechaHora(a.creado_en) },
    { titulo: 'Quién', celda: a => a.usuario_texto || '—' },
    { titulo: 'Acción', clase: 'centro', celda: a => chip(a.accion, 'marca') },
    { titulo: 'Entidad', celda: a => `${a.entidad}${a.entidad_id ? ' #' + a.entidad_id : ''}` },
    { titulo: 'Detalle', celda: a => a.descripcion || '—' },
    { titulo: '', clase: 'derecha', celda: a => (a.valores_antes || a.valores_despues)
        ? n('button', { clase: 'boton menudo', texto: 'Ver cambios',
                        onClick: () => verCambios(a) })
        : '' },
  ], tramo => api.obtener('/api/auditoria', { ...filtros, ...tramo }),
     { vacio: 'Ningún asiento coincide con los filtros.' });

  function cargar() {
    // Al cambiar un filtro se vuelve a la primera página: quedarse en la siete de un resultado
    // que ahora tiene dos páginas mostraría una tabla vacía sin explicación.
    tabla.recargar();
  }

  zona.replaceChildren(tarjeta('Pista de auditoría', tabla, null, true));
  return n('div', {}, [tarjeta(null, barra), zona]);
}

function verCambios(asiento) {
  const claves = [...new Set([
    ...Object.keys(asiento.valores_antes || {}),
    ...Object.keys(asiento.valores_despues || {}),
  ])].sort();

  dialogo({
    titulo: `${asiento.accion} · ${asiento.entidad} #${asiento.entidad_id || ''}`,
    ancho: true,
    contenido: n('div', {}, [
      n('p', { clase: 'ayuda', texto: `${fechaHora(asiento.creado_en)} · ${asiento.usuario_texto || '—'}` }),
      asiento.descripcion ? n('p', { texto: asiento.descripcion }) : null,
      cuadro([
        { titulo: 'Campo', celda: k => k },
        { titulo: 'Antes', celda: k => formatearValor((asiento.valores_antes || {})[k]) },
        { titulo: 'Después', celda: k => formatearValor((asiento.valores_despues || {})[k]) },
      ], claves, { vacio: 'Sin detalle de campos.' }),
    ]),
  });
}

function formatearValor(valor) {
  if (valor === null || valor === undefined) return '—';
  if (typeof valor === 'boolean') return valor ? 'Sí' : 'No';
  if (typeof valor === 'object') return JSON.stringify(valor);
  return String(valor);
}

function panelAccesos() {
  return tarjeta('Intentos de acceso', cuadroRemoto([
    { titulo: 'Cuándo', clase: 'cifra', celda: a => fechaHora(a.fecha) },
    { titulo: 'Usuario', celda: a => a.usuario },
    { titulo: 'Resultado', clase: 'centro',
      celda: a => a.exitoso ? chip('Concedido', 'verde') : chip('Rechazado', 'rojo') },
    { titulo: 'Motivo', celda: a => a.motivo || '—' },
    { titulo: 'Origen', clase: 'cifra', celda: a => a.origen_ip || '—' },
  ], tramo => api.obtener('/api/auditoria/accesos', tramo),
     { vacio: 'Sin intentos registrados.' }), null, true);
}

async function panelResumenAuditoria() {
  const r = await api.obtener('/api/auditoria/resumen', { dias: 30 });
  return n('div', {}, [
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(r.total_asientos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Asientos en 30 días' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(r.accesos.exitosos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Accesos concedidos' }),
      ]),
      n('div', { clase: 'cifrero' + (r.accesos.fallidos ? ' aviso' : '') }, [
        n('div', { clase: 'valor', texto: entero(r.accesos.fallidos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Accesos rechazados' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(Object.keys(r.por_usuario).length) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Usuarios con actividad' }),
      ]),
    ]),
    n('div', { clase: 'rejilla c3' }, [
      tarjeta('Por acción', reparto(r.por_accion)),
      tarjeta('Por entidad', reparto(r.por_entidad)),
      tarjeta('Por usuario', reparto(r.por_usuario)),
    ]),
  ]);
}

/* ══════════════════════════════════════════════════════════════════════════
   ADMINISTRACIÓN
   ══════════════════════════════════════════════════════════════════════════ */

export async function vistaAdministracion(filtros = {}) {
  const solapas = [];
  if (puede('catalogo:ver')) {
    solapas.push({ clave: 'areas', titulo: 'Áreas', dibujar: panelAreas });
    solapas.push({ clave: 'procesos', titulo: 'Procesos', dibujar: panelProcesos });
    solapas.push({ clave: 'activos', titulo: 'Activos de información', dibujar: panelActivos });
  }
  if (puede('usuario:administrar')) {
    solapas.push({ clave: 'segundo-factor', titulo: 'Verificación en dos pasos',
                   dibujar: panelSegundoFactorAdmin });
  }
  /* El detalle de los perfiles va con «usuario:ver» y no con «usuario:administrar»: auditoría
     necesita revisar el alcance de cada perfil sin poder modificarlo. */
  if (puede('usuario:ver')) {
    solapas.push({ clave: 'detalle-perfiles', titulo: 'Detalle de perfiles',
                   dibujar: panelPerfilesDetalle });
    /* Con «usuario:ver» y no con «usuario:administrar»: auditoría necesita revisar la línea de
       reporte, y el propio panel oculta los botones a quien no puede designar. */
    solapas.push({ clave: 'supervision', titulo: 'Línea de reporte',
                   dibujar: panelSupervision });
  }
  if (puede('usuario:ver')) {
    solapas.push({ clave: 'usuarios', titulo: 'Usuarios', dibujar: panelUsuarios });
    solapas.push({ clave: 'roles', titulo: 'Roles y accesos', dibujar: panelRoles });
    /* Va junto a «Usuarios» porque es de donde salen las cuentas. Con «usuario:ver» se
       consulta el estado de la conexión; los botones que escriben los oculta el propio
       panel a quien no tenga «usuario:administrar». */
    solapas.push({ clave: 'directorio', titulo: 'Directorio corporativo',
                   dibujar: panelDirectorio });
  }
  if (puede('catalogo:ver')) {
    solapas.push({ clave: 'importar', titulo: 'Importar', dibujar: panelImportacion });
    solapas.push({ clave: 'apariencia', titulo: 'Apariencia', dibujar: panelApariencia });

    solapas.push({ clave: 'apetito', titulo: 'Apetito de pérdida', dibujar: panelApetito });
    solapas.push({ clave: 'calibracion', titulo: 'Calibración', dibujar: panelCalibracion });
    solapas.push({ clave: 'metodologia', titulo: 'Metodología', dibujar: panelMetodologia });
    solapas.push({ clave: 'parametros', titulo: 'Parámetros', dibujar: panelParametros });
  }
  if (puede('control:ver')) {
    solapas.push({ clave: 'evidencia', titulo: 'Evidencia documental',
                   dibujar: panelCobertura });
  }
  if (puede('reporte:ver')) {
    solapas.push({ clave: 'vigilancia', titulo: 'Vigilancia', dibujar: panelVigilancia });
  }

  return n('div', {}, [
    n('div', { clase: 'encabezado-vista' }, [
      n('div', {}, [
        n('div', { clase: 'rotulo', texto: 'Configuración del sistema' }),
        n('h1', { texto: 'Administración' }),
        n('p', {
          clase: 'apunte',
          texto: 'Catálogos institucionales, usuarios y parámetros metodológicos. '
               + 'Los umbrales y pesos se ajustan aquí, sin tocar el código.',
        }),
      ]),
    ]),
    /* La solapa inicial puede venir en la dirección: así los contadores del tablero pueden
       llevar directamente a «Procesos» o «Activos» en lugar de dejar a la persona buscando la
       pestaña entre diecisiete. */
    pestanas(solapas, solapas.some(s => s.clave === filtros.solapa) ? filtros.solapa : undefined),
  ]);
}

/* ── Catálogos ──────────────────────────────────────────────────────────── */

function panelAreas() {
  const zona = n('div');
  const puedeEditar = puede('catalogo:administrar');
  /* Eliminar de la base es atribución del administrador, no de la segunda línea de
     defensa: «catalogo:administrar» lo tiene también Gestor de Riesgos. */
  const puedeEliminar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const areas = await api.obtener('/api/areas');
    const nueva = puedeEditar ? n('button', {
      clase: 'boton principal menudo', texto: 'Crear área', onClick: () => forma(null),
    }) : null;

    zona.replaceChildren(tarjeta('Áreas', buscador({
      filas: areas,
      pista: 'Buscar por código, área o responsable…',
      texto: a => [a.codigo, a.nombre, a.responsable].join(' '),
      filtros: [
        { etiqueta: 'Línea de defensa', valor: a => a.linea_defensa
            ? `${a.linea_defensa}ª línea` : null },
        { etiqueta: 'Estado', valor: a => a.activo ? 'Activa' : 'Dada de baja',
          orden: ['Activa', 'Dada de baja'] },
      ],
      pintar: visibles => cuadro([
      { titulo: 'Código', clase: 'codigo', celda: a => a.codigo },
      { titulo: 'Área', celda: a => a.nombre },
      { titulo: 'Responsable', celda: a => a.responsable || '—' },
      { titulo: 'Línea de defensa', clase: 'centro', celda: a => `${a.linea_defensa}ª` },
      { titulo: 'Estado', clase: 'centro',
        celda: a => a.activo ? chip('Vigente', 'verde') : chip('De baja', 'neutro') },
      { titulo: '', clase: 'derecha', celda: a => puedeEditar
          ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              n('button', { clase: 'boton menudo', texto: 'Editar',
                            onClick: () => forma(a) }),
              puedeEliminar
                ? n('button', { clase: 'boton menudo peligro', texto: 'Eliminar',
                                onClick: () => eliminarDeCatalogo('/api/areas', a, 'el área',
                                                                  cargar) })
                : null,
            ]) : '' },
    ], visibles, {
      vacio: 'Todavía no hay áreas registradas.',
      invitacion: 'Las áreas permiten atribuir cada riesgo a su responsable y a su línea de defensa.',
      accion: nueva,
    }),
    }), nueva, true));
  }

  function forma(a) {
    dialogoForma({
      titulo: a ? `Editar ${a.codigo}` : 'Crear área',
      campos: [
        campo('Código', entrada('codigo', { valor: a && a.codigo, requerido: true })),
        campo('Nombre', entrada('nombre', { valor: a && a.nombre, requerido: true })),
        campo('Responsable', entrada('responsable', { valor: a && a.responsable })),
        campo('Correo del responsable', entrada('correo_responsable', {
          tipo: 'email', valor: a && a.correo_responsable })),
        campo('Línea de defensa', lista('linea_defensa', [
          { valor: 1, texto: '1ª — áreas operativas y de negocio' },
          { valor: 2, texto: '2ª — riesgos y cumplimiento' },
          { valor: 3, texto: '3ª — auditoría interna' },
        ], a ? a.linea_defensa : 1, { vacio: false })),
      ],
      alGuardar: async datos => {
        aNumeros(datos, ['linea_defensa']);
        if (a) await api.ajustar(`/api/areas/${a.id}`, datos);
        else await api.crear('/api/areas', datos);
        nota(a ? 'Área actualizada.' : 'Área creada.');
        await cargar();
      },
    });
  }

  cargar();
  return zona;
}

/* ── Eliminar un registro de catálogo ─────────────────────────────────────────

   Distinto de dar de baja. Dar de baja oculta y conserva el historial —lo correcto para algo
   que la entidad usó y dejó de usar—. Eliminar borra, y es para lo que nunca debió existir: un
   código mal escrito, una fila duplicada de una importación.

   Solo aparece para quien tiene «config:administrar», que de los seis perfiles es únicamente
   Administrador. Los demás ven el registro y no el botón.

   El servidor comprueba las referencias y se niega si algo lo usa, así que este botón no puede
   dejar registros huérfanos aunque alguien confirme sin leer. */
async function eliminarDeCatalogo(ruta, registro, etiqueta, alTerminar) {
  const nombre = registro.nombre || registro.codigo;
  const seguir = await confirmar({
    titulo: `Eliminar ${etiqueta} «${nombre}»`,
    mensaje: 'Se borra de la base de datos y NO se puede deshacer.\n\n'
           + 'Si este registro se usó alguna vez, dale de baja en su lugar: se oculta de los '
           + 'listados y conserva su historial, que es lo que puede pedir una revisión.\n\n'
           + 'El sistema se negará si algún riesgo, control o evento lo referencia.',
    etiqueta: 'Eliminar definitivamente',
    peligro: true,
  });
  if (!seguir) return;
  try {
    const r = await api.borrar(`${ruta}/${registro.id}/definitivo`);
    nota(r.mensaje, 'hecho');
    await alTerminar();
  } catch (error) { notaError(error); }
}

/* El color del nivel. Alto en rojo, medio en ámbar, bajo neutro: el mismo criterio que la
   matriz de riesgos, para que la escala se lea igual en las dos pantallas. */
const TONO_CRITICIDAD = { Alto: 'rojo', Medio: 'ambar', Bajo: 'neutro' };

function panelProcesos() {
  const zona = n('div');
  const puedeEditar = puede('catalogo:administrar');
  /* Eliminar de la base es atribución del administrador, no de la segunda línea de
     defensa: «catalogo:administrar» lo tiene también Gestor de Riesgos. */
  const puedeEliminar = puede('config:administrar');
  let cuentas = [];

  /* ── Selector de responsable ─────────────────────────────────────────────
     Se usa igual en el proceso y en el subproceso, y resuelve las dos situaciones que se dan
     de verdad: la persona tiene cuenta en el sistema, o todavía no la tiene.

     Cuando se elige una cuenta, el nombre y el correo dejan de escribirse: se leen de esa
     cuenta y se mantienen solos. Cuando se escribe a mano, quedan como texto. Lo que no se
     admite es lo intermedio —una cuenta elegida y además un nombre tecleado distinto—, porque
     entonces nadie sabría cuál de los dos es el bueno. */
  function selectorResponsable(reg, prefijo) {
    const opciones = cuentas.map(u => ({ valor: u.id, texto: `${u.nombre} · ${u.correo}` }));
    const lCuenta = lista('responsable_id', opciones, reg && reg.responsable_id,
                          { vacio: '— escribir a mano —' });
    const eNombre = entrada('responsable', { valor: reg && reg.responsable });
    const eCorreo = entrada('correo_responsable', {
      tipo: 'email', valor: reg && reg.correo_responsable });

    const manual = n('div', {}, [
      campo('Nombre del responsable', eNombre),
      campo('Correo del responsable', eCorreo,
            'Sin correo, a esa persona no le llega ningún aviso del sistema.'),
    ]);

    const anotado = n('p', { clase: 'ayuda', estilo: 'margin:-4px 0 12px' });

    function refrescar() {
      const conCuenta = !!lCuenta.value;
      manual.hidden = conCuenta;
      if (conCuenta) {
        const u = cuentas.find(x => String(x.id) === String(lCuenta.value));
        anotado.textContent = u
          ? `Los avisos irán a ${u.correo}. Si esa persona cambia de correo, el sistema lo `
            + 'toma solo: no hay que volver acá.'
          : '';
        anotado.hidden = false;
      } else {
        anotado.hidden = true;
      }
    }
    lCuenta.addEventListener('change', refrescar);
    refrescar();

    return {
      nodos: [
        campo(prefijo, lCuenta,
              'Elige una cuenta del sistema, o «escribir a mano» si la persona todavía no '
              + 'tiene cuenta.'),
        anotado,
        manual,
      ],
      // Con cuenta elegida se limpian los campos tecleados: dejarlos guardados crearía un
      // segundo nombre y un segundo correo que nadie volvería a revisar.
      recoger(datos) {
        if (datos.responsable_id) {
          datos.responsable = null;
          datos.correo_responsable = null;
        } else {
          datos.responsable_id = null;
        }
      },
    };
  }

  async function cargar() {
    zona.replaceChildren(cargando());
    const [procesos, areas, responsables] = await Promise.all([
      api.obtener('/api/procesos'), api.obtener('/api/areas'),
      api.obtener('/api/procesos/responsables').catch(() => []),
    ]);
    cuentas = responsables;

    const nuevo = puedeEditar ? n('button', {
      clase: 'boton principal menudo', texto: 'Crear proceso', onClick: () => forma(null, areas),
    }) : null;

    zona.replaceChildren(tarjeta('Procesos', buscador({
      filas: procesos,
      pista: 'Buscar por código, proceso, subproceso o responsable…',
      texto: p => [p.codigo, p.nombre, p.tipo, p.criticidad, p.responsable_nombre,
                   p.responsable_correo,
                   (p.subprocesos || []).map(s => `${s.codigo} ${s.nombre} ${s.responsable_nombre || ''}`).join(' ')]
                  .join(' '),
      /* Los filtros de esta pantalla. Con sesenta y seis procesos, escribir en la caja obliga
         a saber qué se busca; con los filtros se puede llegar por descarte —«los operativos de
         criticidad alta»— que es como se revisa una matriz. */
      filtros: [
        { etiqueta: 'Tipo', valor: p => p.tipo,
          orden: ['Estratégico', 'Operativo', 'Apoyo'] },
        { etiqueta: 'Criticidad', valor: p => p.criticidad,
          orden: ['Alto', 'Medio', 'Bajo'] },
        { etiqueta: 'Área', valor: p => (areas.find(a => a.id === p.area_id) || {}).nombre },
        { etiqueta: 'Responsable', valor: p => p.responsable_nombre },
        { etiqueta: 'Subprocesos', orden: ['Con subprocesos', 'Sin subprocesos'],
          valor: p => (p.subprocesos || []).some(s => s.activo)
            ? 'Con subprocesos' : 'Sin subprocesos' },
      ],
      pintar: visibles => cuadro([
      { titulo: 'Código', clase: 'codigo', celda: p => p.codigo },
      { titulo: 'Proceso', celda: p => n('div', {}, [
          n('div', { texto: p.nombre }),
          (p.subprocesos || []).filter(s => s.activo).length
            ? n('div', { clase: 'sub', estilo: 'margin-top:3px' },
                p.subprocesos.filter(s => s.activo).map(s => n('div', {}, [
                  chip(s.criticidad || 'Bajo', TONO_CRITICIDAD[s.criticidad] || 'neutro'),
                  n('span', { texto: ` ${s.nombre} — ` }),
                  n('span', {
                    estilo: s.responsable_propio ? '' : 'color:var(--niebla);font-style:italic',
                    texto: s.responsable_nombre
                      ? (s.responsable_propio ? s.responsable_nombre
                                              : `${s.responsable_nombre} (del proceso)`)
                      : 'sin responsable',
                  }),
                ])))
            : null,
        ]) },
      { titulo: 'Tipo', celda: p => p.tipo },
      /* La criticidad se fija en el subproceso, no acá: un proceso amplio no tiene un solo
         nivel. Esta columna muestra el MÁS ALTO de sus subprocesos, para poder ver de un
         vistazo qué procesos contienen algo crítico. */
      { titulo: 'Criticidad', clase: 'centro',
        celda: p => (p.subprocesos || []).some(s => s.activo)
          ? n('div', {}, [
              chip(p.criticidad || 'Bajo', TONO_CRITICIDAD[p.criticidad] || 'neutro'),
              n('div', { clase: 'sub', estilo: 'margin-top:2px;font-size:10px',
                         texto: 'la mayor de sus subprocesos' }),
            ])
          : n('span', { clase: 'sub', texto: 'sin subprocesos' }) },
      { titulo: 'Responsable', celda: p => p.responsable_nombre
          ? n('div', {}, [
              n('div', { texto: p.responsable_nombre }),
              p.responsable_correo
                ? n('span', { clase: 'sub', texto: p.responsable_correo }) : null,
            ])
          : '—' },
      { titulo: '', clase: 'derecha', celda: p => puedeEditar
          ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              n('button', { clase: 'boton menudo', texto: 'Editar',
                            onClick: () => forma(p, areas) }),
              n('button', { clase: 'boton menudo', texto: 'Subprocesos',
                            onClick: () => panelSubprocesos(p) }),
              puedeEliminar
                ? n('button', { clase: 'boton menudo peligro', texto: 'Eliminar',
                                onClick: () => eliminarDeCatalogo('/api/procesos', p,
                                                                  'el proceso', cargar) })
                : null,
            ]) : '' },
    ], visibles, {
      vacio: 'Todavía no hay procesos registrados.',
      invitacion: 'El inventario de procesos es la base para identificar riesgos por proceso.',
      accion: nuevo,
    }),
    }), nuevo, true));
  }

  function forma(p, areas) {
    const resp = selectorResponsable(p, 'Responsable del proceso');
    dialogoForma({
      titulo: p ? `Editar ${p.codigo}` : 'Crear proceso',
      campos: [
        campo('Código', entrada('codigo', { valor: p && p.codigo, requerido: true })),
        campo('Nombre', entrada('nombre', { valor: p && p.nombre, requerido: true })),
        campo('Descripción', area('descripcion', { valor: p && p.descripcion })),
        n('div', { clase: 'fila c2' }, [
          campo('Tipo', lista('tipo', ['Estratégico', 'Operativo', 'Apoyo'],
            p ? p.tipo : 'Operativo', { vacio: false })),
          campo('Área', lista('area_id', areas.map(a => ({ valor: a.id, texto: a.nombre })),
            p && p.area_id, { vacio: 'Sin asignar' })),
        ]),
        ...resp.nodos,
      ],
      alGuardar: async datos => {
        aNumeros(datos, ['area_id', 'responsable_id']);
        resp.recoger(datos);
        if (p) await api.ajustar(`/api/procesos/${p.id}`, datos);
        else await api.crear('/api/procesos', datos);
        nota(p ? 'Proceso actualizado.' : 'Proceso creado.');
        await cargar();
      },
    });
  }

  /* Los subprocesos pasan de ser una lista en un renglón a tener su propia pantalla. Con
     responsable propio cada uno, la fila del proceso ya no da abasto: hay que poder ver quién
     responde por cada tramo y corregirlo, que es justo lo que antes no se podía. */
  function panelSubprocesos(p) {
    const cuerpo = n('div');

    function pintar() {
      const vivos = (p.subprocesos || []).filter(s => s.activo);
      cuerpo.replaceChildren(
        n('p', { clase: 'apunte', texto:
          'La criticidad se fija acá, en cada subproceso: un proceso amplio no tiene un solo '
          + 'nivel. El proceso toma automáticamente la más alta de sus subprocesos. Cada uno '
          + 'puede tener además su propio responsable; el que no lo tenga hereda el del '
          + 'proceso.' }),
        cuadro([
          { titulo: 'Código', clase: 'codigo', celda: s => s.codigo },
          { titulo: 'Subproceso', celda: s => s.nombre },
          { titulo: 'Criticidad', clase: 'centro',
            celda: s => chip(s.criticidad || 'Bajo',
                             TONO_CRITICIDAD[s.criticidad] || 'neutro') },
          { titulo: 'Responsable', celda: s => s.responsable_nombre
              ? n('div', {}, [
                  n('div', { texto: s.responsable_nombre }),
                  n('span', { clase: 'sub',
                              texto: s.responsable_propio
                                ? (s.responsable_correo || 'sin correo')
                                : 'heredado del proceso' }),
                ])
              : chip('Sin responsable', 'ambar') },
          { titulo: '', clase: 'derecha', celda: s => puedeEditar
              ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
                  n('button', { clase: 'boton menudo', texto: 'Editar',
                                onClick: () => formaSubproceso(p, s) }),
                  n('button', { clase: 'boton menudo', texto: 'Dar de baja',
                                onClick: () => bajaSubproceso(p, s) }),
                ]) : '' },
        ], vivos, {
          vacio: 'Este proceso todavía no tiene subprocesos.',
          invitacion: 'Un subproceso permite atribuir cada tramo del proceso a quien lo ejecuta.',
        }),
        puedeEditar ? n('button', {
          clase: 'boton principal menudo', estilo: 'margin-top:12px',
          texto: 'Agregar subproceso', onClick: () => formaSubproceso(p, null),
        }) : null,
      );
    }

    pintar();
    dialogo({
      titulo: `Subprocesos de ${p.codigo} — ${p.nombre}`,
      contenido: cuerpo,
      ancho: true,
    });
    panelSubprocesos.repintar = pintar;
  }

  function formaSubproceso(p, s) {
    const resp = selectorResponsable(s, 'Responsable del subproceso');
    dialogoForma({
      titulo: s ? `Editar ${s.codigo}` : `Agregar subproceso a ${p.codigo}`,
      campos: [
        campo('Código', entrada('codigo', {
          valor: s ? s.codigo : `${p.codigo}.`, requerido: true })),
        campo('Nombre', entrada('nombre', { valor: s && s.nombre, requerido: true })),
        campo('Criticidad', lista('criticidad', ['Bajo', 'Medio', 'Alto'],
          (s && s.criticidad) || 'Bajo', { vacio: false }),
          'El proceso toma automáticamente la criticidad más alta de sus subprocesos.'),
        ...resp.nodos,
      ],
      etiquetaGuardar: s ? 'Guardar' : 'Agregar subproceso',
      alGuardar: async datos => {
        aNumeros(datos, ['responsable_id']);
        resp.recoger(datos);
        if (s) await api.ajustar(`/api/procesos/${p.id}/subprocesos/${s.id}`, datos);
        else await api.crear(`/api/procesos/${p.id}/subprocesos`, datos);
        nota(s ? 'Subproceso actualizado.' : 'Subproceso agregado.');
        await cargar();
        const fresco = (await api.obtener('/api/procesos')).find(x => x.id === p.id);
        if (fresco) { p.subprocesos = fresco.subprocesos; }
        if (panelSubprocesos.repintar) panelSubprocesos.repintar();
      },
    });
  }

  async function bajaSubproceso(p, s) {
    const seguir = await confirmar({
      titulo: `Dar de baja «${s.nombre}»`,
      mensaje: 'El subproceso deja de aparecer, pero no se borra: puede estar citado en '
             + 'riesgos y evaluaciones de años anteriores.',
      etiqueta: 'Dar de baja',
    });
    if (!seguir) return;
    try {
      await api.borrar(`/api/procesos/${p.id}/subprocesos/${s.id}`);
      nota('Subproceso dado de baja.');
      await cargar();
      const fresco = (await api.obtener('/api/procesos')).find(x => x.id === p.id);
      if (fresco) { p.subprocesos = fresco.subprocesos; }
      if (panelSubprocesos.repintar) panelSubprocesos.repintar();
    } catch (error) { notaError(error); }
  }

  cargar();
  return zona;
}

function panelActivos() {
  const zona = n('div');
  const puedeEditar = puede('catalogo:administrar');
  /* Eliminar de la base es atribución del administrador, no de la segunda línea de
     defensa: «catalogo:administrar» lo tiene también Gestor de Riesgos. */
  const puedeEliminar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const [activos, procesos] = await Promise.all([
      api.obtener('/api/activos'), api.obtener('/api/procesos'),
    ]);
    const nuevo = puedeEditar ? n('button', {
      clase: 'boton principal menudo', texto: 'Registrar activo',
      onClick: () => forma(null, procesos),
    }) : null;

    zona.replaceChildren(tarjeta('Activos de información', buscador({
      filas: activos,
      pista: 'Buscar por código, activo, propietario o proceso…',
      texto: a => [a.codigo, a.nombre, a.tipo, a.propietario, a.custodio,
                   a.clasificacion, (procesos.find(p => p.id === a.proceso_id) || {}).nombre]
                  .join(' '),
      filtros: [
        { etiqueta: 'Tipo', valor: a => a.tipo },
        { etiqueta: 'Clasificación', valor: a => a.clasificacion },
        { etiqueta: 'Criticidad', valor: a => a.criticidad,
          orden: ['Muy alta', 'Alta', 'Media', 'Baja', 'Muy baja'] },
        { etiqueta: 'Proceso',
          valor: a => (procesos.find(p => p.id === a.proceso_id) || {}).nombre },
        { etiqueta: 'Propietario', valor: a => a.propietario },
      ],
      pintar: visibles => cuadro([
      { titulo: 'Código', clase: 'codigo', celda: a => a.codigo },
      { titulo: 'Activo', celda: a => n('div', {}, [
          n('div', { texto: a.nombre }),
          n('span', { clase: 'sub', texto: `${a.tipo} · ${a.clasificacion}` }),
        ]) },
      { titulo: 'Propietario', celda: a => a.propietario || '—' },
      { titulo: 'C', clase: 'cifra centro', celda: a => a.confidencialidad },
      { titulo: 'I', clase: 'cifra centro', celda: a => a.integridad },
      { titulo: 'D', clase: 'cifra centro', celda: a => a.disponibilidad },
      { titulo: 'Criticidad', clase: 'centro', celda: a => chip(a.criticidad) },
      { titulo: 'RTO / RPO', clase: 'cifra derecha',
        celda: a => `${a.rto_horas ?? '—'} / ${a.rpo_horas ?? '—'} h` },
      { titulo: '', clase: 'derecha', celda: a => puedeEditar
          ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              n('button', { clase: 'boton menudo', texto: 'Editar',
                            onClick: () => forma(a, procesos) }),
              puedeEliminar
                ? n('button', { clase: 'boton menudo peligro', texto: 'Eliminar',
                                onClick: () => eliminarDeCatalogo('/api/activos', a,
                                                                  'el activo', cargar) })
                : null,
            ]) : '' },
    ], visibles, {
      vacio: 'Todavía no hay activos de información.',
      invitacion: 'La valoración de confidencialidad, integridad y disponibilidad sustenta '
                + 'los riesgos de seguridad de la información.',
      accion: nuevo,
    }),
    }), nuevo, true));
  }

  function forma(a, procesos) {
    const escalaCID = [1, 2, 3, 4, 5].map(x => ({ valor: x, texto: String(x) }));
    dialogoForma({
      titulo: a ? `Editar ${a.codigo}` : 'Registrar activo de información',
      campos: [
        campo('Código', entrada('codigo', { valor: a && a.codigo, requerido: true })),
        campo('Nombre', entrada('nombre', { valor: a && a.nombre, requerido: true })),
        n('div', { clase: 'fila c2' }, [
          campo('Tipo', lista('tipo', [
            'Información', 'Base de datos', 'Aplicación', 'Infraestructura',
            'Servicio de terceros', 'Documento físico', 'Personal',
          ], a ? a.tipo : 'Información', { vacio: false })),
          campo('Clasificación', lista('clasificacion',
            ['Público', 'Interno', 'Confidencial', 'Secreto'],
            a ? a.clasificacion : 'Interno', { vacio: false })),
        ]),
        n('div', { clase: 'fila c2' }, [
          campo('Propietario', entrada('propietario', { valor: a && a.propietario })),
          campo('Custodio', entrada('custodio', { valor: a && a.custodio })),
        ]),
        n('div', { clase: 'fila c3' }, [
          campo('Confidencialidad', lista('confidencialidad', escalaCID,
            a ? a.confidencialidad : 3, { vacio: false })),
          campo('Integridad', lista('integridad', escalaCID, a ? a.integridad : 3, { vacio: false })),
          campo('Disponibilidad', lista('disponibilidad', escalaCID,
            a ? a.disponibilidad : 3, { vacio: false })),
        ]),
        campo('Proceso', lista('proceso_id',
          procesos.map(p => ({ valor: p.id, texto: `${p.codigo} — ${p.nombre}` })),
          a && a.proceso_id, { vacio: 'Sin asignar' })),
        n('div', { clase: 'fila c2' }, [
          campo('RTO en horas', entrada('rto_horas', {
            tipo: 'number', paso: '0.5', min: 0, valor: a && a.rto_horas }),
            'Tiempo objetivo de recuperación.'),
          campo('RPO en horas', entrada('rpo_horas', {
            tipo: 'number', paso: '0.5', min: 0, valor: a && a.rpo_horas }),
            'Pérdida de datos admisible.'),
        ]),
      ],
      alGuardar: async datos => {
        aNumeros(datos, ['confidencialidad', 'integridad', 'disponibilidad',
                         'proceso_id', 'rto_horas', 'rpo_horas']);
        if (a) await api.ajustar(`/api/activos/${a.id}`, datos);
        else await api.crear('/api/activos', datos);
        nota(a ? 'Activo actualizado.' : 'Activo registrado.');
        await cargar();
      },
    });
  }

  cargar();
  return zona;
}

/* ── Usuarios y roles ───────────────────────────────────────────────────── */

function panelUsuarios() {
  // El catálogo de cargos, compartido entre la carga y el formulario.
  let cargos = [];
  const zona = n('div');
  const puedeAdmin = puede('usuario:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const [usuarios, roles, areas, cargosCargados] = await Promise.all([
      api.obtener('/api/admin/usuarios'),
      api.obtener('/api/admin/roles'),
      api.obtener('/api/areas'),
          // El catálogo de cargos: el mismo que alimenta las filas de la matriz de accesos.
      api.obtener('/api/accesos/cargos').catch(() => []),
]);
    // Se guarda en el ámbito del panel: el formulario se abre desde otra función.
    cargos = cargosCargados;
    const nuevo = puedeAdmin ? n('button', {
      clase: 'boton principal menudo', texto: 'Crear usuario',
      onClick: () => forma(null, roles, areas),
    }) : null;

    zona.replaceChildren(tarjeta('Usuarios', buscador({
      filas: usuarios,
      pista: 'Buscar por usuario, nombre, correo, área o perfil…',
      texto: u => [u.usuario, u.nombre, u.correo, u.cargo, u.entra_upn,
                   (areas.find(x => x.id === u.area_id) || {}).nombre,
                   (u.roles || []).map(r => r.nombre).join(' ')].join(' '),
      filtros: [
        /* El perfil se filtra por el PRIMERO de la lista, no por «contiene»: un desplegable de
           valor único no puede expresar «tiene este entre varios», y prometerlo daría
           resultados que no cuadran con lo que la fila muestra. */
        { etiqueta: 'Perfil', valor: u => (u.roles || [])[0]?.nombre || 'Sin perfil' },
        { etiqueta: 'Área', valor: u => (areas.find(x => x.id === u.area_id) || {}).nombre },
        { etiqueta: 'Origen', orden: ['Directorio', 'Local'],
          valor: u => u.origen === 'entra' ? 'Directorio' : 'Local' },
        { etiqueta: 'Estado', orden: ['Activo', 'Desactivado'],
          valor: u => u.activo ? 'Activo' : 'Desactivado' },
      ],
      pintar: visibles => cuadro([
      { titulo: 'Usuario', clase: 'codigo', celda: u => u.usuario },
      { titulo: 'Nombre', celda: u => n('div', {}, [
          n('div', { texto: u.nombre }),
          n('span', { clase: 'sub', texto: u.correo || '' }),
        ]) },
      { titulo: 'Cargo', celda: u => u.cargo || '—' },
      { titulo: 'Roles', celda: u => n('div', { estilo: 'display:flex;gap:4px;flex-wrap:wrap' },
          (u.roles || []).map(r => chip(r.nombre, 'marca'))) },
      { titulo: 'Último acceso', clase: 'cifra', celda: u => fechaHora(u.ultimo_acceso) },
      { titulo: 'Estado', clase: 'centro', celda: u => u.activo
          ? (u.debe_cambiar_clave ? chip('Clave pendiente', 'ambar') : chip('Activo', 'verde'))
          : chip('Inactivo', 'neutro') },
      { titulo: '', clase: 'derecha', celda: u => puedeAdmin
          ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
              n('button', { clase: 'boton menudo', texto: 'Editar',
                            onClick: () => forma(u, roles, areas) }),
              n('button', { clase: 'boton menudo', texto: 'Clave',
                            onClick: () => formaClave(u) }),
              n('button', { clase: 'boton menudo', texto: 'Desbloquear',
                            onClick: () => desbloquear(u) }),
            ]) : '' },
    ], visibles, { vacio: 'No hay usuarios registrados.', accion: nuevo }),
    }), nuevo, true));
  }

  /* Cargo: desplegable del catálogo, con escritura libre solo para el administrador. */
  function campoCargo(u) {
    const catalogados = cargos.map(c => c.nombre);
    const suyo = (u && u.cargo) || '';
    const conocido = !suyo || catalogados.some(x => x.toLowerCase() === suyo.toLowerCase());

    if (!puede('config:administrar')) {
      return campo('Cargo', lista('cargo', catalogados, conocido ? suyo : '',
        { vacio: 'Sin cargo asignado' }),
        catalogados.length
          ? 'Del catálogo de cargos. Si falta alguno, pídeselo a un administrador.'
          : 'Todavía no hay cargos registrados en Matriz de accesos → Cargos.');
    }

    const selector = lista('cargo', [...catalogados, ...(conocido ? [] : [suyo])],
      suyo, { vacio: 'Sin cargo asignado' });
    const libre = entrada('cargo_libre', { valor: '', pista: 'Escribe el cargo nuevo' });
    libre.hidden = true;

    const alternar = n('button', {
      clase: 'boton menudo', type: 'button', texto: 'Escribir uno nuevo',
      onClick: () => {
        libre.hidden = !libre.hidden;
        selector.disabled = !libre.hidden;
        alternar.textContent = libre.hidden ? 'Escribir uno nuevo' : 'Elegir del catálogo';
        if (!libre.hidden) libre.focus(); else libre.value = '';
      },
    });

    return campo('Cargo', n('div', {}, [
      n('div', { clase: 'reparto' }, [selector, alternar]),
      libre,
    ]), 'Del catálogo. Como administrador puedes escribir uno que todavía no exista; '
      + 'conviene registrarlo después en Matriz de accesos → Cargos.');
  }

  function forma(u, roles, areas) {
    const esNuevo = !u;
    dialogoForma({
      titulo: esNuevo ? 'Crear usuario' : `Editar ${u.usuario}`,
      campos: [
        esNuevo ? campo('Usuario', entrada('usuario', { requerido: true }),
          'Solo letras, números, punto, guion y guion bajo.') : null,
        campo('Nombre completo', entrada('nombre', { valor: u && u.nombre, requerido: true })),
        campo('Correo', entrada('correo', { tipo: 'email', valor: u && u.correo }),
          'Se usa para los avisos de vencimiento.'),
        /* El cargo sale del catálogo, no se teclea.

           Escribirlo a mano producía variantes de la misma cosa —«Analista Contable»,
           «ANALISTA CONTABLE», «Analista de contabilidad»— y la matriz de accesos, que se
           arma por cargo, no podía cruzarlas: la misma persona figuraba en un cargo que no
           existía en la matriz.

           El administrador conserva la escritura libre: cuando entra alguien con un cargo
           todavía no catalogado, bloquearle el alta sería peor que admitir un texto suelto. */
        campoCargo(u),
        campo('Área', lista('area_id', areas.map(a => ({ valor: a.id, texto: a.nombre })),
          u && u.area_id, { vacio: 'Sin asignar' })),
        esNuevo ? campo('Contraseña inicial', entradaClave('clave', {
          requerido: true, autocomplete: 'new-password',
        }),
          'Mínimo 10 caracteres, con mayúscula, minúscula, número y símbolo. '
        + 'El usuario deberá cambiarla al ingresar.') : null,
        campo('Rol', lista('rol_unico', roles.map(r => ({ valor: r.id, texto: r.nombre })),
          u && u.roles && u.roles.length ? u.roles[0].id : '', { vacio: 'Sin rol' }),
          'El perfil determina qué puede ver y hacer.'),
        !esNuevo ? campo('Estado', lista('activo',
          [{ valor: 'true', texto: 'Activo' }, { valor: 'false', texto: 'Inactivo' }],
          u.activo ? 'true' : 'false', { vacio: false })) : null,
      ],
      etiquetaGuardar: esNuevo ? 'Crear usuario' : 'Guardar cambios',
      alGuardar: async datos => {
        const rol = datos.rol_unico;
        delete datos.rol_unico;
        datos.roles = rol ? [Number(rol)] : [];
        aNumeros(datos, ['area_id']);
        if (datos.activo !== undefined) datos.activo = datos.activo === 'true';
        if (esNuevo) await api.crear('/api/admin/usuarios', datos);
        else await api.ajustar(`/api/admin/usuarios/${u.id}`, datos);
        nota(esNuevo ? 'Usuario creado.' : 'Usuario actualizado.');
        await cargar();
      },
    });
  }

  function formaClave(u) {
    const claveNueva = entradaClave('clave_nueva', {
      requerido: true, autocomplete: 'new-password',
    });
    const claveRepite = entradaClave('clave_repite', {
      requerido: true, autocomplete: 'new-password',
    });
    dialogoForma({
      titulo: `Restablecer la contraseña de ${u.usuario}`,
      campos: [
        /* Dos caminos, con el recomendado primero. Generar la temporal evita que el
           administrador conozca una contraseña que la persona va a seguir usando —aunque el
           sistema le exija cambiarla, en la práctica muchas se quedan— y permite entregarla por
           correo sin que nadie la dicte. Escribirla a mano sigue estando porque hay casos donde
           el correo no existe y hay que dictarla de todos modos. */
        n('div', { clase: 'aviso-forma dato' }, [
          n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                     texto: 'Lo recomendado: generar una temporal' }),
          n('div', { texto: 'El sistema crea una contraseña temporal que caduca en 30 minutos, '
                          + 'la envía por correo si la cuenta tiene dirección registrada, y '
                          + 'exige definir una propia al ingresar. Así nadie más que la persona '
                          + 'llega a conocer su contraseña.' }),
          n('button', {
            clase: 'boton principal', type: 'button', estilo: 'margin-top:10px',
            texto: 'Generar y enviar una temporal',
            onClick: async () => {
              cerrarDialogo({ forzar: true });
              await generarTemporal(u);
            },
          }),
        ]),
        n('hr', { estilo: 'margin:16px 0;border:none;border-top:1px solid var(--linea-sua)' }),
        n('div', { clase: 'rotulo', texto: 'O escribe una contraseña a mano' }),
        n('p', {
          clase: 'aviso-forma alerta',
          texto: 'Se cerrarán todas sus sesiones activas y deberá definir una contraseña nueva '
               + 'al ingresar.',
        }),
        campo('Contraseña nueva', claveNueva),
        campo('Repetir contraseña nueva', claveRepite),
        panelRequisitosClave(claveNueva, { minimo: 10, usuario: u.usuario }),
      ],
      etiquetaGuardar: 'Restablecer',
      alGuardar: async datos => {
        if (datos.clave_nueva !== datos.clave_repite) {
          throw Object.assign(new Error('Las contraseñas nuevas no coinciden.'), {
            detalles: ['Escribe la misma contraseña en ambos campos.'],
          });
        }
        const fallas = fallasDeClave(datos.clave_nueva || '', { minimo: 10, usuario: u.usuario });
        if (fallas.length) {
          throw Object.assign(
            new Error('La contraseña no cumple la política de seguridad.'),
            { detalles: fallas },
          );
        }
        datos.exigir_cambio = true;
        const r = await api.crear(`/api/admin/usuarios/${u.id}/restablecer-clave`, {
          clave_nueva: datos.clave_nueva,
          exigir_cambio: true,
        });
        nota(r.mensaje);
        await cargar();
      },
    });
  }

  /* Pide la temporal y la muestra UNA vez. No queda guardada en claro en ninguna parte, así que
     si se pierde hay que restablecer otra vez: por eso el diálogo lo dice y ofrece copiarla. */
  async function generarTemporal(u) {
    let r;
    try {
      r = await api.crear(`/api/recuperacion/usuarios/${u.id}`, {});
    } catch (error) {
      notaError(error);
      return;
    }

    dialogo({
      titulo: `Contraseña temporal de ${u.usuario}`,
      contenido: n('div', {}, [
        r.enviada_por_correo
          ? n('div', { clase: 'aviso-forma dato' }, [
              n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                         texto: 'Se envió por correo' }),
              n('div', { texto: `A ${r.correo_destino}. Igualmente aparece acá por si hace falta `
                              + 'entregarla por otro medio.' }),
            ])
          : n('div', { clase: 'aviso-forma alerta' }, [
              n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                         texto: 'No se envió por correo' }),
              n('div', { texto: r.error_correo
                ? `El sistema no pudo entregarla: ${r.error_correo}. Entrégasela por un medio `
                  + 'seguro.'
                : 'Entrégasela por un medio seguro. Esta es la única vez que se muestra: no '
                  + 'queda guardada en claro en ninguna parte.' }),
            ]),
        n('div', { clase: 'cifra',
                   estilo: 'margin-top:14px;font-size:19px;letter-spacing:.06em;text-align:center;'
                         + 'padding:14px;background:var(--arena);border-radius:var(--radio);'
                         + 'user-select:all',
                   texto: r.clave_temporal }),
        n('button', {
          clase: 'boton menudo', type: 'button', texto: 'Copiar', estilo: 'margin-top:8px',
          onClick: async () => {
            try {
              await navigator.clipboard.writeText(r.clave_temporal);
              nota('Contraseña copiada.', 'hecho');
            } catch {
              nota('Tu navegador no permitió copiar. Selecciónala a mano.', 'alerta');
            }
          },
        }),
        n('ul', { clase: 'ayuda', estilo: 'margin:14px 0 0;padding-left:18px' },
          (r.detalles || []).map(x => n('li', { texto: x }))),
      ]),
      acciones: [n('button', { clase: 'boton principal', texto: 'Entendido',
                               onClick: () => cerrarDialogo({ forzar: true }) })],
    });
    await cargar();
  }

  async function desbloquear(u) {
    if (!await confirmar({
      titulo: `Desbloquear ${u.usuario}`,
      mensaje: 'Se pone el contador de intentos fallidos en cero y se levanta el bloqueo temporal.',
      etiqueta: 'Desbloquear',
    })) return;
    try {
      const r = await api.crear(`/api/admin/usuarios/${u.id}/desbloquear`);
      nota(r.mensaje);
      await cargar();
    } catch (error) { notaError(error); }
  }

  cargar();
  return zona;
}


/* ══════════════════════════════════════════════════════════════════════════
   CALIBRACIÓN METODOLÓGICA

   Las decisiones que la metodología deja abiertas. Ninguna tiene una respuesta que el
   sistema pueda elegir: son política de riesgo. Lo que sí puede hacer el sistema es
   mostrar el efecto exacto antes de que alguien resuelva, y por eso la pantalla se
   organiza alrededor de la simulación y no del formulario.
   ══════════════════════════════════════════════════════════════════════════ */

function panelCalibracion() {
  const zona = n('div');
  const puedeAplicar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const cal = await api.obtener('/api/catalogos/calibracion');
    const vigente = cal.vigente;
    const porClave = Object.fromEntries(cal.decisiones.map(d => [d.clave, d]));
    const decisionEscala = porClave['escala_criticidad'];
    const decisionAgregacion = porClave['agregacion_controles'];
    const decisionTipo = porClave['efecto_por_tipo_control'];
    const decisionMitigacion = porClave['factor_mitigacion'];

    // Estado de lo que el usuario está considerando, no de lo que está vigente
    const propuesta = {
      escala_criticidad: vigente.escala_criticidad,
      agregacion_controles: vigente.agregacion_controles,
      efecto_por_tipo_control: vigente.efecto_por_tipo_control,
      factor_mitigacion: vigente.factor_mitigacion,
      aplicar_umbrales_sugeridos: false,
    };

    const zonaSimulacion = n('div');

    async function simular() {
      zonaSimulacion.replaceChildren(cargando('Calculando el efecto…'));
      try {
        const sim = await api.crear('/api/catalogos/calibracion/simular', propuesta);
        zonaSimulacion.replaceChildren(tarjetaSimulacion(sim, propuesta, cargar, puedeAplicar));
      } catch (error) {
        zonaSimulacion.replaceChildren(bloqueErrorSimple(error));
      }
    }

    // ── Decisión 1: la escala ──────────────────────────────────────────────
    const opcionesEscala = n('div', { clase: 'rejilla c2' },
      decisionEscala.opciones.map(opcion => {
        const elegida = () => propuesta.escala_criticidad === opcion.valor;
        const tarjetaOpcion = n('div', {
          clase: 'opcion' + (elegida() ? ' elegida' : ''),
          onClick: () => {
            propuesta.escala_criticidad = opcion.valor;
            propuesta.aplicar_umbrales_sugeridos = opcion.valor !== vigente.escala_criticidad;
            interruptorUmbrales.checked = propuesta.aplicar_umbrales_sugeridos;
            [...opcionesEscala.children].forEach(hijo =>
              hijo.classList.toggle('elegida', hijo.dataset.valor === opcion.valor));
            simular();
          },
          datos: { valor: opcion.valor },
        }, [
          n('div', { estilo: 'display:flex;justify-content:space-between;gap:10px' }, [
            n('div', { clase: 'titulo-opcion', texto: opcion.titulo }),
            opcion.valor === vigente.escala_criticidad
              ? chip('Vigente', 'marca') : null,
          ]),
          n('div', { clase: 'cifra', estilo: 'font-size:12px;color:var(--niebla);margin:3px 0 6px',
                     texto: `score máximo ${score(opcion.score_maximo)}` }),
          n('p', { estilo: 'margin:0;font-size:12.5px;color:var(--grafito)',
                   texto: opcion.explicacion }),
          n('div', { clase: 'cifra', estilo: 'font-size:11.5px;color:var(--niebla);margin-top:8px',
                     texto: `Umbrales sugeridos: ${opcion.umbrales_sugeridos.umbral_moderado} / `
                          + `${opcion.umbrales_sugeridos.umbral_alto} / `
                          + `${opcion.umbrales_sugeridos.umbral_muy_alto}` }),
        ]);
        return tarjetaOpcion;
      }));

    const interruptorUmbrales = n('input', { type: 'checkbox' });
    interruptorUmbrales.addEventListener('change', () => {
      propuesta.aplicar_umbrales_sugeridos = interruptorUmbrales.checked;
      simular();
    });

    // ── Decisión 2: la mitigación ──────────────────────────────────────────
    const valorMitigacion = n('span', {
      clase: 'cifra', estilo: 'font-size:19px',
      texto: score(propuesta.factor_mitigacion),
    });
    const efectoMitigacion = n('div', { clase: 'ayuda' });

    function describirMitigacion() {
      const f = propuesta.factor_mitigacion;
      valorMitigacion.textContent = f.toFixed(2);
      efectoMitigacion.textContent =
        `Un control con solidez 100 % reduce la probabilidad en ${(f * 100).toFixed(0)} %. `
        + `Un riesgo inherente de 240 quedaría en ${(240 * (1 - f)).toFixed(0)}.`;
    }

    const deslizador = n('input', {
      type: 'range', min: '0', max: '1', step: '0.05',
      value: String(propuesta.factor_mitigacion),
      estilo: 'width:100%',
    });
    let reloj = null;
    deslizador.addEventListener('input', () => {
      propuesta.factor_mitigacion = Number(deslizador.value);
      describirMitigacion();
      clearTimeout(reloj);
      reloj = setTimeout(simular, 320);
    });
    describirMitigacion();

    const referencias = n('div', { estilo: 'display:flex;gap:6px;flex-wrap:wrap;margin-top:10px' },
      decisionMitigacion.referencias.map(ref => n('button', {
        clase: 'boton menudo', title: ref.efecto, texto: String(ref.valor),
        onClick: () => {
          propuesta.factor_mitigacion = ref.valor;
          deslizador.value = String(ref.valor);
          describirMitigacion();
          simular();
        },
      })));

    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Decisiones que la entidad debe definir' }),
        n('div', { texto: 'El sistema no elige por la entidad: soporta ambas lecturas y muestra '
                        + 'el efecto exacto sobre la matriz antes de aplicar el cambio. '
                        + 'Cuando el Comité resuelva, se aplica aquí y queda en la pista de '
                        + 'auditoría.' }),
      ]),

      tarjeta('1 · Lectura de la escala de criticidad', n('div', {}, [
        opcionesEscala,
        n('label', {
          estilo: 'display:flex;gap:8px;align-items:flex-start;margin-top:14px;font-size:12.5px',
        }, [
          interruptorUmbrales,
          n('span', { texto: 'Ajustar también umbrales, apetito y tolerancia al preset '
                           + 'sugerido del modo elegido. Sin esto, los umbrales actuales se '
                           + 'mantienen y pueden quedar sin sentido en la nueva escala.' }),
        ]),
      ])),

      tarjeta('2 · Cómo se combinan varios controles sobre un riesgo', n('div', {}, [
        n('div', { clase: 'rejilla c3' }, decisionAgregacion.opciones.map(opcion => {
          const elegida = () => propuesta.agregacion_controles === opcion.valor;
          const nodo = n('div', {
            clase: 'opcion' + (elegida() ? ' elegida' : ''),
            datos: { valor: opcion.valor },
            onClick: () => {
              propuesta.agregacion_controles = opcion.valor;
              [...nodo.parentElement.children].forEach(h =>
                h.classList.toggle('elegida', h.dataset.valor === opcion.valor));
              simular();
            },
          }, [
            n('div', { estilo: 'display:flex;justify-content:space-between;gap:8px' }, [
              n('div', { clase: 'titulo-opcion', texto: opcion.titulo }),
              opcion.recomendado ? chip('Recomendado', 'marca') : null,
            ]),
            n('p', { estilo: 'margin:6px 0 0;font-size:12.5px;color:var(--grafito)',
                     texto: opcion.explicacion }),
          ]);
          return nodo;
        })),
      ])),

      tarjeta('3 · El tipo de control determina sobre qué actúa', n('div', {}, [
        n('p', { estilo: 'margin:0 0 12px;font-size:12.5px;color:var(--grafito)',
                 texto: decisionTipo.explicacion }),
        n('label', { estilo: 'display:flex;gap:8px;align-items:flex-start;font-size:13px' }, [
          (() => {
            const casilla = n('input', {
              type: 'checkbox', checked: propuesta.efecto_por_tipo_control,
            });
            casilla.addEventListener('change', () => {
              propuesta.efecto_por_tipo_control = casilla.checked;
              simular();
            });
            return casilla;
          })(),
          n('span', { texto: 'Los preventivos reducen la probabilidad; los detectivos y '
                           + 'correctivos reducen el impacto.' }),
        ]),
        n('p', { clase: 'ayuda', estilo: 'margin-top:8px', texto: decisionTipo.referencia }),
      ])),

      tarjeta('4 · Alcance máximo de la mitigación por controles', n('div', {}, [
        n('p', { estilo: 'margin:0 0 12px;font-size:12.5px;color:var(--grafito)',
                 texto: decisionMitigacion.explicacion }),
        n('div', { estilo: 'display:flex;gap:14px;align-items:center' }, [
          n('span', { clase: 'rotulo', texto: 'Factor' }),
          valorMitigacion,
          deslizador,
        ]),
        efectoMitigacion,
        referencias,
      ])),

      zonaSimulacion,
    ]));

    await simular();
  }

  cargar();
  return zona;
}

function tarjetaSimulacion(sim, propuesta, recargar, puedeAplicar) {
  const s = sim.simulacion;
  const v = sim.vigente;
  const sinCambios = sim.cambian_de_criticidad === 0 && sim.cambian_de_valoracion === 0
    && s.escala_criticidad === v.escala_criticidad
    && s.factor_mitigacion === v.factor_mitigacion;

  const aplicar = n('button', {
    clase: 'boton principal', texto: 'Aplicar esta calibración',
    onClick: async () => {
      if (!await confirmar({
        titulo: 'Aplicar la calibración',
        mensaje: `Se revalorará la matriz completa: ${sim.cambian_de_criticidad} riesgo(s) `
               + `cambiarán de criticidad y ${sim.cambian_de_valoracion} de valoración. `
               + 'Queda constancia de quién lo aplicó.',
        etiqueta: 'Aplicar',
      })) return;
      try {
        const r = await api.crear('/api/catalogos/calibracion', propuesta);
        nota(`Calibración aplicada. ${r.recalculo.riesgos_con_cambios} de `
           + `${r.recalculo.riesgos_revisados} riesgo(s) cambiaron de clasificación.`, 'hecho', 9);
        await recargar();
      } catch (error) { notaError(error); }
    },
  });

  const cambiados = sim.detalle.filter(d => d.cambia);

  return n('div', {}, [
    tarjeta('Efecto sobre la matriz', n('div', {}, [
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: entero(sim.riesgos_evaluados) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Riesgos evaluados' }),
        ]),
        n('div', { clase: 'cifrero' + (sim.cambian_de_criticidad ? ' aviso' : ' calma') }, [
          n('div', { clase: 'valor', texto: entero(sim.cambian_de_criticidad) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Cambian de criticidad' }),
        ]),
        n('div', { clase: 'cifrero' + (sim.cambian_de_valoracion ? ' aviso' : ' calma') }, [
          n('div', { clase: 'valor', texto: entero(sim.cambian_de_valoracion) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Cambian de valoración' }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor cifra', estilo: 'font-size:17px',
                     texto: `${score(s.umbrales.moderado)} · ${score(s.umbrales.alto)} · `
                          + `${score(s.umbrales.muy_alto)}` }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Umbrales simulados' }),
          n('div', { clase: 'nota',
                     texto: `Escala ${s.escala_criticidad} · agregación `
                          + `${s.agregacion_controles} · mitigación ${s.factor_mitigacion}`
                          + (s.efecto_por_tipo_control ? ' · efecto por tipo' : '') }),
        ]),
      ]),
      n('div', { clase: 'rejilla c2' }, [
        n('div', {}, [
          n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px',
                     texto: 'Criticidad residual · vigente' }),
          reparto(sim.criticidad_residual.vigente, { orden: ORDEN_CRITICIDAD }),
        ]),
        n('div', {}, [
          n('div', { clase: 'rotulo', estilo: 'margin-bottom:8px',
                     texto: 'Criticidad residual · simulada' }),
          reparto(sim.criticidad_residual.simulado, { orden: ORDEN_CRITICIDAD }),
        ]),
      ]),
      n('p', { clase: 'ayuda', estilo: 'margin-top:14px', texto: sim.nota }),
      puedeAplicar && !sinCambios
        ? n('div', { estilo: 'margin-top:14px' }, [aplicar])
        : n('p', { clase: 'ayuda', estilo: 'margin-top:14px',
                   texto: sinCambios
                     ? 'La propuesta coincide con lo vigente: no hay nada que aplicar.'
                     : 'Tu perfil no incluye el permiso para aplicar la calibración.' }),
    ])),

    cambiados.length
      ? tarjeta(`Riesgos que cambiarían (${entero(cambiados.length)})`, cuadro([
          { titulo: 'Código', clase: 'codigo', celda: d => d.codigo },
          { titulo: 'Riesgo', celda: d => d.nombre },
          { titulo: 'Inherente', clase: 'cifra derecha',
            celda: d => `${score(d.score_inherente.vigente)} → ${score(d.score_inherente.simulado)}` },
          { titulo: 'Residual', clase: 'cifra derecha',
            celda: d => `${score(d.score_residual.vigente)} → ${score(d.score_residual.simulado)}` },
          { titulo: 'Criticidad', clase: 'centro', celda: d => n('div', {
              estilo: 'display:flex;gap:5px;align-items:center;justify-content:center' }, [
              chip(d.criticidad_residual.vigente),
              n('span', { texto: '→', estilo: 'color:var(--niebla)' }),
              chip(d.criticidad_residual.simulado),
            ]) },
          { titulo: 'Valoración', clase: 'centro', celda: d => n('div', {
              estilo: 'display:flex;gap:5px;align-items:center;justify-content:center' }, [
              chip(d.valoracion.vigente),
              n('span', { texto: '→', estilo: 'color:var(--niebla)' }),
              chip(d.valoracion.simulado),
            ]) },
        ], cambiados), null, true)
      : null,
  ]);
}

function bloqueErrorSimple(error) {
  return n('div', { clase: 'aviso-forma error',
                    texto: (error && error.message) || 'No se pudo calcular la simulación.' });
}

/* ── Metodología y parámetros ───────────────────────────────────────────── */

async function panelMetodologia() {
  const m = await api.obtener('/api/catalogos/metodologia');

  const escala = (titulo, filas) => tarjeta(titulo, cuadro([
    { titulo: 'Nivel', clase: 'cifra centro', celda: e => e.nivel },
    { titulo: 'Etiqueta', celda: e => e.etiqueta },
    { titulo: 'Criterio', celda: e => e.criterio },
    { titulo: 'Factor', clase: 'cifra derecha', celda: e => e.factor },
  ], filas), null, true);

  return n('div', {}, [
    n('p', { clase: 'ayuda', estilo: 'margin-bottom:16px',
             texto: `${m.metodologia} · ${m.entidad}` }),
    n('div', { clase: 'rejilla c2' }, [
      escala('Escala de probabilidad', m.escala_probabilidad),
      escala('Escala de impacto', m.escala_impacto),
    ]),
    n('div', { clase: 'rejilla c2' }, [
      tarjeta('Fórmulas', n('dl', { clase: 'fichero' },
        Object.entries(m.formulas).flatMap(([k, v]) => [
          n('dt', { texto: k.replace(/_/g, ' ') }),
          n('dd', { clase: 'cifra', texto: v }),
        ]))),
      tarjeta('Umbrales y apetito', n('dl', { clase: 'fichero' }, [
        ...Object.entries(m.umbrales_criticidad).flatMap(([k, v]) => [
          n('dt', { texto: k }), n('dd', { clase: 'cifra', texto: v }),
        ]),
        n('dt', { texto: 'Apetito' }), n('dd', { clase: 'cifra', texto: score(m.apetito) }),
        n('dt', { texto: 'Tolerancia' }), n('dd', { clase: 'cifra', texto: score(m.tolerancia) }),
      ])),
    ]),
    n('div', { clase: 'rejilla c2' }, [
      tarjeta('Pesos de diseño', n('dl', { clase: 'fichero' },
        Object.entries(m.pesos_diseno).flatMap(([k, v]) => [
          n('dt', { texto: k }), n('dd', { clase: 'cifra', texto: pct(v * 100, 0) }),
        ]))),
      tarjeta('Pesos de ejecución', n('dl', { clase: 'fichero' },
        Object.entries(m.pesos_ejecucion).flatMap(([k, v]) => [
          n('dt', { texto: k }), n('dd', { clase: 'cifra', texto: pct(v * 100, 0) }),
        ]))),
    ]),
  ]);
}

function panelParametros() {
  const zona = n('div');
  const puedeEditar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const grupos = await api.obtener('/api/catalogos/parametros');
    zona.replaceChildren(n('div', {}, [
      n('p', {
        clase: 'ayuda',
        estilo: 'margin-bottom:16px',
        texto: 'Los umbrales, el apetito, los plazos y los prefijos de codificación son datos: '
             + 'se ajustan aquí y el motor de cálculo los toma de inmediato.',
      }),
      ...Object.entries(grupos).map(([grupo, items]) =>
        tarjeta(grupo, cuadro([
          { titulo: 'Parámetro', clase: 'codigo', celda: p => p.clave },
          { titulo: 'Valor', clase: 'cifra', celda: p => p.valor },
          { titulo: 'Qué controla', celda: p => p.descripcion || '—' },
          { titulo: '', clase: 'derecha', celda: p => puedeEditar
              ? n('button', { clase: 'boton menudo', texto: 'Cambiar',
                              onClick: () => forma(p) }) : '' },
        ], items), null, true)),
    ]));
  }

  function forma(p) {
    dialogoForma({
      titulo: `Cambiar «${p.clave}»`,
      campos: [
        p.descripcion ? n('p', { clase: 'aviso-forma dato', texto: p.descripcion }) : null,
        campo('Valor', entrada('valor', { valor: p.valor, requerido: true })),
      ],
      etiquetaGuardar: 'Guardar valor',
      alGuardar: async datos => {
        const r = await api.poner(`/api/catalogos/parametros/${p.clave}`, datos);
        nota(`«${p.clave}»: ${r.anterior} → ${r.valor}.`, 'ojo');
        await cargar();
      },
    });
  }

  cargar();
  return zona;
}

/* ── Vigilancia ─────────────────────────────────────────────────────────── */

function panelVigilancia() {
  const zona = n('div');
  const puedeEditar = puede('config:administrar');

  async function cargar() {
    zona.replaceChildren(cargando());
    const [estado, reglas, correo] = await Promise.all([
      api.obtener('/api/notificaciones/vigilancia'),
      api.obtener('/api/notificaciones/reglas'),
      puede('config:administrar')
        ? api.obtener('/api/notificaciones/correo').catch(() => null)
        : Promise.resolve(null),
    ]);

    zona.replaceChildren(n('div', {}, [
      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
        n('div', { clase: 'cifrero ' + (estado.activo ? 'calma' : 'aviso') }, [
          n('div', { clase: 'valor', estilo: 'font-size:19px',
                     texto: estado.activo ? 'Activa' : 'Detenida' }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Vigilancia periódica' }),
          n('div', { clase: 'nota', texto: `Cada ${estado.intervalo_minutos} minuto(s)` }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', texto: `${estado.reglas_activas}/${estado.reglas_totales}` }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Reglas activas' }),
        ]),
        n('div', { clase: 'cifrero' }, [
          n('div', { clase: 'valor', estilo: 'font-size:17px',
                     texto: fechaHora(estado.ultima_ejecucion) }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Última revisión' }),
        ]),
        n('div', { clase: 'cifrero' + (estado.correo_habilitado ? '' : ' aviso') }, [
          n('div', { clase: 'valor', estilo: 'font-size:19px',
                     texto: estado.correo_habilitado ? 'Habilitado' : 'Deshabilitado' }),
          n('div', { clase: 'etiqueta rotulo', texto: 'Envío por correo' }),
          n('div', { clase: 'nota', texto: estado.correo_habilitado
            ? `${(estado.correo || {}).servidor || ''} · como `
              + `${(estado.correo || {}).remitente || '—'}`
            : 'Los avisos quedan solo en la bandeja del sistema.' }),
        ]),
      ]),
      correo ? tarjetaCorreo(correo) : null,
      tarjeta('Reglas de vigilancia', cuadro([
        { titulo: 'Regla', celda: r => n('div', {}, [
            n('div', { texto: r.nombre }),
            n('span', { clase: 'sub', texto: r.descripcion || '' }),
          ]) },
        { titulo: 'Antelación', clase: 'cifra derecha',
          celda: r => r.dias_antelacion ? `${r.dias_antelacion} d` : '—' },
        { titulo: 'Avisa al responsable', clase: 'centro',
          celda: r => r.notificar_responsable ? 'Sí' : 'No' },
        { titulo: 'Estado', clase: 'centro',
          celda: r => r.activa ? chip('Activa', 'verde') : chip('Inactiva', 'neutro') },
        { titulo: 'Última revisión', clase: 'cifra', celda: r => fechaHora(r.ultima_ejecucion) },
        { titulo: 'Mensaje', clase: 'centro',
          celda: r => (r.asunto_plantilla || r.cuerpo_plantilla)
            ? chip('Redactado acá', 'verde') : chip('De fábrica', 'neutro') },
        { titulo: '', clase: 'derecha', celda: r => puedeEditar
            ? n('div', { estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
                n('button', { clase: 'boton menudo', texto: 'Ajustar',
                              onClick: () => forma(r) }),
                n('button', { clase: 'boton menudo', texto: 'Mensaje',
                              onClick: () => formaPlantilla(r) }),
              ]) : '' },
      ], reglas), puedeEditar ? n('button', {
        clase: 'boton menudo', texto: 'Revisar ahora',
        onClick: async e => {
          e.target.disabled = true;
          try {
            const r = await api.crear('/api/notificaciones/vigilancia/ejecutar');
            nota(r.avisos_emitidos ? `${r.avisos_emitidos} aviso(s) nuevos.` : 'Sin novedades.');
            await cargar();
          } catch (error) { notaError(error); }
        },
      }) : null, true),
    ]));
  }

  /* El envío de correo no se configura desde acá y no debería parecer que sí. Esta tarjeta
     dice tres cosas: cómo está montado ahora, dónde se cambia, y —lo único accionable desde
     la pantalla— si funciona de verdad.

     El botón de prueba existe porque configurar SMTP a ciegas es el camino corto a creer que
     los avisos salen cuando no salen: el sistema guarda el fallo dentro de la fila del aviso
     que no pudo entregar, y nadie mira ahí hasta que alguien echa en falta un correo semanas
     después. */
  /* El servidor de correo se configura acá, y la contraseña se guarda cifrada en la base con
     una clave que vive en el archivo del servidor. Es lo que hace viable ponerlo en pantalla:
     un respaldo de la base, por sí solo, no entrega la contraseña del buzón — y con esa
     contraseña se manda correo COMO la entidad, que es la mitad del trabajo de una campaña de
     suplantación contra sus propios empleados.

     Si un valor está escrito en el .env, el archivo manda y el campo aparece bloqueado
     diciendo por qué. Hay entidades donde la configuración del servidor la administra otro
     equipo con su propio control de cambios, y para ellas el archivo es lo correcto. */
  /* Un botón que dice «Comprobando…» sin moverse es indistinguible de uno roto: la persona no
     sabe si esperar o recargar. Contar los segundos cuesta cuatro líneas y responde esa
     pregunta sola. */
  function ocupar(boton, verbo) {
    const original = boton.textContent;
    const desde = Date.now();
    boton.disabled = true;
    const pintar = () => {
      const seg = Math.round((Date.now() - desde) / 1000);
      boton.textContent = seg ? `${verbo}… ${seg}s` : `${verbo}…`;
    };
    pintar();
    const reloj = setInterval(pintar, 1000);
    return () => {
      clearInterval(reloj);
      boton.disabled = false;
      boton.textContent = original;
    };
  }

  function tarjetaCorreo(datos) {
    const fijados = new Set(datos.fijados_en_archivo || []);
    const salida = n('div', { estilo: 'margin-top:10px' });

    const lMetodo = lista('metodo', [
      { valor: 'graph', texto: 'Microsoft 365 · Graph (recomendado)' },
      { valor: 'smtp', texto: 'Servidor SMTP' },
    ], datos.metodo || 'smtp', { vacio: false });

    const eServidor = entrada('servidor', { valor: datos.servidor, pista: 'smtp.office365.com' });
    const ePuerto = entrada('puerto', { tipo: 'number', min: 1, max: 65535, valor: datos.puerto });
    const eRemitente = entrada('remitente', { valor: datos.remitente,
                                              pista: 'riesgos@b89.io' });
    const eUsuario = entrada('usuario', { valor: datos.usuario,
                                          pista: 'svc-sgr@b89.io' });
    const eClave = entradaClave('contrasena', { autocomplete: 'new-password' });
    const cTls = n('input', { type: 'checkbox', name: 'tls', checked: !!datos.tls });
    const cActivo = n('input', { type: 'checkbox', name: 'habilitado',
                                 checked: !!datos.habilitado });

    const controles = {
      servidor: eServidor, puerto: ePuerto, remitente: eRemitente,
      usuario: eUsuario, tls: cTls, habilitado: cActivo,
    };
    for (const [campo, control] of Object.entries(controles)) {
      if (!puedeEditar || fijados.has(campo)) control.disabled = true;
    }
    if (!puedeEditar || datos.contrasena_fijada_en_archivo) eClave._entrada.disabled = true;

    const nota_ = campo => fijados.has(campo)
      ? 'Fijado en el archivo .env del servidor. Quítalo de ahí para poder cambiarlo acá.'
      : '';

    const cuerpo = [];

    if (!datos.cifrado_disponible) {
      cuerpo.push(n('div', { clase: 'aviso-forma alerta' }, [
        n('b', { texto: 'Falta la biblioteca de cifrado. ' }),
        n('span', { texto:
          'Sin ella la contraseña no se puede guardar desde acá, porque quedaría en claro en '
          + 'la base y viajaría en cada respaldo. Instálala con «pip install cryptography», o '
          + 'escribe SMTP_PASSWORD en el archivo .env.' }),
      ]));
    }

    if (datos.contrasena.ilegible) {
      cuerpo.push(n('div', { clase: 'aviso-forma alerta' }, [
        n('b', { texto: 'La contraseña guardada no se puede descifrar. ' }),
        n('span', { texto:
          'Suele significar que SECRET_KEY cambió en el archivo .env, o que esta base se '
          + 'restauró en otro servidor. Escríbela de nuevo acá abajo.' }),
      ]));
    }

    /* El bloque SMTP entero se oculta con Graph: servidor, puerto, cifrado, usuario y
       contraseña dejan de existir. Dejarlos visibles y desactivados sugeriría que hacen falta
       y son justo los cinco sitios donde la configuración se atasca. */
    const bloqueSmtp = n('div');

    cuerpo.push(conCasilla(cActivo, 'Enviar los avisos también por correo',
      'Con esto apagado, los avisos se siguen registrando en la bandeja del sistema —no se '
      + 'pierde ninguno—, pero nadie recibe nada si no entra a mirarla.'));

    cuerpo.push(campo('Cómo se envía', lMetodo,
      'Con Microsoft 365 usa la misma aplicación de Entra ID que ya está configurada para el '
    + 'directorio: sin servidor, sin puerto y sin contraseña de buzón. Requiere el permiso '
    + 'Mail.Send en esa aplicación.'));

    cuerpo.push(campo('Enviar desde', eRemitente, nota_('remitente')
      || 'El buzón del que salen los avisos. Con Graph tiene que ser un buzón real del '
      + 'inquilino, no un alias ni un grupo.'));

    bloqueSmtp.appendChild(n('div', { clase: 'rejilla c2' }, [
      campo('Servidor', eServidor, nota_('servidor')),
      campo('Puerto', ePuerto, nota_('puerto') || '587 con TLS · 25 para un relé interno.'),
    ]));

    bloqueSmtp.appendChild(conCasilla(cTls, 'Cifrar la conexión (STARTTLS)', nota_('tls')));

    bloqueSmtp.appendChild(n('hr'));
    bloqueSmtp.appendChild(n('h3', { texto: 'Autenticación' }));
    bloqueSmtp.appendChild(n('p', { clase: 'apunte', texto:
      'Déjalo vacío si el servidor es un relé interno que no pide credenciales.' }));

    bloqueSmtp.appendChild(campo('Usuario', eUsuario, nota_('usuario')
      || 'Conviene una cuenta de servicio y no la de una persona: cuando esa persona se vaya '
      + 'de la entidad y le desactiven la cuenta, los avisos dejarían de salir sin que nadie '
      + 'relacione una cosa con la otra.'));

    bloqueSmtp.appendChild(campo(
      datos.contrasena.configurada ? 'Contraseña (escribe una nueva para cambiarla)'
                                   : 'Contraseña',
      eClave,
      datos.contrasena_fijada_en_archivo
        ? 'Fijada en el archivo .env del servidor.'
        : datos.contrasena.configurada
          ? 'Hay una guardada, cifrada. No se muestra ni siquiera enmascarada: el largo ya '
            + 'sería información. Déjalo vacío para conservarla.'
          : 'Se guarda cifrada, con una clave que vive en el archivo del servidor. Un '
            + 'respaldo de la base, por sí solo, no la entrega.'));

    if (datos.contrasena.configurada && !datos.contrasena_fijada_en_archivo && puedeEditar) {
      bloqueSmtp.appendChild(n('button', {
        clase: 'boton menudo', estilo: 'margin-top:-4px',
        texto: 'Borrar la contraseña guardada',
        onClick: async () => {
          const seguir = await confirmar({
            titulo: 'Borrar la contraseña del buzón',
            mensaje: 'El sistema dejará de poder autenticarse contra el servidor de correo. '
                     + 'Los avisos seguirán registrándose en la bandeja.',
            etiqueta: 'Borrar',
          });
          if (!seguir) return;
          try {
            await api.poner('/api/notificaciones/correo', { contrasena: '' });
            nota('Contraseña borrada.', 'hecho');
            await cargar();
          } catch (error) { notaError(error); }
        },
      }));
    }

    cuerpo.push(bloqueSmtp);

    /* Nota para Graph, en el sitio donde estaría el bloque SMTP: dice qué hace falta y qué
       NO, que es la mitad de la respuesta cuando alguien lleva días peleando con un servidor
       de correo que no era necesario. */
    const notaGraph = n('div', { clase: 'aviso-forma' }, [
      n('b', { texto: 'Se envía con la aplicación de Entra ID del directorio. ' }),
      n('span', { texto:
        'No hace falta servidor, puerto, contraseña de buzón ni que el inquilino tenga '
        + 'habilitada la autenticación básica de SMTP. Lo único que hay que agregar es el '
        + 'permiso Mail.Send —de tipo APLICACIÓN— en esa misma aplicación del portal de '
        + 'Azure, con el consentimiento del administrador.' }),
      n('div', { estilo: 'margin-top:8px' }, [
        n('b', { texto: 'Acota ese permiso. ' }),
        n('span', { texto:
          'Sin acotar, Mail.Send permite enviar correo COMO CUALQUIER BUZÓN del inquilino. '
          + 'Exchange permite restringirlo a los buzones que indiques con una directiva de '
          + 'acceso de aplicación; el comando está en MANUAL_CORREO.md.' }),
      ]),
    ]);
    cuerpo.push(notaGraph);

    function conmutarMetodo() {
      const porGraph = lMetodo.value === 'graph';
      bloqueSmtp.hidden = porGraph;
      notaGraph.hidden = !porGraph;
    }
    lMetodo.addEventListener('change', conmutarMetodo);
    conmutarMetodo();

    if (datos.faltan && datos.faltan.length) {
      cuerpo.push(n('div', { clase: 'aviso-forma alerta', estilo: 'margin-top:14px' }, [
        n('b', { texto: 'Falta para que pueda enviar: ' }),
        n('ul', { estilo: 'margin:6px 0 0;padding-left:18px' },
          datos.faltan.map(f => n('li', { texto: f }))),
      ]));
    }

    /* La prueba va después de guardar y no antes: probar valores que todavía están en los
       campos y no en la configuración mediría otra cosa distinta de la que se cree. */
    if (puedeEditar) {
      cuerpo.push(n('hr'));

      /* Dos comprobaciones y en este orden. «¿Llegó el correo?» mezcla cuatro cosas que se
         arreglan en sitios distintos —DNS, cortafuegos, cifrado, buzón— y cuando falla hay que
         deducir cuál. La de conexión las separa, y además no manda nada: se puede repetir
         mientras se ajusta la configuración sin llenar de pruebas el buzón de nadie. */
      cuerpo.push(campo('Comprobar la configuración', n('div', {
        estilo: 'display:flex;gap:10px;align-items:center;flex-wrap:wrap' }, [
        n('button', {
          clase: 'boton', estilo: 'flex:none', texto: 'Probar conexión',
          onClick: async e => {
            const boton = e.currentTarget;
            const fin = ocupar(boton, 'Comprobando');
            vaciar(salida);
            try {
              const r = await api.crear('/api/notificaciones/probar-conexion', {},
                                        { plazoSegundos: 40 });
              salida.appendChild(n('div', {
                clase: 'aviso-forma' + (r.conecta ? '' : ' alerta'),
              }, [
                n('b', { texto: r.conecta
                  ? 'La configuración es correcta. '
                  : 'La comprobación falló. ' }),
                n('span', { texto: r.conecta
                  ? 'El servidor acepta la conexión y las credenciales. Ya puedes enviar un '
                    + 'correo de prueba.'
                  : 'El primer paso en rojo es el que hay que arreglar.' }),
                n('div', { estilo: 'margin-top:10px' }, r.pasos.map(x =>
                  n('div', { estilo: 'display:flex;gap:8px;margin-bottom:6px' }, [
                    n('span', { estilo: 'flex:none;font-weight:700;color:'
                      + (x.ok ? 'var(--verde)' : 'var(--rojo)'),
                      texto: x.ok ? '✓' : '✗' }),
                    n('div', {}, [
                      n('b', { texto: x.paso }),
                      x.detalle ? n('div', { clase: 'ayuda', texto: x.detalle }) : null,
                    ]),
                  ]))),
              ]));
            } catch (error) {
              salida.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
                n('b', { texto: (error.message || 'No se pudo comprobar.') + ' ' }),
                n('span', { texto: (error.detalles || []).join(' ') }),
              ]));
            } finally { fin(); }
          },
        }),
        n('span', { clase: 'ayuda',
                    texto: 'No envía ningún mensaje. Guarda los cambios antes.' }),
      ])));

      const eDestino = entrada('destino_prueba', {
        pista: sesion.usuario.correo || 'tu.correo@b89.io' });
      cuerpo.push(campo('Enviar un correo de prueba a', n('div', { clase: 'reparto' }, [
        eDestino,
        n('button', {
          clase: 'boton menudo', estilo: 'flex:none', texto: 'Enviar prueba',
          onClick: async e => {
            const boton = e.currentTarget;
            const fin = ocupar(boton, 'Enviando');
            vaciar(salida);
            try {
              const r = await api.crear('/api/notificaciones/probar-correo',
                                        { destino: eDestino.value.trim() || null },
                                        { plazoSegundos: 40 });
              salida.appendChild(n('div', { clase: 'aviso-forma' }, [
                n('b', { texto: 'Entregado al servidor. ' }),
                n('span', { texto: r.mensaje }),
              ]));
            } catch (error) {
              salida.appendChild(n('div', { clase: 'aviso-forma alerta' }, [
                n('b', { texto: (error.message || 'No se pudo enviar.') + ' ' }),
                n('ul', { estilo: 'margin:8px 0 0;padding-left:18px' },
                  (error.detalles || []).map(d => n('li', { texto: d,
                                                           estilo: 'margin-bottom:4px' }))),
              ]));
            } finally { fin(); }
          },
        }),
      ]), 'Vacío = a tu propio correo. Guarda los cambios antes de probar.'));
      cuerpo.push(salida);
    }

    const acciones = puedeEditar ? [
      n('button', {
        clase: 'boton principal', texto: 'Guardar',
        onClick: async () => {
          const cambios = {};
          if (!fijados.has('habilitado')) cambios.habilitado = cActivo.checked;
          cambios.metodo = lMetodo.value;
          if (!fijados.has('servidor')) cambios.servidor = eServidor.value.trim();
          if (!fijados.has('puerto')) cambios.puerto = Number(ePuerto.value) || 587;
          if (!fijados.has('remitente')) cambios.remitente = eRemitente.value.trim();
          if (!fijados.has('usuario')) cambios.usuario = eUsuario.value.trim();
          if (!fijados.has('tls')) cambios.tls = cTls.checked;
          /* Vacío significa «no la toques». Para borrarla está su propio botón: que un campo
             vacío borrara la contraseña convertiría cada guardado de otro campo en un borrado
             accidental. */
          const clave = eClave._entrada.value;
          if (clave && !datos.contrasena_fijada_en_archivo) cambios.contrasena = clave;
          try {
            await api.poner('/api/notificaciones/correo', cambios);
            nota('Configuración de correo guardada.', 'hecho');
            await cargar();
          } catch (error) { notaError(error); }
        },
      }),
    ] : null;

    return tarjeta('Servidor de correo', cuerpo, acciones);
  }

  function conCasilla(control, etiqueta, ayuda) {
    return n('div', { estilo: 'margin-top:12px' }, [
      n('label', { clase: 'casilla' }, [control, n('span', { texto: etiqueta })]),
      ayuda ? n('p', { clase: 'ayuda', estilo: 'margin:4px 0 0 27px', texto: ayuda }) : null,
    ]);
  }

  /* El texto que se envía cuando la regla dispara. Sin esto, la única forma de cambiar la
     redacción de un aviso era tocar el código: la entidad quedaba sin poder decir las cosas a
     su manera, y sin poder agregar la coletilla que toda entidad supervisada acaba necesitando
     —a quién escribir, qué plazo aplica, la referencia al procedimiento interno—. */
  async function formaPlantilla(r) {
    let info;
    try {
      info = await api.obtener(`/api/notificaciones/reglas/${r.id}/plantilla`);
    } catch (error) { notaError(error); return; }

    const eAsunto = entrada('asunto_plantilla', {
      valor: info.asunto_plantilla || '', pista: info.de_fabrica.asunto });
    const eCuerpo = area('cuerpo_plantilla', {
      valor: info.cuerpo_plantilla || '', filas: 7 });
    eCuerpo.placeholder = info.de_fabrica.cuerpo;

    const previa = n('div', { clase: 'aviso-forma', estilo: 'white-space:pre-wrap' });

    async function refrescarPrevia() {
      try {
        const v = await api.crear(
          `/api/notificaciones/reglas/${r.id}/plantilla/vista-previa`,
          { asunto_plantilla: eAsunto.value.trim() || null,
            cuerpo_plantilla: eCuerpo.value.trim() || null });
        previa.replaceChildren(
          n('div', { estilo: 'font-size:11px;letter-spacing:.08em;text-transform:uppercase;'
                            + 'color:var(--niebla);margin-bottom:4px', texto: 'Asunto' }),
          n('b', { texto: v.asunto }),
          n('div', { estilo: 'font-size:11px;letter-spacing:.08em;text-transform:uppercase;'
                            + 'color:var(--niebla);margin:10px 0 4px', texto: 'Mensaje' }),
          n('div', { texto: v.cuerpo }),
        );
      } catch (error) {
        previa.replaceChildren(n('div', { clase: 'aviso-forma alerta' }, [
          n('b', { texto: (error.message || 'La plantilla tiene un problema.') + ' ' }),
          n('span', { texto: (error.detalles || []).join(' ') }),
        ]));
      }
    }
    let temporizador;
    const alEscribir = () => {
      clearTimeout(temporizador);
      temporizador = setTimeout(refrescarPrevia, 400);
    };
    eAsunto.addEventListener('input', alEscribir);
    eCuerpo.addEventListener('input', alEscribir);
    refrescarPrevia();

    /* Las variables se insertan pulsándolas. Escribirlas a mano es de donde salen los
       «{responsble}» que el sistema rechaza al guardar: mejor no dar ocasión. */
    function insertar(v) {
      const campo = document.activeElement === eAsunto ? eAsunto : eCuerpo;
      const i = campo.selectionStart ?? campo.value.length;
      campo.value = campo.value.slice(0, i) + `{${v}}` + campo.value.slice(campo.selectionEnd ?? i);
      campo.focus();
      campo.selectionStart = campo.selectionEnd = i + v.length + 2;
      alEscribir();
    }

    dialogoForma({
      titulo: `Mensaje de «${r.nombre}»`,
      ancho: true,
      campos: [
        n('p', { clase: 'apunte', texto:
          'Deja los dos campos vacíos para usar el texto de fábrica, que se muestra en gris '
          + 'como referencia. Lo que escribas acá reemplaza ese texto en todos los avisos de '
          + 'esta regla.' }),
        campo('Asunto', eAsunto),
        campo('Mensaje', eCuerpo),
        n('div', { estilo: 'margin:-4px 0 14px' }, [
          n('div', { clase: 'ayuda', estilo: 'margin-bottom:6px',
                     texto: 'Pulsa una variable para insertarla donde tengas el cursor:' }),
          n('div', { clase: 'reparto' }, info.variables.map(v => n('button', {
            type: 'button', clase: 'boton menudo', title: `${v.descripcion} · ej.: ${v.ejemplo}`,
            texto: `{${v.nombre}}`, onClick: () => insertar(v.nombre),
          }))),
        ]),
        n('h3', { texto: 'Así se verá' }),
        previa,
      ],
      alGuardar: async datos => {
        await api.ajustar(`/api/notificaciones/reglas/${r.id}`, {
          asunto_plantilla: (datos.asunto_plantilla || '').trim() || null,
          cuerpo_plantilla: (datos.cuerpo_plantilla || '').trim() || null,
        });
        nota('Mensaje actualizado.');
        await cargar();
      },
    });
  }

  function forma(r) {
    dialogoForma({
      titulo: `Ajustar «${r.nombre}»`,
      campos: [
        n('p', { clase: 'aviso-forma dato', texto: r.descripcion || '' }),
        campo('Días de antelación', entrada('dias_antelacion', {
          tipo: 'number', min: 0, max: 365, valor: r.dias_antelacion }),
          'Cuántos días antes del vencimiento se emite el aviso.'),
        campo('Avisar al responsable', lista('notificar_responsable',
          [{ valor: 'true', texto: 'Sí' }, { valor: 'false', texto: 'No' }],
          r.notificar_responsable ? 'true' : 'false', { vacio: false }),
          'Manda el aviso a quien tenga asignado el riesgo, el plan o el indicador.'),
        campo('Destinatarios fijos', entrada('destinatarios', {
          valor: (r.destinatarios || []).join(', '),
          pista: 'riesgos@b89.io, auditoria@b89.io' }),
          'Separados por comas. Se usan cuando la regla no avisa al responsable, o cuando el '
          + 'responsable no tiene correo registrado. Sirven para las reglas que le competen a '
          + 'un área entera y no a una persona.'),
        campo('Regla activa', lista('activa',
          [{ valor: 'true', texto: 'Sí' }, { valor: 'false', texto: 'No' }],
          r.activa ? 'true' : 'false', { vacio: false })),
      ],
      etiquetaGuardar: 'Guardar ajustes',
      alGuardar: async datos => {
        aNumeros(datos, ['dias_antelacion']);
        datos.notificar_responsable = datos.notificar_responsable === 'true';
        datos.activa = datos.activa === 'true';
        datos.destinatarios = String(datos.destinatarios || '')
          .split(',').map(x => x.trim()).filter(Boolean);
        await api.ajustar(`/api/notificaciones/reglas/${r.id}`, datos);
        nota('Regla ajustada.');
        await cargar();
      },
    });
  }

  cargar();
  return zona;
}
