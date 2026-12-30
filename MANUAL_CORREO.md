# Notificaciones por correo

El sistema **siempre** registra los avisos en la bandeja interna, esté el correo configurado o
no. Ningún aviso se pierde por un fallo de correo. Lo que añade el correo es que la gente se
entere sin tener que entrar a mirar.

---

## La vía recomendada con Microsoft 365: Graph

**Si la entidad usa Microsoft 365 y ya tiene el ingreso con Entra ID funcionando, esta es la
opción.** No usa SMTP en absoluto: manda el correo por Microsoft Graph con la **misma
aplicación y el mismo secreto** que ya están configurados para el directorio.

Lo que deja de hacer falta: servidor, puerto, TLS, buzón con contraseña, autenticación básica
habilitada en el inquilino, y salida por el puerto 587 en el cortafuegos. Cada una de esas
seis es un sitio donde la configuración se atasca, y ninguna depende de este sistema.

### Ponerlo en marcha

**1 · Un permiso más en la aplicación.** Portal de Azure → Registros de aplicaciones → tu
aplicación → Permisos de API → Agregar → Microsoft Graph → **Permisos de aplicación** →
`Mail.Send`. Después, **Conceder consentimiento del administrador**.

**2 · Acota ese permiso. No es opcional.**

Sin acotar, `Mail.Send` de aplicación permite enviar correo **como cualquier buzón del
inquilino**. Convierte a esta aplicación en capaz de suplantar a cualquier persona de la
entidad, y eso no se sostiene en una revisión. Exchange Online permite restringirlo a los
buzones que indiques:

```powershell
Connect-ExchangeOnline

# Un grupo de seguridad con SOLO el buzón desde el que envía el SGR
New-DistributionGroup -Name "SGR-Buzones-Envio" -Type Security `
  -Members "sgr@b89.io"

New-ApplicationAccessPolicy `
  -AppId "EL-ID-DE-APLICACION-DE-B89" `
  -PolicyScopeGroupId "SGR-Buzones-Envio@b89.io" `
  -AccessRight RestrictAccess `
  -Description "El SGR solo puede enviar desde su propio buzón"

# Comprobar que la directiva aplica
Test-ApplicationAccessPolicy -Identity "gerencia@b89.io" `
  -AppId "EL-ID-DE-APLICACION-DE-B89"   # debe decir Denied
```

> Sustituye `EL-ID-DE-APLICACION-DE-B89` por el **ID de aplicación (cliente)** del
> registro que creaste en el inquilino de B89. Lo ves en Azure → Registros de
> aplicaciones → tu aplicación → Información general. Si las dos entidades envían
> desde buzones distintos, cada instalación lleva su propio registro y su propia
> directiva.

La directiva tarda hasta una hora en propagarse.

**3 · En el SGR.** Administración → Vigilancia → Servidor de correo:

- **Cómo se envía:** Microsoft 365 · Graph
- **Enviar desde:** el buzón del que salen los avisos. Tiene que ser un **buzón real** del
  inquilino, no un alias ni un grupo.
- **Probar conexión** y luego **Enviar prueba**.

La comprobación lee el permiso **del propio testigo**, no del portal:

```
✓ Autenticarse ante Microsoft     Testigo obtenido del inquilino
✗ Permiso Mail.Send               El testigo trae GroupMember.Read.All, User.Read.All,
                                  y falta Mail.Send. Agrégalo del tipo APLICACIÓN y pulsa
                                  «Conceder consentimiento del administrador».
```

Es la diferencia que el portal no muestra: los permisos pueden figurar en verde y el testigo
llegar sin ellos porque falta el consentimiento.

### Qué NO hace falta con Graph

| | |
|---|---|
| Servidor y puerto | No se usan |
| Contraseña de buzón | No hay ninguna que rotar ni que venza |
| SMTP AUTH habilitado | Irrelevante |
| Puerto 587 abierto | Solo hace falta HTTPS a `graph.microsoft.com`, que ya está abierto porque el directorio lo usa |
| La retirada de la autenticación básica de finales de 2026 | No le afecta |

---

## Parte 1 · El servidor de correo (SMTP)

Hay dos formas, y conviven. **Desde la pantalla** es lo normal; **desde el archivo** es para
entidades donde la configuración del servidor la administra otro equipo con su propio control
de cambios.

### Desde la pantalla (recomendado)

**Administración → Vigilancia → Servidor de correo.** Solo lo ve quien administra la
configuración del sistema.

Se pone el servidor, el puerto, desde qué dirección se envía, y —si el servidor lo pide— el
usuario y la contraseña. Los cambios surten efecto **sin reiniciar**.

