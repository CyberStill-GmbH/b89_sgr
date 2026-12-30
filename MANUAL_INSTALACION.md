# Manual de instalación y operación

**Sistema de Gestión de Riesgos (SGR) — B89 Payments S.A.C.**
Gestión de Riesgo Operacional · ISO 31000:2018

Este manual está escrito para una persona que no programa. Cada paso indica exactamente
qué escribir y qué debería aparecer en pantalla. Si algo no coincide con lo descrito,
consulta la sección **Problemas frecuentes** antes de continuar.

---

## Llaves de seguridad (YubiKey y equivalentes)

El sistema admite llaves físicas WebAuthn/FIDO2 como segundo factor, además del código de seis
dígitos. Cada persona las registra desde su menú de cuenta → Llaves de seguridad.

**Hay que instalar la dependencia.** Reemplazar los archivos no basta: las llaves traen una
biblioteca nueva. En el servidor, `pip install -r requirements.txt` y reiniciar. Si no se hace,
la pantalla de llaves lo dice con el comando exacto en lugar de fallar sin explicación.

Esa biblioteca está anclada en `webauthn==2.8.0` y **no debe subirse a la 3.x** sin pensarlo:
la 3.0 exige `cryptography>=49`, y esta instalación ancla `cryptography==46.0.6`, que es la que
cifra las credenciales guardadas en base. Subir la biblioteca criptográfica de todo el sistema
para estrenar una versión de WebAuthn es el orden de prioridades equivocado; la 2.8.0 ofrece la
misma API.

**Exigen HTTPS.** No es una decisión del sistema: el navegador no ofrece la API sobre `http://`
salvo en `localhost`. Detrás del proxy inverso con certificado funcionan sin configurar nada
más, siempre que el proxy reenvíe `X-Forwarded-Proto` y `X-Forwarded-Host` —el sistema deduce
de ahí el dominio al que quedan atadas las credenciales—.

**Cada credencial vale sólo en el dominio donde se creó.** Eso es lo que protege del phishing,
y también significa que si cambias el dominio del sistema, las llaves registradas dejan de
servir y hay que volver a registrarlas. Decídelo antes de repartir llaves al equipo.

**Las dos entidades son dominios distintos**, así que una llave registrada en la instalación de
B89 Payments no sirve en la de B89 S.A. La misma llave física puede registrarse en las dos: son
credenciales independientes dentro del mismo dispositivo.

**Registra dos llaves por persona.** Con una sola, perderla deja a esa persona dependiendo de
un código de recuperación o de que un administrador le revoque el segundo factor.


## Actualizar a una versión nueva

El sistema **pone su propio esquema al día al arrancar**. Al levantar una versión nueva sobre
una base existente, añade las columnas y los índices que falten y traduce los datos de las
columnas nuevas en las filas que ya estaban. Es aditivo —nunca borra ni renombra— e
idempotente: arrancar mil veces da el mismo resultado que arrancar una vez.

Si el usuario de base de datos del sistema no tiene permiso `ALTER` —que es lo razonable en
producción—, el esquema se pone al día antes, a mano:

```bash
PYTHONPATH=. python scripts/aplicar_esquema.py            # qué falta, sin tocar nada
PYTHONPATH=. python scripts/aplicar_esquema.py --sql      # el SQL exacto, para pasárselo al DBA
PYTHONPATH=. python scripts/aplicar_esquema.py --aplicar  # ejecutarlo
```

**Respalda la base antes.** Todo es aditivo y reversible, pero un cambio de esquema sin
respaldo previo no se hace en una entidad supervisada.

Qué pasa si no se hace: `create_all` crea las tablas que faltan por completo, así que un módulo
nuevo aparece y parece funcionar, pero las columnas que se añadieron a tablas que ya existían
NO se crean. El sistema falla entonces en la primera consulta que las mencione, con un «no such
column» que no dice qué hacer.


## 1. Qué necesitas antes de empezar

| Requisito | Detalle |
|---|---|
| Sistema operativo | Windows 10 o 11, macOS o Linux |
| Python | Versión 3.11 o superior |
| Espacio en disco | 300 MB para el sistema, más lo que ocupen los documentos adjuntos |
| Navegador | Edge, Chrome o Firefox en versión reciente |
| Permisos | Poder instalar programas y crear carpetas en el equipo |

No se necesita conexión a internet para usar el sistema, ni servidor, ni base de datos
externa. Todo corre en el propio equipo.

### Comprobar si Python ya está instalado

Abre el **Símbolo del sistema** (pulsa la tecla Windows, escribe `cmd` y pulsa Entrar) y
escribe:

```
python --version
```

Si responde `Python 3.11.x` o superior, ya está listo. Si dice que no se reconoce el
comando, o muestra una versión menor a 3.11, instálalo desde <https://www.python.org>.

> **Importante al instalar Python en Windows:** en la primera pantalla del instalador,
> marca la casilla **Add python.exe to PATH** antes de pulsar «Install Now». Si no la
> marcas, el resto del manual no funcionará y habrá que reinstalar.

