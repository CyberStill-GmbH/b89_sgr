/* Panel de evidencias, reutilizable en cualquier registro.

   Se escribió como una pieza y no como una pantalla porque la evidencia se adjunta desde
   sitios distintos —la ficha de un control, un plan, un evento— y el comportamiento debe
   ser idéntico en todos: la persona aprende una sola vez cómo funciona.

   La carga usa FormData sin fijar el encabezado de tipo de contenido a propósito: el
   navegador debe generarlo con su propia frontera de partes, y escribirlo a mano rompe el
   envío de archivos de forma difícil de diagnosticar. */

import { api, puede, sesion } from '../api.js';
import {
  chip, confirmar, cuadro, entero, fechaHora, n, nota, notaError, tarjeta,
} from '../ui.js';

/* Permisos que habilitan cada operación, en el mismo orden que el backend */
const PERMISOS = {
  control:       { adjuntar: ['control:evaluar', 'control:editar'], eliminar: ['control:desestimar'] },
  plan_accion:   { adjuntar: ['plan:editar', 'plan:validar'],       eliminar: ['plan:desestimar'] },
  evento_riesgo: { adjuntar: ['evento:editar', 'evento:cerrar'],    eliminar: ['evento:editar'] },
  riesgo:        { adjuntar: ['riesgo:editar'],                     eliminar: ['riesgo:desestimar'] },
  seguimiento:   { adjuntar: ['seguimiento:registrar'],             eliminar: ['seguimiento:registrar'] },
  kri:           { adjuntar: ['kri:medir', 'kri:editar'],           eliminar: ['kri:editar'] },
  /* Accesos: el sustento de un permiso temporal o de un cambio en la matriz es casi siempre el
     correo que lo autoriza. Sin poder adjuntarlo, la anotación dice qué se decidió pero no
     prueba que alguien lo autorizara, que es lo que se pide en una revisión de accesos. */
  permiso_temporal: { adjuntar: ['acceso:administrar'], eliminar: ['acceso:administrar'] },
  cargo:            { adjuntar: ['acceso:administrar'], eliminar: ['acceso:administrar'] },
  acceso_matriz:    { adjuntar: ['acceso:administrar'], eliminar: ['acceso:administrar'] },
};

function algunPermiso(lista) {
  return (lista || []).some(p => puede(p));
}

