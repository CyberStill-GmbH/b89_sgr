/* Llaves de seguridad (WebAuthn / FIDO2): el puente entre el navegador y la llave física.

   Todo lo que hay acá es traducción de formatos. La API del navegador entrega ArrayBuffer y el
   servidor habla base64url, así que hay que convertir en los dos sentidos. Es tedioso y no
   tiene alternativa: el estándar lo define así.

   Lo que NO hay acá es criptografía. La firma la hace la llave, la verifica el servidor, y
   este archivo sólo mueve bytes de un lado a otro. Si alguien lo modificara no ganaría nada:
   una firma inválida se rechaza en el servidor, que es donde importa. */

export function hayLlaves() {
  return typeof window.PublicKeyCredential === 'function'
      && typeof navigator.credentials?.create === 'function';
}

function aBytes(base64url) {
  const relleno = '='.repeat((4 - (base64url.length % 4)) % 4);
  const limpio = (base64url + relleno).replace(/-/g, '+').replace(/_/g, '/');
  const crudo = atob(limpio);
  const bytes = new Uint8Array(crudo.length);
  for (let i = 0; i < crudo.length; i += 1) bytes[i] = crudo.charCodeAt(i);
  return bytes;
}

function aTexto(buffer) {
  const bytes = new Uint8Array(buffer);
  let crudo = '';
  for (const b of bytes) crudo += String.fromCharCode(b);
  return btoa(crudo).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/* El navegador exige ArrayBuffer donde el JSON trae texto. */
function prepararRegistro(opciones) {
  return {
    ...opciones,
    challenge: aBytes(opciones.challenge),
    user: { ...opciones.user, id: aBytes(opciones.user.id) },
    excludeCredentials: (opciones.excludeCredentials || [])
      .map(c => ({ ...c, id: aBytes(c.id) })),
  };
}

function prepararIngreso(opciones) {
  return {
    ...opciones,
    challenge: aBytes(opciones.challenge),
    allowCredentials: (opciones.allowCredentials || [])
      .map(c => ({ ...c, id: aBytes(c.id) })),
  };
}

function empaquetarRegistro(credencial) {
  return {
    id: credencial.id,
    rawId: aTexto(credencial.rawId),
    type: credencial.type,
    response: {
      clientDataJSON: aTexto(credencial.response.clientDataJSON),
      attestationObject: aTexto(credencial.response.attestationObject),
      transports: credencial.response.getTransports?.() || [],
    },
  };
}

function empaquetarIngreso(credencial) {
  return {
    id: credencial.id,
    rawId: aTexto(credencial.rawId),
    type: credencial.type,
    response: {
      clientDataJSON: aTexto(credencial.response.clientDataJSON),
      authenticatorData: aTexto(credencial.response.authenticatorData),
      signature: aTexto(credencial.response.signature),
      userHandle: credencial.response.userHandle
        ? aTexto(credencial.response.userHandle) : null,
    },
  };
}

/* Los errores del navegador son secos —«NotAllowedError»— y no dicen qué hacer. Se traducen
   acá porque quien los lee está de pie con una llave en la mano, no leyendo documentación. */
function traducir(error) {
  const nombre = error && error.name;
  if (nombre === 'NotAllowedError') {
    return new Error('No se completó a tiempo o se canceló. Vuelve a intentarlo y toca la '
                   + 'llave cuando parpadee.');
  }
  if (nombre === 'InvalidStateError') {
    return new Error('Esa llave ya está registrada en esta cuenta.');
  }
  if (nombre === 'SecurityError') {
    return new Error('El navegador rechazó la operación por el dominio del sitio. Las llaves '
                   + 'exigen HTTPS y sólo valen en el dominio donde se registraron.');
  }
  if (nombre === 'NotSupportedError') {
    return new Error('Este navegador o esta llave no admiten el tipo de credencial pedido.');
  }
  /* El resto llega con el nombre técnico del navegador. Se conserva: sin él, un fallo raro
     se vuelve indistinguible de cualquier otro y no hay por dónde empezar a mirar. */
  if (error instanceof Error) {
    const etiqueta = nombre && nombre !== 'Error' ? ` (${nombre})` : '';
    return new Error((error.message || 'No se pudo usar la llave.') + etiqueta);
  }
  return new Error(`No se pudo usar la llave. El navegador dijo: ${String(error)}`);
}

export async function crearCredencial(opciones) {
  try {
    const credencial = await navigator.credentials.create({
      publicKey: prepararRegistro(opciones),
    });
    if (!credencial) throw new Error('La llave no devolvió ninguna credencial.');
    return empaquetarRegistro(credencial);
  } catch (error) { throw traducir(error); }
}

export async function firmarDesafio(opciones) {
  try {
    const credencial = await navigator.credentials.get({
      publicKey: prepararIngreso(opciones),
    });
    if (!credencial) throw new Error('La llave no respondió.');
    return empaquetarIngreso(credencial);
  } catch (error) { throw traducir(error); }
}