---

## 2. Colocar los archivos del sistema

Descomprime el archivo ZIP en una carpeta de trabajo. La ruta recomendada es:

```
C:\SGR\b89_sgr
```

> **Evita OneDrive.** No coloques la carpeta dentro de `OneDrive`, `Documentos` o
> `Escritorio` si tu equipo sincroniza esas carpetas con la nube. La base de datos del
> sistema es un archivo que se escribe constantemente, y la sincronización puede corromperlo
> o dejarlo bloqueado. Si la política de la entidad sincroniza tu carpeta de usuario, usa
> una ruta como `C:\SGR` que quede fuera de la sincronización.

Al terminar deberías ver, dentro de `C:\SGR\b89_sgr`, los archivos `run.py`,
`requirements.txt`, `README.md` y las carpetas `app`, `scripts` y `datos`.

---

## 3. Preparar el entorno

Todos los comandos de esta sección se escriben en el Símbolo del sistema, uno por uno,
pulsando Entrar después de cada uno.

**Paso 1 — Entrar a la carpeta del sistema**

```
cd C:\SGR\b89_sgr
```

**Paso 2 — Crear el entorno aislado**

```
python -m venv .venv
```

Tarda entre diez y treinta segundos y no muestra ningún mensaje. Esto crea una copia
privada de Python para el sistema, de modo que no interfiera con otros programas del equipo.

**Paso 3 — Activar el entorno**

```
.venv\Scripts\activate
```

Sabrás que funcionó porque la línea del Símbolo del sistema pasa a empezar con `(.venv)`.

> En macOS o Linux, este comando es `source .venv/bin/activate`.

**Paso 4 — Instalar los componentes**

```
pip install -r requirements.txt
```

Descarga e instala unas quince bibliotecas. Tarda entre uno y tres minutos según la
conexión. Al terminar debe decir `Successfully installed` seguido de una lista.

Si tu equipo está detrás de un proxy corporativo y este paso falla, ve a la sección
**Instalación sin conexión a internet**.

---

## 4. Configurar el sistema

**Paso 1 — Crear el archivo de configuración**

```
copy .env.example .env
```

> En macOS o Linux: `cp .env.example .env`

**Paso 2 — Editarlo**

```
notepad .env
```

Se abre el Bloc de notas. **Debes cambiar dos valores obligatoriamente:**

```
SECRET_KEY=cambia-esto-por-una-cadena-larga-y-aleatoria
ADMIN_CLAVE=B89.Sgr2026*
```

- **`SECRET_KEY`**: escribe una cadena larga y sin sentido, de al menos 40 caracteres.
  Mezcla letras, números y símbolos.

  Es la **pimienta** del hash de contraseñas: se mezcla con cada contraseña antes de
  guardarla, de modo que si alguien se lleva una copia del archivo `datos\sgr.db` no puede
  intentar contraseñas sin conocer esta clave.

  > **Dos advertencias.** Cámbiala **antes** de registrar usuarios: si la cambias después,
  > todas las contraseñas dejarán de funcionar y habrá que restablecerlas. Y guárdala junto
  > con los respaldos: sin ella, un respaldo de la base de datos no sirve para volver a
  > entrar.

- **`ADMIN_CLAVE`**: la contraseña con la que entrarás la primera vez. El sistema te
  obligará a cambiarla en el primer ingreso, así que su valor es temporal, pero conviene
  que no sea trivial.

Guarda con **Ctrl+S** y cierra el Bloc de notas.

### Otros valores que puedes ajustar

| Valor | Para qué sirve | Por defecto |
|---|---|---|
| `MAX_UPLOAD_MB` | Tamaño máximo de cada documento adjunto | `20` |
| `SCHEDULER_ENABLED` | Vigilancia automática de vencimientos | `true` |
| `SCHEDULER_INTERVAL_MIN` | Cada cuántos minutos revisa los vencimientos | `60` |
| `SMTP_ENABLED` | Enviar los avisos también por correo | `false` |
| `COOKIE_SECURE` | Ponlo en `true` solo detrás de HTTPS | `false` |
| `DOCS_HABILITADAS` | Documentación de la API en `/docs`. Apágala en un servidor de red | `true` |
| `LOGIN_MAX_POR_IP` | Intentos fallidos por origen antes de frenar | `30` |
| `MAX_INTENTOS_FALLIDOS` | Intentos fallidos de una cuenta antes de bloquearla | `3` |
| `BLOQUEO_MINUTOS` | Cuánto dura ese bloqueo | `15` |
| `INACTIVIDAD_MINUTOS` | Minutos sin actividad antes de cerrar la sesión. `0` lo desactiva | `5` |