export function tamano(bytes) {
  if (!bytes) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/* Devuelve un nodo que se refresca solo tras cada operación.
   `esperada` es el texto de evidencia esperada del control, si aplica. */
export function panelEvidencias(entidad, entidadId, opciones = {}) {
  const contenedor = n('div');
  const permisos = PERMISOS[entidad] || {};
  const puedeAdjuntar = algunPermiso(permisos.adjuntar);
  const puedeRetirar = algunPermiso(permisos.eliminar);

  const entrada = n('input', {
    type: 'file',
    estilo: 'display:none',
    onChange: () => { if (entrada.files.length) subir(entrada.files[0]); },
  });

  const botonAdjuntar = n('button', {
    clase: 'boton principal menudo',
    texto: 'Adjuntar documento',
    onClick: () => entrada.click(),
  });

  async function subir(archivo) {
    const cuerpo = new FormData();
    cuerpo.append('archivo', archivo);
    const detalle = prompt(
      `¿Qué demuestra «${archivo.name}»? (opcional)`,
      opciones.descripcionSugerida || '',
    );
    if (detalle) cuerpo.append('descripcion', detalle);

    botonAdjuntar.disabled = true;
    botonAdjuntar.textContent = 'Subiendo…';
    try {
      /* Sin encabezado Content-Type: lo pone el navegador con su propia frontera */
      const respuesta = await fetch(`/api/evidencias/${entidad}/${entidadId}`, {
        method: 'POST',
        body: cuerpo,
        credentials: 'same-origin',
      });
      const datos = await respuesta.json().catch(() => null);
      if (!respuesta.ok) {
        const error = datos && datos.error;
        const mensaje = typeof error === 'string' ? error
          : (error && error.error) || 'No se pudo adjuntar el documento.';
        const detalles = (error && error.detalles) || (datos && datos.detalles) || [];
        nota(mensaje + (detalles.length ? ' ' + detalles[0] : ''), 'falla', 10);
        return;
      }
      nota(`Se adjuntó «${datos.evidencia.nombre_original}».`);
      for (const advertencia of datos.advertencias || []) nota(advertencia, 'ojo', 12);
      await pintar();
      if (opciones.alCambiar) await opciones.alCambiar();
    } catch {
      nota('No se pudo subir el archivo. Verifica que el servidor siga en ejecución.', 'falla');
    } finally {
      entrada.value = '';
      botonAdjuntar.disabled = false;
      botonAdjuntar.textContent = 'Adjuntar documento';
    }
  }

  async function verificar(evidencia) {
    try {
      const r = await api.crear(`/api/evidencias/archivo/${evidencia.id}/verificar`);
      if (r.integra) {
        nota(`«${evidencia.nombre_original}» está íntegra: el contenido coincide con el `
           + 'registrado al adjuntarla.', 'hecho', 8);
      } else {
        nota(`«${evidencia.nombre_original}» NO está íntegra. ${r.motivo} ${r.recomendacion || ''}`,
             'falla', 14);
      }
    } catch (error) { notaError(error); }
  }

  async function retirar(evidencia) {
    if (!await confirmar({
      titulo: `Retirar «${evidencia.nombre_original}»`,
      mensaje: 'El archivo se borra del disco. El asiento de auditoría conservará su nombre '
             + 'y su hash, pero el documento no se podrá recuperar desde el sistema.',
      etiqueta: 'Retirar', peligro: true,
    })) return;
    try {
      const r = await api.borrar(`/api/evidencias/archivo/${evidencia.id}`);
      nota(r.mensaje);
      await pintar();
      if (opciones.alCambiar) await opciones.alCambiar();
    } catch (error) { notaError(error); }
  }

  async function pintar() {
    let evidencias = [];
    try {
      evidencias = await api.obtener(`/api/evidencias/${entidad}/${entidadId}`);
    } catch (error) {
      contenedor.replaceChildren(n('div', {
        clase: 'aviso-forma error',
        texto: (error && error.message) || 'No se pudo consultar la evidencia.',
      }));
      return;
    }

    const esperada = opciones.esperada
      ? n('p', {
          clase: 'ayuda',
          estilo: 'margin:0 0 12px',
          texto: `Evidencia esperada: ${opciones.esperada}`,
        })
      : null;

    const faltante = opciones.esperada && !evidencias.length
      ? n('div', {
          clase: 'aviso-forma alerta',
          texto: 'Este registro declara una evidencia esperada pero no tiene ningún documento '
               + 'adjunto. La evaluación afirma que el control opera, y no hay con qué '
               + 'demostrarlo ante una revisión.',
        })
      : null;

    const cuerpo = cuadro([
      { titulo: 'Documento', celda: e => n('div', {}, [
          n('a', {
            href: `/api/evidencias/archivo/${e.id}`,
            texto: e.nombre_original,
            title: 'Descargar',
          }),
          e.descripcion ? n('span', { clase: 'sub', texto: e.descripcion }) : null,
        ]) },
      { titulo: 'Tamaño', clase: 'cifra derecha', celda: e => tamano(e.tamano_bytes) },
      { titulo: 'Adjuntado', clase: 'cifra', celda: e => fechaHora(e.creado_en) },
      { titulo: 'Por', celda: e => e.subido_por || '—' },
      { titulo: 'Huella', clase: 'codigo',
        celda: e => n('span', {
          title: `SHA-256 completo: ${e.sha256 || '—'}`,
          estilo: 'font-size:11px;color:var(--niebla)',
          texto: e.sha256 ? e.sha256.slice(0, 12) + '…' : '—',
        }) },
      { titulo: '', clase: 'derecha', celda: e => n('div', {
          estilo: 'display:flex;gap:6px;justify-content:flex-end' }, [
          n('button', {
            clase: 'boton menudo', texto: 'Verificar',
            title: 'Recalcula la huella del archivo y la compara con la registrada',
            onClick: () => verificar(e),
          }),
          puedeRetirar
            ? n('button', { clase: 'boton menudo peligro', texto: 'Retirar',
                            onClick: () => retirar(e) })
            : null,
        ]) },
    ], evidencias, {
      vacio: 'Todavía no hay documentos adjuntos.',
      invitacion: puedeAdjuntar
        ? 'Adjunta el documento que respalda este registro.'
        : 'Tu perfil no permite adjuntar documentos aquí.',
      accion: puedeAdjuntar ? botonAdjuntar : null,
    });

    contenedor.replaceChildren(n('div', {}, [
      faltante,
      esperada,
      cuerpo,
      entrada,
      evidencias.length
        ? n('p', {
            clase: 'ayuda',
            estilo: 'margin-top:12px',
            texto: 'La huella SHA-256 se calcula al adjuntar. «Verificar» la recalcula sobre el '
                 + 'archivo guardado, y así se puede demostrar que el documento no se alteró.',
          })
        : null,
    ]));
  }

  pintar();
  return contenedor;
}

/* Tarjeta completa, para usar como pestaña o sección de una ficha */
export function tarjetaEvidencias(entidad, entidadId, opciones = {}) {
  return tarjeta(
    opciones.titulo || 'Evidencia documental',
    panelEvidencias(entidad, entidadId, opciones),
  );
}

/* ── Cobertura documental, para la pantalla de administración ────────────── */

export async function panelCobertura() {
  const cob = await api.obtener('/api/evidencias/cobertura');

  const bloques = [];

  if (cob.controles_sin_evidencia.length) {
    bloques.push(tarjeta('Controles evaluados sin evidencia adjunta', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Control', celda: x => x.nombre },
      { titulo: 'Evidencia esperada', celda: x => x.evidencia_esperada || '—' },
      { titulo: 'Solidez', clase: 'cifra derecha',
        celda: x => x.solidez === null ? '—' : x.solidez.toFixed(2) },
      { titulo: 'Efectividad', clase: 'centro', celda: x => chip(x.efectividad || 'Sin evaluar') },
      { titulo: '', clase: 'derecha', celda: x => n('a', {
          clase: 'boton menudo', href: `#/riesgos/${x.riesgo_id}`, texto: 'Ver riesgo' }) },
    ], cob.controles_sin_evidencia), null, true));
  }

  if (cob.planes_cerrados_sin_acta.length) {
    bloques.push(tarjeta('Planes cerrados sin acta adjunta', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Acción', celda: x => x.accion },
      { titulo: 'Validado por', celda: x => x.validado_por || '—' },
    ], cob.planes_cerrados_sin_acta), null, true));
  }

  if (cob.eventos_cerrados_sin_sustento.length) {
    bloques.push(tarjeta('Eventos cerrados sin sustento adjunto', cuadro([
      { titulo: 'Código', clase: 'codigo', celda: x => x.codigo },
      { titulo: 'Evento', celda: x => x.titulo },
    ], cob.eventos_cerrados_sin_sustento), null, true));
  }

  return n('div', {}, [
    n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:18px' }, [
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: entero(cob.archivos) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Documentos adjuntos' }),
        n('div', { clase: 'nota', texto: `Ocupan ${tamano(cob.espacio_ocupado_bytes)}` }),
      ]),
      n('div', {
        clase: 'cifrero ' + (cob.porcentaje_respaldo === 100 ? 'calma'
          : cob.porcentaje_respaldo === null ? '' : 'aviso'),
      }, [
        n('div', { clase: 'valor',
                   texto: cob.porcentaje_respaldo === null ? '—' : `${cob.porcentaje_respaldo} %` }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Controles con respaldo' }),
        n('div', { clase: 'nota',
                   texto: `${entero(cob.controles_con_respaldo)} de `
                        + `${entero(cob.controles_evaluados)} controles evaluados` }),
      ]),
      n('div', { clase: 'cifrero' + (cob.planes_cerrados_sin_acta.length ? ' aviso' : ' calma') }, [
        n('div', { clase: 'valor', texto: entero(cob.planes_cerrados_sin_acta.length) }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Planes cerrados sin acta' }),
      ]),
      n('div', { clase: 'cifrero' }, [
        n('div', { clase: 'valor', texto: `${cob.limite_por_archivo_mb} MB` }),
        n('div', { clase: 'etiqueta rotulo', texto: 'Límite por archivo' }),
        n('div', { clase: 'nota', texto: 'Se ajusta con MAX_UPLOAD_MB en el archivo .env' }),
      ]),
    ]),
    bloques.length ? n('div', {}, bloques) : tarjeta(null, n('div', { clase: 'vacio' }, [
      n('div', { clase: 'titular', texto: 'Todo lo que exige respaldo lo tiene.' }),
      n('div', { texto: 'No hay controles evaluados sin evidencia ni cierres sin sustento.' }),
    ])),
    n('p', {
      clase: 'ayuda',
      texto: 'Los documentos se guardan en la carpeta datos\\evidencias, fuera de la base de '
           + 'datos. El respaldo debe incluir las dos cosas: datos\\sgr.db y esa carpeta.',
    }),
  ]);
}