> **Sobre la contraseña.** Se guarda **cifrada**, con una clave derivada de `SECRET_KEY`, que
> sigue viviendo en el archivo `.env`. Un respaldo de la base, por sí solo, no la entrega:
> hacen falta las dos cosas, y las dos cosas no suelen estar en el mismo sitio. Importa porque
> con esa contraseña se manda correo *como la entidad*, que es la mitad del trabajo de una
> campaña de suplantación contra sus propios empleados.
>
> No se muestra nunca, ni siquiera enmascarada: el largo ya sería información. Para cambiarla
> se escribe una nueva; dejar el campo vacío la conserva.
>
> **Consecuencia que hay que conocer:** si cambias `SECRET_KEY`, o restauras esta base en un
> servidor con otro `.env`, la contraseña deja de poder descifrarse y hay que escribirla otra
> vez. La pantalla lo detecta y lo dice.

### Desde el archivo `.env`

Cualquier valor escrito acá **manda sobre la pantalla**, y el campo correspondiente aparece
bloqueado explicando por qué.

```bash
SMTP_ENABLED=true
SMTP_HOST=smtp.office365.com
SMTP_PORT=587
SMTP_USER=svc-sgr@b89.io
SMTP_PASSWORD=la-contraseña-del-buzón
SMTP_FROM=riesgos@b89.io
SMTP_TLS=true
```

Después de guardar, **reinicia el sistema**. Para volver a administrar un valor desde la
pantalla, quita su línea del archivo y reinicia.

### Sobre `SMTP_USER` y `SMTP_FROM`

Tienen que ser el mismo buzón, o la cuenta de `SMTP_USER` necesita el permiso «Enviar como»
sobre la dirección de `SMTP_FROM`. Si no, Exchange rechaza el envío con un `5.7.60`.

Conviene un **buzón propio para el sistema** y no la cuenta de una persona: cuando esa persona
se vaya de la entidad y le desactiven la cuenta, los avisos dejarían de salir sin que nadie
relacione una cosa con la otra.

### Si usas Microsoft 365

Dos cosas que hay que saber, y ninguna es obvia:

**El buzón necesita SMTP AUTH habilitado.** Microsoft lo trae desactivado por defecto en muchos
inquilinos. Se activa en el Centro de administración de Microsoft 365 → Usuarios → el buzón →
Correo → Administrar aplicaciones de correo electrónico → marcar *SMTP autenticado*. Sin eso,
el error es `5.7.139 Authentication unsuccessful`.

**Esta vía tiene fecha de caducidad.** Microsoft retira la autenticación básica para SMTP AUTH:
queda **desactivada por defecto a finales de diciembre de 2026** para los inquilinos existentes
—el administrador podrá volver a habilitarla— y no estará disponible en inquilinos nuevos
creados después de esa fecha. La retirada definitiva se anunciará en la segunda mitad de 2027.

Como acabas de conectar Entra ID, la alternativa natural cuando llegue el momento es enviar por
Microsoft Graph con la misma aplicación que ya está registrada. Requiere el permiso
`Mail.Send`, y hay que pedirlo a propósito: no viene con los permisos de lectura del directorio.

### ¿Se puede usar un buzón compartido?

**Como cuenta que se autentica, no.** Un buzón compartido de Exchange Online no tiene
contraseña: su cuenta subyacente está deshabilitada a propósito. `SMTP_USER` y `SMTP_PASSWORD`
no tienen nada que poner.

Habilitar esa cuenta y ponerle contraseña **sí funciona técnicamente, pero incumple los
términos de licenciamiento de Microsoft**: cualquier inicio de sesión directo contra un buzón
compartido exige licenciarlo, y en ese momento deja de ser gratuito. No es un camino que
convenga dejar montado en una entidad supervisada, porque aparece en cualquier revisión de
cumplimiento de licencias.

**Como remitente visible, sí — y sin licenciar el buzón compartido.** Es lo que normalmente se
quiere de verdad:

```bash
SMTP_USER=svc-sgr@b89.io      # cuenta CON licencia. Es la que se autentica.
SMTP_FROM=riesgos@b89.io      # buzón compartido. Es lo que ve quien recibe.
```

Con dos condiciones:

1. `SMTP_USER` es una cuenta **con licencia de Exchange Online** y con SMTP AUTH habilitado.
2. Esa cuenta tiene el permiso **«Enviar como»** (*Send As*) sobre el buzón compartido. Se
   concede en el Centro de administración → Equipos y grupos → Buzones compartidos → el buzón →
   Permisos de «Enviar como».

Sin el punto 2, Exchange responde `5.7.60 ... Send As denied`.