> **Los cinco parámetros de acceso se ajustan desde el sistema, no acá.** Ve a
> **Administración → Parámetros → grupo «acceso»**: `inactividad_minutos`,
> `max_intentos_fallidos`, `bloqueo_minutos`, `sesion_maxima_minutos` y `login_max_por_origen`.
> El cambio surte efecto en la operación siguiente, **sin reiniciar el sistema**.
>
> Lo que pongas en el `.env` es solo el valor de partida la primera vez que arranca. Cambiarlo
> ahí en una instalación que ya funciona no tiene efecto: la base conserva el valor con que se
> sembró.
| `ZONA_HORARIA` | Zona en que se muestran las horas. Se guarda en UTC | `America/Lima` |
| `PROXY_CONFIABLE` | Ponlo en `true` solo si hay un proxy inverso delante | `false` |
| `SQL_ECHO` | Vuelca las consultas al registro. Nunca con datos reales | `false` |
| `HOST` | Dirección en la que escucha el sistema | `127.0.0.1` |
| `PORT` | Puerto | `8000` |

Deja `SMTP_ENABLED=false` mientras no tengas los datos del servidor de correo de la
entidad. Los avisos funcionarán igual: quedan en la bandeja del sistema, que es donde se
consultan.

---

## 5. Primer arranque

Con el entorno activado y dentro de la carpeta, escribe:

```
python run.py
```

Deberías ver algo parecido a esto:

```
Siembra inicial: 6 rol(es), 27 parámetro(s), 8 regla(s) de vigilancia.
Se creó la cuenta administradora inicial «admin». Cambia su contraseña en el primer ingreso.
Vigilancia periódica activa, cada 60 minuto(s).
SGR — Sistema de Gestión de Riesgos v1.0.0 — B89 Payments S.A.C.
Interfaz   http://127.0.0.1:8000
API docs   http://127.0.0.1:8000/docs
```

**Deja esa ventana abierta.** Es el sistema en ejecución: si la cierras, el sistema se
detiene. Puedes minimizarla.

Abre el navegador y entra a:

```
http://127.0.0.1:8000
```

Verás la pantalla de ingreso. Usa el usuario `admin` y la contraseña que pusiste en
`ADMIN_CLAVE`. El sistema te pedirá de inmediato definir una contraseña propia: debe tener
al menos 10 caracteres, con mayúscula, minúscula, número y símbolo, y no puede contener el
nombre de la entidad ni palabras comunes.

> **No es opcional ni se puede saltar.** Mientras la contraseña esté pendiente de cambio, el
> sistema rechaza **cualquier** operación, también desde fuera de la interfaz: solo admite
> cambiarla, consultar tu sesión y cerrarla. La contraseña de instalación no sirve para
> trabajar.

---

## 6. Verificar que todo quedó bien

Con el sistema detenido (pulsa **Ctrl+C** en la ventana de comandos) y el entorno activado,
ejecuta las pruebas:

```
python scripts\verificar.py
```

> En macOS o Linux: `python scripts/verificar.py`

Tarda unos veinte segundos y debe terminar así:

```
  RESULTADO: las 981 verificaciones pasaron, en 134 segundos.
```

Son 981 comprobaciones que recorren el cálculo metodológico, los permisos, el encadenamiento
entre riesgo, control y plan, la validación de datos, los cuatro mapas de calor, la
generación de reportes y el manejo de documentos.

Si alguna falla, **no uses el sistema con información real** y avisa antes de continuar. El
resultado indica qué conjunto falló y en qué verificación.

Al terminar, la base queda cargada con los datos de demostración. Para empezar de cero, ve a
la sección **Empezar de cero** más abajo.

---

## 7. Ver el sistema con datos de ejemplo

Para conocer el sistema antes de cargar información real:

```
python scripts\ejemplo.py
```

Carga **un riesgo de cada tipo** con toda su cadena: control evaluado, plan de acción,
evento de pérdida, indicador con cuatro meses de mediciones y un documento adjunto. Son
riesgos verosímiles para una financiera, no ejemplos genéricos, así que sirven para entender
cómo se redacta un riesgo y no solo dónde va cada campo. Al terminar te indica qué mirar en
cada pantalla.

Si prefieres una matriz más amplia:

```
python scripts\demostracion.py
```

Carga cuatro riesgos con controles evaluados, planes en distintos estados, eventos de
pérdida, indicadores con cinco meses de historia y un documento adjunto. Así todas las
pantallas tienen contenido y se entiende cómo se ven llenas.

> **Ejecútalo solo antes de registrar información real.** Escribe en la misma base de
> datos, y sus registros quedarían mezclados con los verdaderos.

### Empezar de cero

Cuando quieras borrar los datos de ejemplo y arrancar limpio, con el sistema detenido:

```
del datos\sgr.db
rmdir /s /q datos\evidencias
```

Al volver a ejecutar `python run.py`, el sistema crea la base vacía y vuelve a sembrar los
roles, parámetros y reglas.

---

## 8. Uso diario

Para no escribir los comandos cada vez, crea un acceso directo.

Abre el Bloc de notas, pega esto:

```
@echo off
cd /d C:\SGR\b89_sgr
call .venv\Scripts\activate
start "" http://127.0.0.1:8000
python run.py
pause
```

