# Conectar el SGR con Microsoft Entra ID

Este documento explica cómo hacer que las cuentas del SGR salgan de un **grupo concreto** del
directorio de la entidad, y no de todo el inquilino.

Está escrito para que lo siga la persona que administra Azure, que no tiene por qué conocer el
sistema, y la que administra el SGR, que no tiene por qué entrar al portal. Cada paso dice de
quién es.

---

## Lo que hay que tener claro antes de empezar

**El grupo es el control de acceso.** Solo las personas que estén en ese grupo tendrán cuenta y
podrán entrar. El sistema no consulta el resto del inquilino en ningún momento: la única
consulta de personas que existe en el código es la de los miembros de ese grupo.

**La cuenta de administración del SGR no se toca.** Sigue entrando con su contraseña, y ninguna
sincronización puede desactivarla, cambiarla ni quitarle el acceso. Es la que permite entrar si
Azure no responde, si el secreto vence o si alguien borra el grupo. **No la vincules a Entra ID**
— el sistema no te dejará, precisamente por esto.

**Se siguen creando cuentas locales.** Un auditor externo, un consultor, un contratista: cualquiera
que no esté en el directorio de la entidad puede tener su cuenta en el SGR como siempre, con su
contraseña, y la sincronización nunca la tocará.

**Las cuentas llegan sin perfil.** El directorio dice *quién* entra; el administrador del SGR
decide *qué puede hacer*. Hasta que se le asigne un perfil, la persona entra y no ve ninguna
pantalla — con una explicación, no con un error.

**Sacar a alguien del grupo le cierra la puerta en el acto.** No hace falta esperar a la próxima
sincronización: la pertenencia al grupo se comprueba contra Azure en cada ingreso.

---

## Parte 1 · En el portal de Azure

*La hace quien administra Entra ID. Toma unos quince minutos.*

### 1.1 · Crear el grupo (si todavía no existe)

1. Portal de Azure → **Microsoft Entra ID** → **Grupos** → **Nuevo grupo**.
2. Tipo: **Seguridad**. Nombre, por ejemplo: `SGR · Acceso`.
3. Agrega a las personas que deben usar el sistema.
4. Abre el grupo ya creado y copia su **Id. de objeto** (*Object ID*). Es un identificador de
   treinta y seis caracteres. **Anótalo: es el dato 3 de la lista final.**

> El grupo puede contener otros grupos. El sistema resuelve el árbol completo, así que si la
> entidad organiza el acceso como «SGR» conteniendo «Riesgos» y «Auditoría», funciona igual.

### 1.2 · Registrar la aplicación

1. **Microsoft Entra ID** → **Registros de aplicaciones** → **Nuevo registro**.
2. Nombre: `SGR — Sistema de Gestión de Riesgos`.
3. Tipos de cuenta admitidos: **Solo cuentas de este directorio organizativo**.
4. URI de redirección: elige **Web** y escribe la dirección exacta donde corre el SGR seguida de
   `/api/auth/entra/retorno`.

   | Dónde corre el SGR | URI de redirección |
   |---|---|
   | En el equipo de cada persona | `http://localhost:8000/api/auth/entra/retorno` |
   | En un servidor interno | `https://sgr.b89.io/api/auth/entra/retorno` |

   Tiene que coincidir **carácter por carácter**, incluido el protocolo y el puerto. Es el error
   más frecuente de una puesta en marcha, y Entra lo reporta como `AADSTS50011`.

5. **Registrar**. En la pantalla de información general copia:
   - **Id. de aplicación (cliente)** → *dato 1*
   - **Id. de directorio (inquilino)** → *dato 2*

### 1.3 · Conceder los permisos de lectura del directorio

1. Dentro de la aplicación → **Permisos de API** → **Agregar un permiso**.
2. **Microsoft Graph** → **Permisos de aplicación** (no «delegados»; la sincronización corre sin
   nadie delante).
3. Marca exactamente estos dos:
   - `GroupMember.Read.All`
   - `User.Read.All`
4. **Agregar permisos**.
5. Pulsa **Conceder consentimiento del administrador para \<entidad\>**.

> **Este último paso no es opcional.** Sin él los permisos figuran otorgados en la pantalla pero
> no surten efecto, y Graph responde 403.
>
> **Del tipo APLICACIÓN, no «Delegada».** Es el error más silencioso de los dos: un permiso
> delegado solo aplica cuando hay una persona con sesión iniciada, y la sincronización corre
> sin nadie delante. En la lista de permisos, la columna «Tipo» tiene que decir *Aplicación*.
> Tener además la versión delegada no estorba, pero no sustituye a la de aplicación.
>
> Entra tarda **dos o tres minutos** en propagar un consentimiento recién dado. Si pruebas de
> inmediato y falla, espera y vuelve a pulsar «Probar conexión»: el SGR pide un testigo nuevo
> en cada intento, así que no hace falta reiniciar nada.