Cuentas: **una licencia**, la del emisor. El buzón compartido sigue siendo gratuito, y tiene la
ventaja de que las respuestas caen ahí, donde las ve todo el área, en lugar de en el buzón de
una persona.

Conviene que `SMTP_USER` sea una **cuenta de servicio** y no la de alguien del equipo: cuando
esa persona se vaya de la entidad y le desactiven la cuenta, los avisos dejarían de salir sin
que nadie relacione una cosa con la otra.

### Sin ninguna licencia: envío directo

Exchange Online admite recibir correo **sin autenticación** de aplicaciones internas, contra el
servidor MX del dominio:

```bash
SMTP_ENABLED=true
SMTP_HOST=b89-com-pe.mail.protection.outlook.com   # tu MX real, en Dominios → tu dominio
SMTP_PORT=25
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=riesgos@b89.io
SMTP_TLS=true
```

No hace falta buzón, ni licencia, ni contraseña que rotar o que venza. Para el SGR encaja bien
porque **todos los destinatarios de los avisos son internos**.

Las condiciones, que no son menores:

- **Solo llega a buzones de la propia entidad.** Exchange rechaza los destinatarios externos.
- El servidor del SGR necesita **IP pública fija**, y esa IP tiene que estar en el registro SPF
  del dominio. Si no, los avisos acaban en correo no deseado.
- **Microsoft lo está cerrando.** Existe un ajuste de inquilino, `RejectDirectSend`, que lo
  bloquea entero; muchas entidades ya lo activaron porque se estaba usando para suplantar
  direcciones internas, y Microsoft anunció que lo rechazará por defecto en los inquilinos
  nuevos a partir de principios de 2026. Si el área de seguridad de B89 lo activa —y debería
  planteárselo—, los avisos del SGR dejarían de llegar.

Por eso: sirve para salir del paso, no para montarlo y olvidarse. Si el área de sistemas tiene
un **relé SMTP interno**, esa es la opción estable.

### Otras opciones

| Proveedor | `SMTP_HOST` | Puerto | Notas |
|---|---|---|---|
| Microsoft 365 | `smtp.office365.com` | 587 | TLS sí. Requiere SMTP AUTH en el buzón. |
| Google Workspace | `smtp.gmail.com` | 587 | TLS sí. Requiere contraseña de aplicación. |
| Relé interno | el del área de sistemas | 25 | A menudo sin autenticación ni TLS: `SMTP_TLS=false` y `SMTP_USER` vacío. |

Un relé interno suele ser lo más estable en una entidad: no vence, no depende de un buzón
personal y el área de sistemas ya lo administra.

---

## Parte 2 · Comprobar que funciona

**Administración → Vigilancia → Servidor de correo.** Hay dos botones y conviene usarlos en
este orden.

### 1 · Probar conexión

Comprueba servidor, cifrado y credenciales **sin enviar ningún mensaje**, y reporta cada paso
por separado:

```
✓ Conectar con el servidor        smtp.office365.com:587 respondió
✓ Cifrar la conexión (STARTTLS)   El servidor aceptó el cifrado
✗ Autenticarse                    Microsoft tiene desactivado el envío autenticado
                                  por SMTP en ese buzón. Se habilita en...
```

Existe porque «¿llegó el correo?» mezcla cuatro cosas que se arreglan en sitios distintos —DNS,
cortafuegos, cifrado, buzón— y cuando falla hay que deducir cuál. Acá el primer paso en rojo es
el que hay que arreglar.

Como no manda nada, se puede repetir mientras se ajusta la configuración sin llenar de pruebas
el buzón de nadie.

> **Si el botón se queda contando y no vuelve.** Ambas comprobaciones tienen plazo máximo: 25
> segundos en el servidor, 40 en el navegador. Pasado eso, aparece el error en pantalla. Si aun
> así el sistema entero deja de responder, **reinícialo**: puede haber quedado alguna
> comprobación anterior esperando a un servidor que nunca contesta.

### 2 · Enviar prueba

Manda un correo de verdad y devuelve el error exacto si falla. Vale la pena hacerlo ahora y no
descubrir dentro de tres semanas que nunca salió nada: el sistema guarda el fallo dentro de la
fila del aviso que no pudo entregar, y nadie mira ahí hasta que alguien echa algo en falta.

Errores frecuentes y lo que significan:

| Error | Qué revisar |
|---|---|
| `5.7.139 Authentication unsuccessful` | Usuario o contraseña; en Microsoft 365, que el buzón tenga SMTP AUTH habilitado. |
| `5.7.60 ... Send As denied` | `SMTP_USER` y `SMTP_FROM` no coinciden y falta el permiso «Enviar como» sobre el buzón compartido. |
| `550 5.7.68 Direct Send not allowed` | El inquilino tiene `RejectDirectSend` activado. Hay que usar una cuenta autenticada o un conector. |
| `timed out` | El cortafuegos bloquea el puerto de salida, o hay un proxy que no deja pasar SMTP. |
| `Name or service not known` | `SMTP_HOST` mal escrito. |