Guárdalo como `Iniciar SGR.bat` **dentro de la carpeta** `C:\SGR\b89_sgr`. En el Bloc de
notas, en el campo «Tipo», elige **Todos los archivos** antes de guardar; si no, quedará
como `Iniciar SGR.bat.txt` y no funcionará.

Desde entonces, para trabajar solo tienes que hacer doble clic en ese archivo: abre el
navegador y arranca el sistema. Para terminar la jornada, cierra la ventana negra.

---

## 9. Qué hace cada sección

| Sección | Para qué sirve |
|---|---|
| **Tablero** | Perfil de riesgo, mapa de calor con conmutador inherente/residual y las cuatro cifras que exigen atención |
| **Agenda** | Todo lo vencido y lo que vence pronto, reunido en una pantalla |
| **Riesgos** | Matriz con filtros; cada riesgo tiene una ficha con siete pestañas |
| **Controles** | Mapa de diseño frente a ejecución, e inventario con la evaluación de nueve variables |
| **Planes de acción** | Mapa de apremio, avances, reprogramaciones y cierre validado |
| **Eventos de pérdida** | Base de eventos con la agregación que pide el reporte regulatorio |
| **Indicadores** | Mapa de semáforo frente a tendencia, umbrales y serie histórica |
| **Reportes** | Descargas en Excel y CSV, e informe para el Comité de Riesgos |
| **Auditoría** | Cambios registrados, actividad de cada usuario e intentos de acceso |
| **Administración** | Catálogos, usuarios, roles, importación, apariencia, apetito de pérdida, calibración, escalas, parámetros, evidencia y vigilancia |

Cada usuario ve solo las secciones que su perfil permite, y los botones aparecen según su
permiso: un perfil de Consulta ve la matriz completa sin ningún botón que la modifique.

---

## 9 bis. El orden en que se registra la información

El sistema impone una jerarquía, y conviene conocerla porque determina el orden de trabajo:

```
Riesgo  R-OPE-001
  └── Control  C-OPE-001.1        el control mitiga el riesgo
        └── Plan  PA-001         el plan corrige la debilidad del control
```

**Primero el riesgo.** Sin un riesgo en la matriz no se puede registrar un control, porque
todo control mitiga un riesgo concreto y su código se deriva de él.

**Después el control**, indicando a qué riesgo pertenece. Puedes hacerlo desde la pantalla
de Controles —el formulario te pide el riesgo— o desde la ficha del riesgo.

**Al final el plan**, indicando qué control corrige. El riesgo se deriva solo, así que no
hace falta indicarlo. Puedes registrarlo desde la pantalla de Planes eligiendo el control,
desde el botón **Plan** en la fila de cada control, o desde la ficha del riesgo.

**Una excepción:** si el plan consiste en *crear un control que todavía no existe*, elige en
la lista la opción del riesgo, que aparece al final con la nota «crear un control nuevo». En
los listados ese plan se distingue con la etiqueta «control nuevo».

Si intentas registrar un control sin haber creado ningún riesgo, el sistema te lo dice y te
ofrece ir a la pantalla de Riesgos.

---

## 10. Las cuatro decisiones que debe tomar el Comité

Hay cuatro cuestiones que el sistema **no resuelve por la entidad**, porque son política de
riesgo. Están en **Administración → Calibración**, y la pantalla muestra el efecto exacto
sobre cada riesgo antes de aplicar cualquier cambio.

**Primera: cómo leer la escala de criticidad.** Los umbrales 10 / 20 / 80 admiten dos
lecturas. Con la escala «por factores» el score es el producto de los factores de la escala y
llega hasta 832, lo que produce una matriz severa. Con la escala «normalizada» el score es
el producto de los niveles y llega hasta 25, con lo que esos umbrales deben bajarse.

**Segunda: cómo se combinan varios controles sobre un riesgo.** «Defensa en profundidad»
—el valor de fábrica— compone el efecto de cada control, así que uno débil siempre aporta algo
y nunca perjudica. «Promedio» hace la media de las solideces, y tiene una consecuencia
perversa: documentar honestamente un control débil **empeora** el riesgo residual.

**Tercera: si el tipo de control determina sobre qué actúa.** Con la regla activa, un control
preventivo reduce la probabilidad y uno detectivo o correctivo reduce el impacto. Es la
clasificación de COSO, y corrige una distorsión: un arqueo de caja no impide el faltante, solo
lo descubre.

**Cuarta: cuánto puede mitigar un control.** Con el valor de fábrica, 0.5, un control
impecable solo reduce el riesgo a la mitad: un inherente de 240 queda en 120, que sigue
siendo «Muy alto». Eso significa que casi ningún riesgo alto podrá alcanzar un residual
aceptable. Con 1.0, un control perfecto lleva el residual a cero.

En los cuatro casos puedes **simular** cuántos riesgos cambiarían de clasificación sin
modificar nada, y aplicar el cambio cuando el Comité lo resuelva. Cada aplicación queda
registrada con el nombre de quien la hizo.

---

## 10 bis. El apetito de pérdida del ejercicio

