/* Retirar un registro: desestimar o eliminar.

   Se resuelve en un módulo compartido porque las reglas son las mismas en los cinco módulos
   —riesgos, controles, planes, eventos e indicadores— y repetirlas cinco veces garantiza que
   alguna quede distinta. Cada pantalla llama a `botonesRetiro` y recibe los botones que
   correspondan al perfil de quien mira.

   Las dos operaciones se presentan con jerarquía distinta a propósito:

   *Desestimar* es la acción normal y visible. Es una decisión de gestión y exige sustento
   escrito y aprobación del Comité. El registro queda en el histórico.

   *Eliminar* es secundaria y solo aparece para administración. Existe para un error de tecleo,
   y el diálogo lo dice con esas palabras, porque quien la ve tiene que entender que no es la
   forma de descartar algo: es la forma de deshacer un registro que nunca debió existir. */

import { api, puede } from '../api.js';
import { campo, confirmar, dialogoForma, entrada, area, n, nota, notaError } from '../ui.js';

/* Cómo se llama cada cosa, para que los mensajes no digan «el registro» */
const NOMBRES = {
  riesgo: { articulo: 'el', nombre: 'riesgo' },
  control: { articulo: 'el', nombre: 'control' },
  plan: { articulo: 'el', nombre: 'plan de acción' },
  evento: { articulo: 'el', nombre: 'evento de pérdida' },
  kri: { articulo: 'el', nombre: 'indicador' },
};

const PERMISO_DESESTIMAR = {
  riesgo: 'riesgo:desestimar',
  control: 'control:desestimar',
  plan: 'plan:desestimar',
  evento: 'evento:desestimar',
  kri: 'kri:desestimar',
};

function hoy() {
  return new Date().toISOString().slice(0, 10);
}

/* ── Desestimar ─────────────────────────────────────────────────────────────
   El formulario pide las cuatro cosas que exige el respaldo. El motivo es un área de
   texto y no una línea: se piden veinte caracteres como mínimo porque «ya no aplica» no
   permite reconstruir la decisión seis meses después, cuando alguien pregunte. */

export function dialogoDesestimar(entidad, registro, alTerminar) {
  const { articulo, nombre } = NOMBRES[entidad] || { articulo: 'el', nombre: 'registro' };

  dialogoForma({
    titulo: `Desestimar ${articulo} ${nombre} ${registro.codigo || ''}`.trim(),
    etiquetaGuardar: 'Desestimar',
    ancho: true,
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:4px',
                   texto: 'Se aparta de la gestión, no se borra' }),
        n('div', { texto: `${articulo.charAt(0).toUpperCase() + articulo.slice(1)} ${nombre} `
                        + 'queda en el histórico marcado como inactivo, con este sustento y la '
                        + 'aprobación que registres. Sigue apareciendo en la auditoría y en los '
                        + 'reportes, y se puede devolver a la gestión más adelante.' }),
      ]),
      registro.nombre || registro.accion || registro.titulo
        ? n('p', { clase: 'ayuda', estilo: 'margin:10px 0 0',
                   texto: registro.nombre || registro.accion || registro.titulo })
        : null,
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Motivo', area('motivo', {
          filas: 4, requerido: true,
          pista: 'Por qué se aparta de la gestión. Al menos 20 caracteres: tiene que poder '
               + 'entenderse dentro de seis meses sin más contexto.',
        }), 'Queda en la constancia y en la pista de auditoría.'),
      ]),
      n('div', { clase: 'fila c3' }, [
        campo('Aprobado por', entrada('aprobado_por', {
          requerido: true, valor: 'Comité de Riesgos',
        }), 'Quién autorizó la decisión.'),
        campo('Fecha de aprobación', entrada('fecha_aprobacion', {
          tipo: 'date', requerido: true, valor: hoy(),
        }), 'No puede ser futura.'),
        campo('Acta', entrada('acta', { pista: 'Acta CR-2026-07' }),
              'Referencia de la sesión, para poder rastrearla.'),
      ]),
      entidad === 'control'
        ? n('p', { clase: 'aviso-forma alerta', estilo: 'margin-top:12px',
                   texto: 'Al desestimar el control, el riesgo residual se recalcula de '
                        + 'inmediato: dejará de contar su mitigación y la exposición subirá.' })
        : null,
    ]),
    alGuardar: async datos => {
      await api.crear(`/api/registros/${entidad}/${registro.id}/desestimar`, datos);
      nota(`Se desestimó ${registro.codigo || 'el registro'}. Queda en el histórico con su `
         + 'sustento.', 'hecho', 9);
      if (alTerminar) alTerminar();
    },
  });
}

/* ── Eliminar ───────────────────────────────────────────────────────────────
   Antes de ofrecer el botón se consulta qué depende del registro, porque es mejor explicar
   que no se puede y por qué, que dejar intentarlo y devolver un rechazo. */

