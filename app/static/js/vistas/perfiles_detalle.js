/* Detalle y aprobación de los perfiles del sistema.

   Es el mismo control que la matriz de accesos aplicado al propio SGR: qué pantallas ve cada
   perfil, con qué nivel, quién lo aprobó y quién lo ejecutó.

   La pieza que da valor a esta pantalla no es el detalle sino el **desvío**: cada aprobación
   guarda la instantánea de los permisos de ese momento, así que comparándola con los actuales se
   detecta el perfil al que alguien añadió una pantalla después de aprobarlo. Ese es el hallazgo
   que motiva tener el registro; sin la instantánea, un perfil modificado se ve igual que uno
   intacto. */

import { api, puede } from '../api.js';
import {
  campo, cargando, cerrarDialogo, chip, cuadro, dialogo, dialogoForma, entrada, fecha,
  fechaHora, lista, n, nota, notaError, tarjeta, vistaVacia,
} from '../ui.js';
import { panelEvidencias, tarjetaEvidencias } from './evidencias.js';

const PUEDE_APROBAR = () => puede('usuario:administrar');

const TONO_ESTADO = {
  Conforme: 'bajo',
  'Sin aprobación': 'alto',
  'Cambió tras aprobarse': 'moderado',
  'No aplica': 'neutro',
};

const ETIQUETA_NIVEL = {
  escritura: 'Lectura y escritura',
  registro: 'Registro',
  lectura: 'Solo lectura',
  ninguno: 'Sin acceso',
};