El Comité aprueba cada año cuánta pérdida operacional acumulada está dispuesta a asumir la
entidad, como un **porcentaje del patrimonio efectivo al cierre del año**. Se registra en
**Administración → Apetito de pérdida**.

Hay que declarar cuatro cosas: el ejercicio, el monto base (el patrimonio efectivo), el
porcentaje de apetito y el de tolerancia. Los montos en soles **no se escriben**: el sistema
los calcula y los muestra mientras escribes, para que veas la cifra exacta que se está
aprobando. Conviene registrar también quién lo aprobó y el número del acta.

**Se declara uno por año, y los anteriores se conservan.** No es un valor que se sobrescriba:
la pérdida de un ejercicio se compara contra el apetito de ese ejercicio. Cuando llegue el
cierre y el Comité apruebe el patrimonio efectivo nuevo, usa «Declarar otro ejercicio»; el
formulario te propone los porcentajes del año anterior, porque normalmente lo único que
cambia es la base.

Si el patrimonio efectivo se rectifica tras la auditoría, usa «Corregir» sobre ese ejercicio
y los límites se recalculan solos. Todo cambio queda en la pista de auditoría con los valores
anteriores.

El tablero muestra qué porcentaje del apetito ya está consumido, y el sistema avisa cuando la
pérdida acumulada cruza el apetito o la tolerancia.

> **Ojo con no confundir dos cosas distintas.** El «apetito por score» de la pestaña de
> Calibración clasifica *cada riesgo* de la matriz y rara vez cambia. El «apetito de pérdida»
> de esta pestaña es el límite *del conjunto* en soles, y se actualiza cada año.

---

## 10 ter. Crear tus propios perfiles de acceso

En **Administración → Roles y accesos** puedes definir los perfiles que necesites. Un rol se
arma **pantalla por pantalla**: para cada una eliges entre tres opciones.

| Opción | Qué significa |
|---|---|
| Sin acceso | El usuario no ve la pantalla; tampoco aparece en su menú |
| Solo lectura | Puede consultar, sin ningún botón que modifique |
| Lectura y escritura | Puede consultar y modificar |

Mientras eliges, el formulario te muestra al pie un resumen en palabras —«Puede modificar:
Eventos de pérdida. Solo consulta: Riesgos, Controles»— para que revises el alcance antes de
guardar.

**Los roles base sí se pueden editar**, con dos excepciones que verás marcadas como «no
editable»:

- **El rol que administra usuarios y roles.** Está protegido a propósito: si le quitaras ese
  permiso, nadie podría devolvérselo y la única salida sería borrar la base de datos.
- **Los roles que tú mismo tienes.** Si pudieras editar tu propio perfil, podrías ampliarte los
  permisos y el registro mostraría una operación autorizada. Para cambiar el tuyo, pídeselo a
  otro administrador.

Cualquier rol se puede **duplicar**, incluidos esos dos: se crea una copia con el mismo alcance
que sí puedes ajustar, y el original queda intacto.

Después asignas el rol al crear o editar el usuario, en la pestaña de Usuarios.

---

## 10 quáter. Quién hizo qué: el registro de actividad

En **Auditoría** hay tres pestañas, y conviene saber para qué sirve cada una:

| Pestaña | Qué muestra |
|---|---|
| Cambios registrados | Qué se modificó, por quién, y de qué valor a qué valor |
| **Actividad de los usuarios** | Todo lo que hizo cada persona, incluidas las consultas y las descargas |
| Intentos de acceso | Ingresos concedidos y rechazados |

La pestaña de actividad es la que pediste para control: registra también lo que alguien solo
**miró**. Eso importa porque una fuga de información no aparece en los cambios registrados:
quien descarga el inventario completo de controles no modificó nada, pero sí se lo llevó.

Puedes filtrar por usuario, por tipo de operación o ver solo los **accesos denegados**. Al
pulsar el nombre de un usuario se abre su revisión completa: qué hizo en los últimos treinta
días, desde qué direcciones y **a qué horas**, que es lo que permite notar actividad fuera
del horario habitual.

El registro se conserva un año por defecto, ajustable con `RETENCION_ACTIVIDAD_DIAS` en el
`.env`, y se depura solo. No guarda el contenido de lo que se envía, únicamente la operación,
los filtros usados y el resultado.

---

## 10 quinquies. Cargar información desde Excel

En **Administración → Importar** puedes descargar plantillas, llenarlas y subirlas. Es la vía
para pasar al sistema una matriz que ya tengas en hojas de cálculo.

### El orden importa

Las plantillas se cargan en este orden, porque cada una hace referencia a códigos que definen
las anteriores:

```
1. Áreas   →  2. Procesos  →  3. Riesgos  →  4. Controles  →  5. Planes
                                         →  6. Eventos
                                         →  7. Indicadores →  8. Mediciones
```

Si prefieres una sola descarga, usa **«Descargar las ocho plantillas»**: es un libro con una
hoja por plantilla, en ese orden.

### Cómo se llena

Cada plantilla trae tres hojas:

| Hoja | Para qué |
|---|---|
| La del nombre de la plantilla | Donde escribes los datos, una fila por registro |
| **Instrucciones** | Qué se espera en cada columna, con las reglas metodológicas |
| **Valores admitidos** | Las opciones exactas y los códigos que ya existen en el sistema |

Las columnas obligatorias tienen el encabezado en **amarillo**. La primera fila viene con un
ejemplo en gris: puedes borrarla o dejarla, porque el sistema la reconoce y la ignora.

**No escribas los códigos de riesgos, controles, planes ni indicadores**: los genera el
sistema. Las columnas de código que sí debes llenar son las que apuntan a otro registro, como
«Código del riesgo» en la plantilla de controles.

Tampoco escribas los valores calculados —score, criticidad, solidez, pérdida neta, semáforo—:
el sistema los deriva con la metodología vigente.

### Revisar antes de cargar

Al subir el archivo, primero pulsa **«Revisar el archivo»**. El sistema lee todo y te muestra,
fila por fila, qué está mal y en qué columna. **No carga nada en este paso.**

El botón **«Confirmar la carga»** se habilita solo cuando no queda ningún error. Y si algo
falla al cargar, se deshace todo: no queda media matriz cargada sin saber qué entró.

> Si el archivo tiene una fila mala entre cincuenta buenas, **no se carga ninguna**. Corrige
> esa fila y vuelve a subirlo. Es a propósito: una carga a medias es más difícil de arreglar
> que empezar de nuevo.

### Límites

Hasta 2 000 filas por archivo. Si tienes más, divídelo por partes. La importación **crea
registros nuevos, no actualiza los existentes**: si un código ya está en el sistema, esa fila
se informa como error en lugar de duplicarlo.

---

## 10 sexies. El reporte gerencial en Word

En **Reportes** hay un generador de documentos de Word con **texto explicativo**, no solo
cuadros. Está pensado para que lo revises, lo completes con el contexto que el sistema no
conoce, y le des la forma final antes de presentarlo.

**Eliges qué incluir.** Hay diez secciones con casilla propia, más atajos para lo habitual:
*Solo indicadores*, *Solo controles*, *Solo planes*, *Solo eventos*, *Para el Comité* o
*Todo*. Así el mismo generador te da un reporte de un tema o uno integral.

**Eliges el periodo.** Cinco secciones reportan lo que ocurrió dentro de él —eventos, avances
de planes, mediciones, revisiones—. Las otras describen el estado al cierre del periodo,
porque un riesgo o un control no «ocurren» dentro de un mes.

**El texto se escribe con tus cifras.** Si no hay planes vencidos, el párrafo lo dice; si hay
un riesgo sobre la tolerancia, lo nombra por su código; si un indicador va en verde pero
bajando, lo presenta como alerta temprana con su recorrido de valores.

El documento sale con el membrete de la entidad y la tipografía Satoshi, y los
encabezados usan estilos de Word, así que puedes insertar una tabla de contenido y funcionará.

> Cada documento indica al final con qué calibración metodológica se emitió. Consérvalo: un
> reporte obtenido con otra calibración no es comparable con ese sin advertirlo.

---

## 10 septies. Personalizar la apariencia

En **Administración → Apariencia** puedes cambiar los colores, la tipografía, el logotipo y
los textos del membrete.

> **Nada cambia hasta que tú lo cambies.** Esta pantalla no reescribe la apariencia del
> sistema: solo añade encima los valores que modifiques. Lo que dejes marcado como «de
> fábrica» conserva exactamente el aspecto actual.

**Los cambios se ven de inmediato** en esa misma pantalla, sobre los botones y las tarjetas
reales, no en una maqueta. Si sales sin guardar, se descartan.

### Qué se puede cambiar

| | Qué gobierna |
|---|---|
| Color de acento | Botones principales, sección activa del menú, pestaña activa, foco |
| Color del membrete y del texto | La franja superior y el color del texto principal |
| Fondo del menú lateral | La franja vertical con las secciones |
| Fondo de las pantallas | El lienzo sobre el que se apoyan las tarjetas |
| Tipografías | Texto, rótulos y cifras, por separado |
| Logotipo | Se muestra en el membrete, reemplazando la sigla |
| Textos del membrete | La sigla y el sufijo |

Las tipografías se eligen entre las ya instaladas en Windows y macOS: el sistema debe
funcionar sin conexión, así que no se descargan familias.

### Dos avisos que la pantalla te da

**Contraste.** Si eliges un acento claro con texto claro, los botones dejan de leerse. La
pantalla lo mide y te lo advierte con la cifra, pero no te lo bloquea: la identidad la decides
tú.

**Los colores de criticidad.** El verde, el ámbar y el rojo comunican significado, no estilo:
son el lenguaje con que se leen la criticidad y los semáforos, dentro y fuera del sistema.
Están en una sección aparte con su advertencia. En una sesión de Comité, un «Muy alto» en color
frío no transmite lo mismo.

### Restablecer