**Por qué esos dos y no más:** `GroupMember.Read.All` permite leer quién está en un grupo;
`User.Read.All` permite leer los datos de esas personas. Ninguno permite escribir en el
directorio, crear cuentas, cambiar contraseñas ni leer correo. Si el área de seguridad pregunta,
esa es la respuesta: la aplicación **solo lee**, y el sistema solo pide los campos que usa
(nombre, UPN, correo, cargo, área y si la cuenta está habilitada).

### 1.4 · Crear el secreto

1. Dentro de la aplicación → **Certificados y secretos** → **Nuevo secreto de cliente**.
2. Descripción: `SGR`. Vencimiento: el que fije la política de la entidad.
3. Copia el **Valor** (no el «Id. de secreto»). → *dato 4*

> **Solo se ve una vez.** Si cierras la pantalla sin copiarlo, hay que crear otro.
>
> **Anota la fecha de vencimiento en la agenda del área.** Un secreto vencido produce un
> error 401 y la sincronización deja de funcionar de un día para otro. El SGR lo reporta como
> «Microsoft rechazó las credenciales» y sugiere revisar esto primero, pero es mejor renovarlo
> antes de que ocurra.

---

## Los cuatro datos

Al terminar la parte 1 tienes que tener esto:

| # | Dato | Dónde se pone |
|---|---|---|
| 1 | Id. de aplicación (cliente) | Pantalla del SGR |
| 2 | Id. de directorio (inquilino) | Pantalla del SGR |
| 3 | Id. de objeto del grupo | Pantalla del SGR |
| 4 | **Valor del secreto** | **Archivo `.env` del servidor** |

---

## Parte 2 · En el servidor del SGR

*La hace quien administra el sistema.*

### 2.1 · El secreto va en el archivo, no en la pantalla

Abre el archivo `.env` que está junto a `run.py` y agrega esta línea:

```
ENTRA_CLIENT_SECRET=el-valor-que-copiaste-del-portal
```

Guarda y **reinicia el SGR**.

> **Por qué el secreto no se guarda en la base de datos.** Es la credencial que permite leer el
> directorio de la entidad. Si viviera en la base, viajaría en cada respaldo, en cada copia que
> alguien se lleva a un entorno de pruebas y en cada exportación. En el `.env` queda bajo los
> permisos del sistema de archivos del servidor, fuera de los respaldos de datos, y una fuga de
> la base no lo entrega. La pantalla del SGR rechaza guardarlo a propósito.

Si el servidor sale a Internet por un proxy, agrega también:

```
HTTPS_PROXY=http://proxy.b89.io:8080
```

El SGR necesita alcanzar `login.microsoftonline.com` y `graph.microsoft.com` por HTTPS.

### 2.2 · Configurar desde la pantalla

Entra al SGR con la cuenta administradora y ve a
**Administración → Directorio corporativo**.

1. **Conexión con Entra ID.** Escribe el inquilino (*dato 2*) y la aplicación (*dato 1*).
   Guarda.
2. **El grupo.** Puedes escribir el identificador (*dato 3*) o buscarlo por nombre: el buscador
   lo resuelve y llena el campo. Guarda.
3. **Probar conexión.** Debe responder con el nombre del grupo y cuántos miembros tiene. Si no,
   el mensaje dice exactamente qué revisar.
4. **Cómo entran las personas del grupo.**
   - *Cuando alguien sale del grupo*: **Desactivar la cuenta**. Cierra sus sesiones abiertas en
     el acto y conserva su historial, sus riesgos asignados y su rastro de auditoría. Las
     cuentas no se borran nunca.
   - *Sincronización habilitada* y *Mostrar «Entrar con Microsoft»*: enciéndelos.
5. **Ver qué cambiaría.** Muestra la lista completa de altas, bajas y conflictos **sin escribir
   nada**. Revísala.
6. **Aplicar estos cambios.**

### 2.3 · Asignarles el perfil

**Las cuentas nacen sin ningún perfil.** No es un descuido: estar en un grupo de Azure prueba
que la persona trabaja en la entidad, pero no dice qué puede hacer dentro de la matriz de
riesgos. Son dos decisiones distintas y las toman dos personas distintas — si hubiera un perfil
por defecto, quien administra el directorio estaría otorgando accesos al SGR sin saberlo, y el
asiento de auditoría diría «sincronización» en lugar de «se le dio acceso a».

Al terminar de sincronizar, en la misma pantalla verás un aviso con las cuentas que esperan
perfil. Al final de la página, en **Cuentas por procedencia**, cada una tiene el botón
**Asignar perfil**. Marca los roles que le correspondan y guarda.

El cambio surte efecto en el acto: si la persona ya estaba dentro, no necesita volver a entrar.

