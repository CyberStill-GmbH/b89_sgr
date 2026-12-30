/* Cliente de la API del SGR.
   La sesión viaja en una cookie que el servidor marca como httponly, así que el
   navegador la reenvía sola; el token en memoria sirve para el encabezado
   Authorization mientras la pestaña siga abierta. No se guarda nada en el
   almacenamiento del navegador: al cerrar sesión no queda rastro en el equipo. */

/* No se guarda ningún token en memoria. La sesión viaja en la cookie HttpOnly que el
   navegador reenvía sola, y que JavaScript no puede leer: si alguna vez existiera una
   inyección en la interfaz, no habría credencial que robar. El encabezado Authorization
   sigue existiendo en la API para scripts y clientes que no son navegador. */
export let sesion = { usuario: null, permisos: [] };

/* Error con la forma que devuelve el backend: {error, detalles?} */
export class ErrorApi extends Error {
  constructor(mensaje, codigo, detalles, cuerpo) {
    super(mensaje);
    this.codigo = codigo;
    this.detalles = detalles || [];
    this.cuerpo = cuerpo;
  }
}

function normalizar(cuerpo, codigo) {
  const e = cuerpo && cuerpo.error;
  if (typeof e === 'string') return new ErrorApi(e, codigo, cuerpo.detalles, cuerpo);
  if (e && typeof e === 'object') {
    return new ErrorApi(e.error || 'No se pudo completar la operación.', codigo,
                        e.detalles || cuerpo.detalles, cuerpo);
  }
  if (cuerpo && cuerpo.detalles) {
    return new ErrorApi('Revisa los datos enviados.', codigo, cuerpo.detalles, cuerpo);
  }

  /* Acá no hay nada que traducir: el servidor respondió algo que no tiene la forma de un
     error del sistema —un 500, una página del proxy, una respuesta vacía—. Decir «no se pudo
     completar la operación» deja a todo el mundo sin nada: a quien lo sufre y a quien tiene
     que arreglarlo. El código de respuesta es lo mínimo que permite buscarlo en el registro.
     La validación de FastAPI llega así cuando falta un campo, y su detalle se conserva. */
  const validacion = Array.isArray(cuerpo && cuerpo.detail)
    ? cuerpo.detail.map(d => {
        const donde = Array.isArray(d.loc) ? d.loc.slice(1).join('.') : '';
        return donde ? `${donde}: ${d.msg}` : d.msg;
      })
    : [];
  return new ErrorApi(
    `El servidor respondió ${codigo} sin explicación.`
    + (codigo >= 500 ? ' Búscalo en el registro del sistema por la hora.' : ''),
    codigo, validacion, cuerpo,
  );
}

/* Un sondeo automático —la campana de avisos, que se refresca sola cada dos minutos— no debe
   contar como actividad de la persona. Si contara, una pantalla abierta mantendría la sesión
   viva indefinidamente y el cierre por inactividad no serviría para nada. Se marca con una
   cabecera que el servidor reconoce. */
async function peticion(metodo, ruta, cuerpo, opcionesExtra = {}) {
  const opciones = {
    method: metodo,
    headers: { 'Accept': 'application/json' },
    credentials: 'same-origin',
  };
  if (opcionesExtra.sondeo) opciones.headers['X-Sondeo-Automatico'] = '1';

  /* Plazo del lado del navegador. Sin esto, una petición que el servidor no contesta deja el
     botón en «Comprobando…» hasta que el navegador se rinda por su cuenta, que son minutos.
     Un botón así es indistinguible de uno roto: la persona no sabe si esperar o recargar. */
  let cortar;
  if (opcionesExtra.plazoSegundos) {
    const abortador = new AbortController();
    opciones.signal = abortador.signal;
    cortar = setTimeout(() => abortador.abort(), opcionesExtra.plazoSegundos * 1000);
  }
  if (cuerpo !== undefined) {
    opciones.headers['Content-Type'] = 'application/json';
    opciones.body = JSON.stringify(cuerpo);
  }

  let respuesta;
  try {
    respuesta = await fetch(ruta, opciones);
  } catch (fallo) {
    if (fallo && fallo.name === 'AbortError') {
      throw new ErrorApi(
        `El servidor no respondió en ${opcionesExtra.plazoSegundos} segundos.`, 0,
        ['La operación puede seguir su curso en el servidor. Vuelve a intentarlo en un momento;'
         + ' si se repite, avisa al área de sistemas.']);
    }
    throw new ErrorApi(
      'El servidor no responde. Verifica que la ventana de comandos siga abierta.', 0);
  } finally {
    clearTimeout(cortar);
  }

  if (respuesta.status === 204) return null;

  let datos = null;
  const tipo = respuesta.headers.get('Content-Type') || '';
  if (tipo.includes('application/json')) {
    try { datos = await respuesta.json(); } catch { datos = null; }
  }

  if (!respuesta.ok) {
    if (respuesta.status === 401) {
      /* la cookie la invalida el servidor */
      sesion = { usuario: null, permisos: [] };
      /* Se distingue el cierre por inactividad para poder decir por qué: «vuelve a iniciar
         sesión» sin explicación parece un fallo del sistema, y no lo es. */
      const detalle = datos && datos.error;
      const porInactividad = Boolean(detalle && detalle.por_inactividad);
      window.dispatchEvent(new CustomEvent('sgr:sin-sesion', {
        detail: { porInactividad },
      }));
    }
    throw normalizar(datos, respuesta.status);
  }
  return datos;
}