**«Volver a la apariencia de fábrica»** borra la personalización, no la reescribe: el sistema
vuelve a leer los valores de su hoja de estilos. Eso significa que no queda una copia que
pueda quedar desalineada, y que restablecer funciona siempre.

---

## 10 octies. Retirar un riesgo, un control, un plan o un indicador

Hay **dos formas** y conviene no confundirlas.

### Desestimar — la que usarás casi siempre

Es para una decisión de gestión: el riesgo dejó de ser pertinente, el control se retiró, el
plan se descartó. El botón **«Desestimar»** está en la ficha del riesgo y en las pantallas de
Controles, Planes, Eventos e Indicadores.

Pide cuatro cosas: **el motivo** (al menos veinte caracteres), **quién lo aprobó** —el Comité de
Riesgos—, **la fecha de la aprobación** y, si la tienes, **la referencia del acta**.

El registro **no se borra**: queda marcado como inactivo, con ese sustento, y sigue apareciendo
en el histórico y en la auditoría. Si la autoridad pregunta qué pasó con un plan, hay una
respuesta.

Se puede **devolver a la gestión** más adelante, y la constancia anterior se conserva: el
histórico muestra que se apartó y que se retomó.

> **Al desestimar un control, el riesgo residual sube de inmediato.** Es correcto: si el control
> ya no está en pie, no puede seguir contando como mitigación.

Cualquier perfil con permiso de escritura en ese módulo puede desestimar. Un Gestor de Riesgos
sí; un perfil de solo consulta, no.

### Eliminar — solo para un error de tecleo

Es para cuando registraste algo por equivocación y el código quedó consumido. **Solo el
administrador puede hacerlo**, y el registro **desaparece**: su código vuelve a estar
disponible para el siguiente que registres.

Si el registro ya tiene algo encima —un riesgo con controles, un control ya evaluado, un
indicador con mediciones— **el sistema no lo elimina** y te dice qué lo impide. En ese caso lo
que corresponde es desestimarlo.

> Aunque la fila desaparezca, **queda constancia en la auditoría** de qué se eliminó, qué decía
> y quién lo quitó.

### Cuál usar

| Situación | Operación |
|---|---|
| Registré el mismo riesgo dos veces | **Eliminar** el duplicado |
| Escribí el nombre mal y ya lo aprobé | **Modificar**, no retirar |
| El proceso se discontinuó y el riesgo ya no aplica | **Desestimar** |
| El control se dejó de ejecutar | **Desestimar** |
| El plan se descartó en Comité | **Desestimar** |
| Un evento resultó ser un duplicado | **Desestimar** (queda como «Descartado») |

---

## 11. Documentos adjuntos

Se pueden adjuntar documentos a los controles, planes, eventos, riesgos, revisiones e
indicadores: el acta de arqueo que prueba que el control se ejecutó, el acta que respalda el
cierre de un plan, el informe de un evento.

- El límite es de **20 MB por archivo**, ajustable con `MAX_UPLOAD_MB` en el `.env`.
- Se admiten PDF, imágenes, documentos de Office, CSV, TXT, correos, ZIP, XML y firmas.
- Cada archivo lleva una **huella SHA-256** calculada al guardarlo. El botón *Verificar* la
  recalcula y compara: así se puede demostrar ante una auditoría que el documento no se
  alteró desde que se adjuntó.
- En **Administración → Evidencia documental** se ve dónde falta respaldo: controles
  evaluados sin ningún adjunto, planes cerrados sin acta y eventos cerrados sin sustento.

---

## 12. Respaldo

**Hay que respaldar dos cosas, no una.** Los documentos adjuntos no están dentro de la base
de datos:

```
datos\sgr.db          la base de datos con toda la información
datos\evidencias\     los documentos adjuntos
datos\apariencia\     el logotipo que hayas cargado
```

Copiar solo la base deja los registros de evidencia apuntando a archivos que no existen. El
sistema lo detectará al intentar descargarlos, pero los documentos no se podrán recuperar.

**Cómo hacerlo:** detén el sistema (Ctrl+C en la ventana de comandos) y copia la carpeta
`datos` completa a una unidad externa o a la carpeta de respaldos de la entidad, con la
fecha en el nombre:

```
xcopy /E /I datos "R:\Respaldos\SGR\datos_2026-07-25"
```

Hazlo al menos una vez por semana, y siempre antes de cargar información masiva o de
cambiar la calibración metodológica.

**Para restaurar:** detén el sistema, borra la carpeta `datos` actual y copia en su lugar la
del respaldo.

---

## 13. Problemas frecuentes

**«python no se reconoce como un comando interno o externo»**
Python no está instalado, o no se marcó «Add python.exe to PATH» al instalarlo. Reinstala
Python marcando esa casilla.

**«No se puede activar el entorno» o «la ejecución de scripts está deshabilitada»**
Ocurre en PowerShell. Usa el Símbolo del sistema (`cmd`) en lugar de PowerShell, que es lo
que asume este manual.