**Mientras tanto**, quien entre sin perfil ve una pantalla que le explica que su cuenta funciona
y que falta que un administrador le asigne uno. No ve un sistema vacío ni un error.

### 2.4 · La primera vez: el choque de nombres

Si la entidad ya tenía cuentas creadas a mano con los mismos nombres que el directorio, la vista
previa las marcará como **Conflicto** y no las tocará. Es deliberado: pisar una cuenta local
sería la forma más rápida de que alguien pierda su acceso sin entender por qué.

Para resolverlo, en la tabla **Cuentas por procedencia** pulsa **Vincular a Entra ID** sobre la
cuenta local y pega el *Object ID* de esa persona (Portal de Azure → Usuarios → la persona →
Id. de objeto).

Al vincularla, **su contraseña local deja de funcionar**. Es lo que hace que sacarla del grupo en
Azure le cierre el acceso de verdad: si conservara contraseña, seguiría entrando por esa vía.

---

## Cómo entra la gente a partir de ahora

- **Las personas del grupo** pulsan **Entrar con Microsoft** en la pantalla de ingreso. Su
  contraseña y su segundo factor los resuelve Microsoft, en el dominio de Microsoft.
- **Las cuentas locales** —la administradora, los externos— entran con usuario y contraseña como
  siempre. El formulario sigue siendo el camino evidente en la pantalla.

---

## Qué pasa cuando algo falla

| Situación | Qué ocurre |
|---|---|
| Azure no responde | El SGR sigue funcionando. Las cuentas locales entran; las corporativas, no, hasta que vuelva. |
| El secreto venció | La sincronización y el ingreso con Microsoft fallan con un mensaje que lo dice. Las cuentas locales entran igual. |
| Alguien borra el grupo | La sincronización avisa. **Ninguna cuenta se desactiva por esto**: un grupo vacío y un grupo inexistente no se tratan igual. |
| Se pierde el acceso a Azure por completo | Entra con la cuenta administradora local y **desvincula** las cuentas que necesiten seguir trabajando: cada una recupera una contraseña propia. |
| La última cuenta administradora sale del grupo | El sistema **no la desactiva** y lo informa. Asigna la administración a otra cuenta y vuelve a sincronizar. |
| Alguien entra y no ve nada | Le falta el perfil. Asígnaselo en Administración → Directorio corporativo → Cuentas por procedencia. |
| «No tiene permiso para leer el directorio» con los permisos ya concedidos | Pulsa **Probar conexión**: te dice qué permisos trae realmente el testigo que Entra emite. Si sale vacío, el consentimiento no llegó o los permisos son «Delegada» en vez de «Aplicación». |
| «Tu cuenta no está en el grupo autorizado» sobre alguien que sí está | Usa **¿Por qué esta persona no puede entrar?** en la pantalla de conexión. Distingue las tres causas: no está, el grupo configurado es otro, o el grupo tiene la pertenencia oculta. |

### El grupo de pertenencia oculta

Si el grupo se creó como Microsoft 365 con visibilidad **HiddenMembership**, Microsoft omite ese
grupo al comprobar la pertenencia de una persona — sin devolver ningún error. El resultado es
indistinguible de alguien ajeno al grupo, y el sistema rechazaría a quien sí está dentro.

El SGR lo detecta: ante un «no está», contrasta con la lista de miembros del grupo, que es la
misma que usa la sincronización. Si esa lista dice que sí, deja entrar y lo anota en el registro.

Aun así, conviene arreglarlo en origen: concede a la aplicación el permiso de aplicación
**`Member.Read.Hidden`**, o cambia la visibilidad del grupo a *Private*. Sin eso, cada ingreso
paga una consulta extra.

---

## Para la revisión de auditoría

- Cada sincronización deja un asiento en la **pista de auditoría** con el recuento de altas,
  bajas, reactivaciones y conflictos, y quién la ejecutó.
- Cada ingreso con Microsoft queda en la **bitácora de accesos** distinguido de un ingreso con
  contraseña, con la anotación de que se comprobó la pertenencia al grupo.
- El secreto **no aparece en ningún registro**: se excluye explícitamente de los asientos de
  auditoría, de los mensajes de error y de las trazas.
- Los permisos concedidos son **de solo lectura** sobre el directorio, y se pueden auditar en el
  portal: `GroupMember.Read.All` y `User.Read.All`, nada más.

---

## Comprobarlo sin tocar Azure

El sistema trae una prueba que ejercita la integración completa contra un directorio simulado —
sin credenciales, sin red y sin depender del inquilino:

```
PYTHONPATH=. python scripts/prueba_directorio.py
```

Comprueba, entre otras cosas, que ninguna consulta enumere el inquilino completo, que la cuenta
administradora sobreviva a que el grupo se vacíe, que una cuenta del directorio no pueda entrar
con contraseña, y que un `state` ya usado no sirva para un segundo ingreso.
