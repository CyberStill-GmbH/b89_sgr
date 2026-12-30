/* Línea de reporte: quién es el jefe directo de cada usuario.

   Existe para poder escalar. Un recordatorio que se repite sin llegar a nadie más no consigue
   nada; pasado cierto plazo, lo que mueve una gestión atrasada es que su jefe se entere. Sin esta
   relación el sistema no sabe a quién escalar.

   **Solo administración designa.** Una persona eligiendo a su propio jefe convertiría el
   escalamiento en algo que se puede evitar: bastaría designar a alguien que no vaya a mirar el
   correo. Quien tiene lectura ve la línea completa —auditoría necesita revisarla— pero no la
   cambia. */

import { api, puede } from '../api.js';
import {
  campo, cargando, chip, cuadro, dialogoForma, lista, n, nota, notaError, vistaVacia,
} from '../ui.js';

const PUEDE_DESIGNAR = () => puede('usuario:administrar');

export async function panelSupervision() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Consultando la línea de reporte…'));
    let d;
    try {
      d = await api.obtener('/api/supervision');
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo consultar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }

    const editable = PUEDE_DESIGNAR();
    const dias = d.escalamiento_dias || [];

    zona.replaceChildren(n('div', {}, [
      n('p', { estilo: 'margin:0 0 12px',
               texto: 'A quién reporta cada persona. El aviso de una gestión atrasada copia al '
                    + 'jefe directo cuando pasa el plazo configurado, porque un recordatorio que '
                    + 'se repite sin llegar a nadie más no consigue nada.' }),

      n('div', { clase: dias.length ? 'aviso-forma dato' : 'aviso-forma alerta' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: dias.length
                     ? `El escalamiento ocurre a los ${dias.join(', ')} día(s) de atraso`
                     : 'El escalamiento está desactivado' }),
        n('div', { texto: d.nota }),
      ]),

      n('div', { clase: 'rejilla c4', estilo: 'margin:14px 0' }, [
        cifra(d.resumen.total, 'Cuentas activas'),
        cifra(d.resumen.con_jefe, 'Con jefe registrado', '', 'calma'),
        cifra(d.resumen.sin_jefe, 'Sin jefe registrado',
              'Sus atrasos no pueden escalar',
              d.resumen.sin_jefe ? 'aviso' : 'calma'),
      ]),

      cuadro([
        { titulo: 'Persona', celda: u => u.nombre },
        { titulo: 'Cuenta', clase: 'codigo', celda: u => u.usuario },
        { titulo: 'Correo', celda: u => u.correo
            || n('span', { clase: 'sub', texto: 'sin correo' }) },
        { titulo: 'Reporta a', celda: u => u.jefe
            ? n('span', {}, [
                document.createTextNode(u.jefe),
                u.jefe_sin_correo
                  ? n('div', { clase: 'sub',
                               texto: 'su jefe no tiene correo: el escalamiento no saldría' })
                  : null,
              ])
            : chip('Sin jefe', 'moderado') },
        { titulo: '', clase: 'derecha', celda: u => editable
            ? n('button', {
                clase: 'boton menudo',
                texto: u.jefe_id ? 'Cambiar' : 'Designar',
                onClick: () => dialogoJefe(u, d.usuarios, cargar),
              })
            : '' },
      ], d.usuarios, { vacio: 'No hay cuentas activas.' }),

      editable
        ? null
        : n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
                   texto: 'Tu perfil puede consultar la línea de reporte pero no modificarla: '
                        + 'designar al jefe es una función de administración. Si una persona '
                        + 'pudiera elegir a su propio jefe, el escalamiento sería algo que se '
                        + 'puede evitar.' }),
    ]));
  }

  await cargar();
  return zona;
}

function cifra(valor, etiqueta, apunte = '', tono = '') {
  return n('div', { clase: 'cifrero ' + tono }, [
    n('div', { clase: 'valor', texto: String(valor) }),
    n('div', { clase: 'etiqueta rotulo', texto: etiqueta }),
    apunte ? n('div', { clase: 'nota', texto: apunte }) : null,
  ]);
}

function dialogoJefe(persona, todos, alTerminar) {
  /* La propia persona no aparece en la lista: nadie puede ser su propio jefe, y ofrecerlo para
     luego rechazarlo sería hacer perder el tiempo. Los ciclos sí los rechaza el servidor, porque
     detectarlos aquí exigiría traer toda la cadena de reporte. */
  const candidatos = todos
    .filter(u => u.usuario_id !== persona.usuario_id)
    .map(u => ({
      valor: String(u.usuario_id),
      texto: u.nombre + (u.correo ? '' : '  (sin correo)'),
    }));

  dialogoForma({
    titulo: `Jefe directo de ${persona.nombre}`,
    etiquetaGuardar: 'Guardar',
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: 'Para qué sirve' }),
        n('div', { texto: 'Cuando una gestión a cargo de esta persona se atrasa más de lo '
                        + 'configurado, el aviso copia a su jefe. No se escala todos los días: '
                        + 'un aviso diario deja de leerse en una semana.' }),
      ]),
      n('div', { estilo: 'margin-top:14px' }, [
        campo('Reporta a', lista('supervisor_id', candidatos,
          persona.jefe_id ? String(persona.jefe_id) : '',
          { vacio: 'Sin jefe — sus atrasos no escalarán' }),
          'Un jefe sin correo registrado no recibirá el escalamiento.'),
      ]),
      candidatos.length
        ? null
        : n('p', { clase: 'aviso-forma alerta', estilo: 'margin-top:12px',
                   texto: 'No hay otras cuentas activas para designar como jefe.' }),
    ]),
    alGuardar: async datos => {
      const r = await api.poner(`/api/supervision/${persona.usuario_id}`, {
        supervisor_id: datos.supervisor_id ? Number(datos.supervisor_id) : null,
      });
      nota(r.mensaje, 'hecho');
      if (r.aviso) nota(r.aviso, 'alerta', 12);
      await alTerminar();
    },
  });
}