**El navegador dice «No se puede acceder a este sitio»**
La ventana de comandos se cerró o el sistema se detuvo. Vuelve a ejecutar `python run.py` y
revisa que no haya mensajes de error en rojo.

**«Address already in use» o «el puerto está en uso»**
Ya hay una copia del sistema en ejecución, o otro programa ocupa el puerto 8000. Cierra la
otra ventana, o cambia `PORT=8001` en el `.env`.

**Olvidé la contraseña del administrador**
Detén el sistema, borra `datos\sgr.db` y vuelve a arrancar. Se creará de nuevo la cuenta
`admin` con la clave del `.env`. **Esto borra toda la información**, así que hazlo solo si
todavía no cargaste datos reales. Si ya hay información, contacta a quien administre el
sistema para que restablezca la contraseña desde Administración → Usuarios.

**La cuenta quedó bloqueada**
Tras cinco intentos fallidos la cuenta se bloquea quince minutos. Espera, o pide a un
administrador que la desbloquee desde Administración → Usuarios.

**Un adjunto no se descarga y dice que el archivo ya no está**
Se restauró la base de datos sin la carpeta `datos\evidencias`. Restaura también esa
carpeta desde el respaldo, o vuelve a adjuntar el documento.

**Los reportes de Excel abren con las cifras del resumen vacías**
Excel debe recalcular al abrir el libro. Si no lo hace, pulsa **Ctrl+Alt+F9**. El resumen
está hecho con fórmulas a propósito, para que siga siendo correcto si alguien filtra o
corrige una fila.

**El CSV abre todo en una sola columna**
El archivo usa punto y coma como separador, que es lo que espera Excel en configuración
regional peruana. Si tu Excel está configurado en inglés, usa Datos → Texto en columnas y
elige punto y coma.

---

## 14. Instalación sin conexión a internet

Si el proxy corporativo bloquea `pip`, prepara los archivos en un equipo con internet y
tráelos en una memoria USB.

**En el equipo con internet**, dentro de la carpeta del sistema:

```
pip download -r requirements.txt -d paquetes
```

Copia la carpeta `paquetes` completa a la memoria USB y de ahí a la carpeta del sistema en
el equipo de destino.

**En el equipo sin internet**, con el entorno activado:

```
pip install --no-index --find-links=paquetes -r requirements.txt
```

Si el proxy sí permite `pip` pero requiere autenticación, prueba:

```
pip install --proxy http://usuario:clave@servidor-proxy:puerto -r requirements.txt
```

---

## 15. Si más adelante lo usan varias personas

El sistema está configurado para un solo equipo. Para que varias personas lo usen desde la
red de la entidad hacen falta tres cambios, y conviene que los haga el área de TI:

1. Cambiar `HOST=0.0.0.0` en el `.env`, para que acepte conexiones de otros equipos.
2. Migrar de SQLite a PostgreSQL. La variable `DATABASE_URL` ya lo admite; SQLite no está
   pensado para varios usuarios escribiendo a la vez.
3. Poner el sistema detrás de un proxy inverso con HTTPS. Sin cifrado, las contraseñas
   viajarían en claro por la red interna.

Mientras eso no ocurra, mantén el sistema en un solo equipo y respalda con regularidad.

---

## 16. Referencia rápida

| Para... | Escribe |
|---|---|
| Entrar a la carpeta | `cd C:\SGR\b89_sgr` |
| Activar el entorno | `.venv\Scripts\activate` |
| Arrancar el sistema | `python run.py` |
| Detener el sistema | `Ctrl+C` en la ventana de comandos |
| Abrir la interfaz | `http://127.0.0.1:8000` |
| Ver la documentación técnica de la API | `http://127.0.0.1:8000/docs` |
| Ver la paleta de marca | `http://127.0.0.1:8000/muestra-paleta.html` |
| Descargar las plantillas de carga | Administración → Importar |
| Verificar la instalación | `python scripts\verificar.py` |
| Cargar datos de ejemplo | `python scripts\demostracion.py` |
| Respaldar | Copiar la carpeta `datos` completa |
| Empezar de cero | Borrar `datos\sgr.db` y `datos\evidencias` |

**Usuario inicial:** `admin`, con la contraseña que pusiste en `ADMIN_CLAVE`.

## ¿Y las cuentas de la gente?

Se pueden crear a mano, una por una, desde **Administración → Usuarios**. Es lo que conviene
para pocas personas, para un auditor externo o para un contratista que no está en el directorio
de la entidad.

Si la entidad usa **Microsoft 365 / Entra ID**, el sistema puede traer las cuentas de un grupo
concreto del directorio, en lugar de crearlas a mano. Los pasos están en **`MANUAL_AZURE.md`**.

Dos cosas que conviene saber de antemano:

- Solo entran las personas del **grupo que se indique**, no todo el inquilino de la entidad.
- La cuenta `admin` **sigue entrando con su contraseña pase lo que pase**, y se pueden seguir
  creando cuentas locales con normalidad. Conectar el directorio no quita ninguna de las dos
  cosas.

La documentación técnica completa está en `README.md`, dentro de la misma carpeta.