export async function eliminarRegistro(entidad, registro, alTerminar) {
  const { articulo, nombre } = NOMBRES[entidad] || { articulo: 'el', nombre: 'registro' };

  let estado;
  try {
    estado = await api.obtener(`/api/registros/${entidad}/${registro.id}/dependencias`);
  } catch (error) {
    notaError(error);
    return;
  }

  if (!estado.eliminable) {
    await confirmar({
      titulo: `No se puede eliminar ${registro.codigo || ''}`.trim(),
      mensaje: `${estado.motivo_no_eliminable} Para apartarlo de la gestión usa «Desestimar», `
             + 'que conserva el histórico y pide el sustento correspondiente.',
      etiqueta: 'Entendido',
      soloAviso: true,
    });
    return;
  }

  if (!await confirmar({
    titulo: `Eliminar ${articulo} ${nombre} ${registro.codigo || ''}`.trim(),
    mensaje: 'Esta opción es para corregir un error de tecleo: se registró algo que no debía '
           + `existir. ${articulo.charAt(0).toUpperCase() + articulo.slice(1)} ${nombre} `
           + `desaparece de la base y su código ${registro.codigo || ''} vuelve a estar `
           + 'disponible para el siguiente registro.\n\n'
           + 'Si lo que quieres es descartar una decisión de gestión, la operación es '
           + '«Desestimar»: deja el registro en el histórico con su sustento.',
    etiqueta: 'Eliminar y liberar el código',
    peligro: true,
  })) return;

  try {
    const r = await api.borrar(`/api/registros/${entidad}/${registro.id}`);
    nota(r.mensaje, 'hecho', 9);
    if (alTerminar) alTerminar();
  } catch (error) {
    notaError(error);
  }
}

/* ── Devolver a la gestión ──────────────────────────────────────────────── */

export async function reactivarRegistro(entidad, registro, alTerminar) {
  const { articulo, nombre } = NOMBRES[entidad] || { articulo: 'el', nombre: 'registro' };
  if (!await confirmar({
    titulo: `Devolver a la gestión ${registro.codigo || ''}`.trim(),
    mensaje: `${articulo.charAt(0).toUpperCase() + articulo.slice(1)} ${nombre} vuelve a la `
           + 'gestión activa. La constancia de la desestimación se conserva: el histórico '
           + 'mostrará que se apartó y que se retomó.',
    etiqueta: 'Devolver a la gestión',
  })) return;

  try {
    const r = await api.crear(`/api/registros/${entidad}/${registro.id}/reactivar`, {});
    nota(r.mensaje, 'hecho');
    if (alTerminar) alTerminar();
  } catch (error) {
    notaError(error);
  }
}

/* ── Los botones que corresponden al perfil y al estado del registro ─────── */

export function botonesRetiro(entidad, registro, alTerminar, opciones = {}) {
  const puedeDesestimar = puede(PERMISO_DESESTIMAR[entidad]);
  const puedeEliminar = puede('registro:eliminar');
  const clase = 'boton menudo' + (opciones.menudo === false ? '' : '');

  /* Los cinco modelos no expresan el retiro igual: planes y eventos lo llevan en su estado,
     el resto en una marca de inactivo. La tabla refleja la del servidor. */
  const POR_ESTADO = {
    plan: ['Cerrado', 'Cancelado'],
    evento: ['Descartado'],
  };
  const retirado = POR_ESTADO[entidad]
    ? POR_ESTADO[entidad].includes(registro.estado)
    : registro.activo === false;

  /* Un plan cerrado se completó: no se «devuelve a la gestión», porque eso borraría el hecho
     de que se cumplió. Si hace falta volver a intervenir, se registra un plan nuevo. */
  if (entidad === 'plan' && registro.estado === 'Cerrado') return [];

  if (retirado) {
    return puedeDesestimar
      ? [n('button', {
          clase, texto: 'Devolver a la gestión',
          title: 'Vuelve a la gestión activa; la constancia se conserva',
          onClick: () => reactivarRegistro(entidad, registro, alTerminar),
        })]
      : [];
  }

  const botones = [];
  if (puedeDesestimar) {
    botones.push(n('button', {
      clase, texto: 'Desestimar',
      title: 'Apartar de la gestión con sustento y aprobación del Comité; queda en el histórico',
      onClick: () => dialogoDesestimar(entidad, registro, alTerminar),
    }));
  }
  if (puedeEliminar) {
    botones.push(n('button', {
      clase: clase + ' peligro', texto: 'Eliminar',
      title: 'Solo para corregir un error de tecleo: borra el registro y libera su código',
      onClick: () => eliminarRegistro(entidad, registro, alTerminar),
    }));
  }
  return botones;
}