Que el servidor acepte el mensaje no garantiza que llegue a la bandeja. Revisa también el correo
no deseado la primera vez, y pide al área de sistemas que ponga el remitente en lista blanca.

---

## Parte 3 · Qué se avisa y a quién

**Administración → Vigilancia → Reglas de vigilancia.** Vienen once reglas ya definidas:

| Regla | Cuándo avisa |
|---|---|
| Plan de acción por vencer | Antes de la fecha comprometida |
| Plan de acción vencido | Pasada la fecha, sin cerrar |
| Permiso temporal por vencer | Antes de que termine el plazo del acceso |
| Permiso temporal vencido sin revocar | Terminó el plazo y nadie confirmó que se retiró |
| Indicador en umbral rojo | El KRI supera su umbral rojo |
| Indicador sin medición | No se midió en la periodicidad prevista |
| Riesgo con reevaluación atrasada | Pasó su fecha de próxima evaluación |
| Riesgo alto sin controles evaluados | No se puede calcular el residual |
| Control con evaluación atrasada | Pasó su fecha de próxima evaluación |
| Pérdida acumulada sobre el apetito | La pérdida del ejercicio supera lo aprobado |
| Evento sin análisis de causa raíz | Abierto hace más de 30 días sin causa registrada |

De cada una se ajusta:

- **Días de antelación** — cuántos días antes del vencimiento se emite.
- **Avisar al responsable** — manda el aviso a quien tenga asignado el riesgo, el plan o el
  indicador. Es lo habitual.
- **Destinatarios fijos** — una o varias direcciones, separadas por comas. Se usan cuando la
  regla no avisa al responsable, o cuando el responsable no tiene correo registrado. Sirven para
  lo que le compete a un área entera: «Pérdida acumulada sobre el apetito» le importa al Comité,
  no a una persona.
- **Regla activa** — apagarla deja de emitir, sin borrar su historial.

El disparador no se cambia: es la lógica que el sistema sabe evaluar. Una condición distinta
requiere una regla nueva en el código.

### El texto del aviso

Botón **Mensaje** en cada regla. El asunto y el cuerpo se redactan acá, con las variables que
esa regla ofrece —un plan tiene fecha de compromiso, un indicador tiene umbral, y por eso las
variables son distintas en cada una—.

```
Asunto: [{entidad}] Plan {codigo} vencido — requiere su acción

Mensaje: Estimado(a) {responsable}:

         El plan «{accion}» venció el {fecha}, con {dias} día(s) de atraso
         y {avance} % de avance.

         Le pedimos actualizar el avance en el SGR o solicitar la
         reprogramación con sustento antes del cierre de mes.

         Gestión de Riesgo Operacional · {entidad}
```

Las variables se insertan pulsándolas, y hay **vista previa con datos de ejemplo**: se ve cómo
queda el aviso sin esperar a que la condición se cumpla de verdad, que en algunas reglas son
meses.

Tres cosas que conviene saber:

- **Dejar los dos campos vacíos usa el texto de fábrica**, que se muestra en gris como
  referencia. Ese texto no se copia a la base a propósito: si se copiara, una mejora en la
  redacción no llegaría nunca a esta instalación, porque la base ya tendría su copia del texto
  viejo y nadie sabría que quedó congelada.
- **Una variable mal escrita se rechaza al guardar**, no al enviar. Descubrir un `{responsble}`
  al enviar significa que ya salió en el correo de una jefatura.
- Las reglas de permisos temporales tienen una variable `{nota}` con la advertencia que el
  sistema agrega según el caso —si nadie está designado para el retiro, si se escaló al jefe—.
  Conviene dejarla en la plantilla.

### Cada cuánto se revisa

Lo marca el `.env`:

```bash
SCHEDULER_ENABLED=true
SCHEDULER_INTERVAL_MIN=60
```

Con 60, el sistema revisa todas las reglas cada hora. Para forzar una revisión en el momento,
**Revisar ahora** en la misma pantalla.

---

## Una condición para que esto sirva

Las reglas que avisan al responsable necesitan que **las personas tengan correo registrado** en
su cuenta del SGR. Si no lo tienen, el aviso queda en la bandeja pero no sale por correo, en
silencio.

Las cuentas que llegan del directorio corporativo traen el correo de Entra ID automáticamente.
Las creadas a mano hay que revisarlas: **Administración → Usuarios**.