export async function panelPerfilesDetalle() {
  const zona = n('div');

  async function cargar() {
    zona.replaceChildren(cargando('Consultando los perfiles…'));
    let datos;
    try {
      datos = await api.obtener('/api/perfiles');
    } catch (error) {
      zona.replaceChildren(vistaVacia('No se pudo consultar.',
        (error && error.message) || 'Inténtalo de nuevo.'));
      return;
    }

    const r = datos.resumen;
    zona.replaceChildren(n('div', {}, [
      n('div', { estilo: 'display:flex;gap:12px;align-items:flex-start;margin-bottom:12px' }, [
        n('p', { estilo: 'margin:0;flex:1',
                 texto: 'El alcance de cada perfil del sistema, con quién lo aprobó y quién lo '
                      + 'ejecutó. Pulsa una fila para ver el detalle pantalla por pantalla.' }),
        n('a', { clase: 'boton', href: '/api/perfiles/reporte.xlsx',
                 texto: 'Descargar el reporte',
                 title: 'Libro con el alcance de cada perfil y su historial de aprobación' }),
      ]),

      n('div', { clase: 'rejilla c4', estilo: 'margin-bottom:16px' }, [
        cifra(r.conformes, 'Conformes', 'El alcance es el aprobado', 'calma'),
        cifra(r.sin_aprobacion, 'Sin aprobación',
              'Nadie documentó quién autorizó su alcance',
              r.sin_aprobacion ? 'alerta' : 'calma'),
        cifra(r.cambiaron_tras_aprobarse, 'Cambiaron tras aprobarse',
              'Hay permisos sin autorizar',
              r.cambiaron_tras_aprobarse ? 'alerta' : 'calma'),
        cifra(r.misma_persona_aprueba_y_ejecuta, 'Aprueba = ejecuta',
              'Hallazgo de segregación de funciones',
              r.misma_persona_aprueba_y_ejecuta ? 'aviso' : 'calma'),
      ]),

      r.administrativos
        ? n('p', { clase: 'aviso-forma dato',
                   texto: `${r.administrativos} perfil(es) administrativo(s) no se revisan acá: `
                        + 'tienen todos los permisos por construcción, así que documentar su '
                        + 'alcance es enumerar el sistema completo. De esos importa quién los '
                        + 'tiene, y eso se ve en la pantalla de usuarios.' })
        : null,

      cuadro([
        { titulo: 'Perfil', celda: p => p.nombre },
        { titulo: 'Origen', clase: 'centro', celda: p => p.del_sistema
            ? chip('Del sistema', 'neutro') : chip('Propio', 'marca') },
        { titulo: 'Usuarios', clase: 'cifra derecha', celda: p => String(p.usuarios) },
        { titulo: 'Pantallas con escritura', clase: 'cifra derecha',
          celda: p => p.con_escritura === null ? 'todas' : String(p.con_escritura) },
        { titulo: 'Estado', clase: 'centro',
          celda: p => chip(p.estado, TONO_ESTADO[p.estado] || 'neutro') },
        { titulo: 'Aprobado por', celda: p => p.aprobado_por || '—' },
        { titulo: 'Fecha', clase: 'cifra', celda: p => p.fecha_aprobacion
            ? fecha(p.fecha_aprobacion) : '—' },
        { titulo: 'Evidencia', clase: 'centro', celda: p => {
            if (p.administrativo) return '—';
            if (p.tiene_evidencia) return chip('Sí', 'bajo');
            return p.fecha_aprobacion ? chip('Falta', 'alto') : '—';
          } },
      ], datos.perfiles, {
        vacio: 'No hay perfiles registrados.',
        alPulsar: p => p.administrativo
          ? nota('Los perfiles administrativos no tienen detalle de alcance: lo tienen todo.',
                 'alerta', 8)
          : dialogoDetalle(p.rol_id, cargar),
      }),

      n('p', { clase: 'ayuda', estilo: 'margin-top:12px',
               texto: '«Cambió tras aprobarse» significa que los permisos del perfil ya no son '
                    + 'los que se aprobaron. No es necesariamente un error: puede ser un cambio '
                    + 'legítimo al que le falta registrar la autorización.' }),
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

async function dialogoDetalle(rolId, alTerminar) {
  let d;
  try {
    d = await api.obtener(`/api/perfiles/${rolId}`);
  } catch (error) { notaError(error); return; }

  const v = d.aprobacion_vigente;

  dialogo({
    titulo: `Perfil «${d.nombre}»`,
    ancho: true,
    contenido: n('div', {}, [
      /* El desvío va primero: es la conclusión, y ponerla después de la tabla obligaría a
         recorrer dieciséis filas para llegar a lo que importa. */
      n('div', { clase: 'aviso-forma '
        + (d.desvio.coincide ? 'dato' : 'alerta') }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: d.desvio.sin_aprobacion ? 'Sin aprobación registrada'
                     : (d.desvio.coincide ? 'El alcance es el aprobado'
                                          : 'El alcance cambió tras la aprobación') }),
        n('div', { texto: d.desvio.lectura }),
        d.desvio.añadidos.length
          ? n('div', { estilo: 'margin-top:6px' }, [
              n('span', { clase: 'rotulo', texto: 'Permisos añadidos: ' }),
              n('span', { clase: 'cifra', texto: d.desvio.añadidos.join(', ') }),
            ])
          : null,
        d.desvio.retirados.length
          ? n('div', { estilo: 'margin-top:4px' }, [
              n('span', { clase: 'rotulo', texto: 'Permisos retirados: ' }),
              n('span', { clase: 'cifra', texto: d.desvio.retirados.join(', ') }),
            ])
          : null,
      ]),

      n('div', { clase: 'rejilla c4', estilo: 'margin:14px 0' }, [
        cifra(d.resumen.con_escritura, 'Con escritura'),
        cifra(d.resumen.solo_lectura, 'Solo lectura'),
        cifra(d.resumen.sin_acceso, 'Sin acceso'),
        cifra(d.usuarios, 'Usuarios con el perfil'),
      ]),

      tarjeta('Alcance pantalla por pantalla', cuadro([
        { titulo: 'Pantalla', celda: x => x.nombre },
        { titulo: 'Nivel', clase: 'centro', celda: x => chip(
            ETIQUETA_NIVEL[x.nivel],
            { escritura: 'alto', registro: 'moderado', lectura: 'bajo' }[x.nivel]
            || 'neutro') },
        { titulo: 'Qué permite', celda: x => x.descripcion },
      ], d.pantallas, {})),

      tarjeta('Historial de aprobación', d.historial.length
        ? n('div', {}, [
            cuadro([
              { titulo: 'Tipo', celda: x => x.tipo },
              { titulo: 'Aprobado por', celda: x => x.aprobado_por },
              { titulo: 'Fecha', clase: 'cifra', celda: x => fecha(x.fecha_aprobacion) },
              { titulo: 'Ejecutado por', celda: x => x.ejecutado_por || '—' },
              { titulo: 'Fecha', clase: 'cifra',
                celda: x => x.fecha_ejecucion ? fecha(x.fecha_ejecucion) : '—' },
              { titulo: 'Referencia', celda: x => x.referencia || '—' },
              { titulo: 'Permisos', clase: 'cifra derecha',
                celda: x => String(x.permisos_aprobados.length) },
              { titulo: 'Evidencia', clase: 'centro', celda: x => n('button', {
                  clase: 'boton menudo' + (x.tiene_evidencia ? '' : ' peligro'),
                  texto: x.tiene_evidencia ? 'Ver' : 'Falta',
                  onClick: ev => {
                    ev.stopPropagation();
                    cerrarDialogo({ forzar: true });
                    dialogoEvidenciaAprobacion(x, d.nombre, alTerminar);
                  },
                }) },
              { titulo: '', celda: x => x.misma_persona_aprueba_y_ejecuta
                  ? n('span', { clase: 'perfil-marca privilegiado',
                                title: 'La misma persona aprobó y ejecutó el cambio: es un '
                                     + 'hallazgo de segregación de funciones.',
                                texto: 'aprueba = ejecuta' })
                  : '' },
            ], d.historial, {}),
            n('p', { clase: 'ayuda', estilo: 'margin-top:10px',
                     texto: 'Cada fila guarda la instantánea de los permisos aprobados en ese '
                          + 'momento. Es lo que permite detectar un cambio posterior sin '
                          + 'autorizar.' }),
          ])
        : n('p', { clase: 'ayuda',
                   texto: 'Todavía no hay ninguna aprobación registrada para este perfil.' })),
    ]),
    acciones: [
      n('button', { clase: 'boton', texto: 'Cerrar',
                    onClick: () => cerrarDialogo({ forzar: true }) }),
      PUEDE_APROBAR()
        ? n('button', {
            clase: 'boton principal',
            texto: d.historial.length ? 'Registrar una modificación' : 'Registrar la aprobación',
            onClick: () => {
              cerrarDialogo({ forzar: true });
              dialogoAprobacion(d, alTerminar);
            },
          })
        : null,
    ],
  });
}

function dialogoAprobacion(detalle, alTerminar) {
  const hoy = new Date().toISOString().slice(0, 10);
  const primera = !detalle.historial.length;

  dialogoForma({
    titulo: `${primera ? 'Aprobación' : 'Modificación'} del perfil «${detalle.nombre}»`,
    etiquetaGuardar: 'Registrar',
    ancho: true,
    campos: n('div', {}, [
      n('div', { clase: 'aviso-forma dato' }, [
        n('div', { estilo: 'font-weight:600;margin-bottom:3px',
                   texto: 'Se deja constancia del alcance ACTUAL del perfil' }),
        n('div', { texto: `Ahora mismo: escritura en ${detalle.resumen.con_escritura} `
                        + `pantalla(s), lectura en ${detalle.resumen.solo_lectura}. Si el perfil `
                        + 'cambia después, el sistema lo señalará comparándolo con esta '
                        + 'instantánea.' }),
      ]),
      n('div', { clase: 'fila c2', estilo: 'margin-top:14px' }, [
        campo('Tipo', lista('tipo',
          [{ valor: 'Aprobación', texto: 'Aprobación inicial' },
           { valor: 'Modificación', texto: 'Modificación del alcance' },
           { valor: 'Revisión', texto: 'Revisión periódica sin cambios' }],
          primera ? 'Aprobación' : 'Modificación'),
          'La revisión sirve para recertificar sin cambiar nada.'),
        campo('Referencia', entrada('referencia', { maximo: 160, pista: 'Acta CR-2026-08' }),
              'Acta, ticket o memorando que respalda la decisión.'),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Aprobado por', entrada('aprobado_por', {
          requerido: true, maximo: 160, valor: 'Comité de Riesgos' }),
          'Quién autorizó este alcance.'),
        campo('Fecha de aprobación', entrada('fecha_aprobacion', {
          tipo: 'date', requerido: true, valor: hoy })),
      ]),
      n('div', { clase: 'fila c2' }, [
        campo('Ejecutado por', entrada('ejecutado_por', { maximo: 160 }),
              'Quién aplicó el cambio en el sistema.'),
        campo('Fecha de ejecución', entrada('fecha_ejecucion', { tipo: 'date' })),
      ]),
      n('p', { clase: 'aviso-forma alerta', estilo: 'margin-top:4px',
               texto: 'Que quien aprueba y quien ejecuta sean la misma persona es un hallazgo de '
                    + 'segregación de funciones. Si no pudieron ser distintas, explícalo en las '
                    + 'observaciones.' }),
      campo('Observaciones', entrada('observaciones', { maximo: 2000 })),
    ]),
    alGuardar: async datos => {
      const r = await api.crear(`/api/perfiles/${detalle.rol_id}/aprobaciones`, {
        ...datos,
        ejecutado_por: datos.ejecutado_por || null,
        fecha_ejecucion: datos.fecha_ejecucion || null,
      });
      nota(`${r.mensaje} ${r.siguiente_paso}`, r.aviso ? 'alerta' : 'hecho', 12);
      if (r.aviso) nota(r.aviso, 'alerta', 14);
      await alTerminar();
    },
  });
}

function dialogoEvidenciaAprobacion(aprobacion, nombrePerfil, alTerminar) {
  dialogo({
    titulo: `Evidencia de la ${aprobacion.tipo.toLowerCase()} de «${nombrePerfil}»`,
    ancho: true,
    contenido: n('div', {}, [
      n('p', { clase: 'ayuda', estilo: 'margin:0 0 12px',
               texto: `El acta o el correo con que ${aprobacion.aprobado_por} autorizó este `
                    + 'alcance. Es lo que una auditoría pide para verificar que el cambio de '
                    + 'privilegios estuvo autorizado.' }),
      panelEvidencias('aprobacion_perfil', aprobacion.id, { alCambiar: alTerminar }),
    ]),
  });
}