/* Convierte {tipo:'RO', activo:true} en ?tipo=RO&activo=true, omitiendo vacíos */
export function consulta(ruta, params) {
  const p = new URLSearchParams();
  for (const [clave, valor] of Object.entries(params || {})) {
    if (valor === undefined || valor === null || valor === '' || valor === false) continue;
    p.append(clave, valor);
  }
  const cadena = p.toString();
  return cadena ? `${ruta}?${cadena}` : ruta;
}

export const api = {
  obtener: (ruta, params) => peticion('GET', consulta(ruta, params)),
  /* Igual que «obtener», pero sin renovar la marca de actividad de la sesión: es para lo que
     la interfaz consulta por su cuenta, no porque la persona haya pedido nada. */
  sondear: (ruta, params) => peticion('GET', consulta(ruta, params), undefined, { sondeo: true }),
  crear:   (ruta, cuerpo, opciones) => peticion('POST', ruta, cuerpo, opciones || {}),
  ajustar: (ruta, cuerpo) => peticion('PATCH', ruta, cuerpo),
  poner:   (ruta, cuerpo) => peticion('PUT', ruta, cuerpo),
  /* DELETE con cuerpo: lo necesita la revocación del segundo factor, que pide un
     motivo. No es lo más habitual, pero es válido y evita inventar un POST que
     signifique borrar. */
  borrar:  (ruta, cuerpo) => peticion('DELETE', ruta, cuerpo),
};

/* ── Sesión ─────────────────────────────────────────────────────────────── */

/* Segundo paso del ingreso: se presenta el código de la aplicación autenticadora. */
export async function ingresarConCodigo(testigo, codigo) {
  const datos = await peticion('POST', '/api/mfa/ingresar',
                               { testigo, codigo, solo_cookie: true });
  sesion = { usuario: datos.usuario, permisos: datos.permisos };
  return datos;
}

/* Segundo paso del ingreso con llave de seguridad. Es la MISMA puerta que el código: entrega
   la misma sesión y se guarda igual. Tener dos formas de fijar la sesión fue justo lo que
   permitió que una de ellas se quedara sin el usuario y los permisos. */
export async function ingresarConLlave(testigo, respuesta) {
  const datos = await peticion('POST', '/api/mfa/llaves/ingresar',
                               { testigo, respuesta, solo_cookie: true });
  sesion = { usuario: datos.usuario, permisos: datos.permisos };
  return datos;
}

export async function ingresar(usuario, clave) {
  /* solo_cookie pide al servidor que NO devuelva el token: el navegador se queda con la
     cookie HttpOnly y no hay credencial alcanzable desde JavaScript. */
  const datos = await peticion('POST', '/api/auth/ingresar',
                               { usuario, clave, solo_cookie: true });
  /* Si la cuenta tiene segundo factor, el primer paso no abre sesión: devuelve un testigo y
     el llamador tiene que pedir el código. Se devuelve tal cual, sin fijar la sesión. */
  if (datos && datos.segundo_factor_requerido) return datos;
  /* No se conserva el token: la cookie basta para el navegador */
  sesion = { usuario: datos.usuario, permisos: datos.permisos };
  return datos;
}

export async function recuperarSesion() {
  /* Al recargar la página el token en memoria se perdió, pero la cookie sigue
     vigente: si el servidor la reconoce, se reconstruye la sesión. */
  const usuario = await peticion('GET', '/api/auth/yo');
  const permisos = await peticion('GET', '/api/auth/permisos');
  sesion = { usuario, permisos: permisos.permisos };
  return sesion;
}

export async function salir() {
  try { await peticion('POST', '/api/auth/salir'); } catch { /* la sesión ya no era válida */ }
  /* nada que limpiar: no hay token en memoria */
  sesion = { usuario: null, permisos: [] };
}

export async function cambiarClave(claveActual, claveNueva) {
  return peticion('POST', '/api/auth/cambiar-clave',
                  { clave_actual: claveActual, clave_nueva: claveNueva });
}

export function puede(permiso) {
  return sesion.permisos.includes(permiso);
}
