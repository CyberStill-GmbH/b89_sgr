# Manual de instalación y operación en Mac

**Sistema de Gestión de Riesgos (SGR) — B89 Payments S.A.C.**

Este manual está escrito para una persona que no programa. Cada paso indica exactamente qué
escribir y qué debería aparecer en pantalla. Si algo no aparece como se describe, la sección
**Cuando algo no funciona** al final explica los casos más comunes.

Sirve tanto para Mac con procesador **Apple** (M1, M2, M3, M4) como con procesador **Intel**.
Donde haya diferencia, se indica.

---

## Antes de empezar: dos aclaraciones

**No hace falta saber programar.** Vas a escribir unas cuantas líneas en una ventana de texto
llamada Terminal. Es como dar instrucciones por escrito en lugar de hacer clic.

**El sistema se instala en tu Mac, no en internet.** Solo funciona mientras el programa está
encendido, y solo desde esa computadora. Nadie más puede entrar, ni desde la red de la
oficina, salvo que se configure a propósito.

---

## 1. Comprobar si ya tienes Python

El sistema necesita **Python 3.10 o superior**. Los Mac vienen con una versión de Python, pero
a veces es antigua.

**1.1** Abre **Terminal**. La forma más rápida: pulsa `⌘` + `barra espaciadora`, escribe
`terminal` y pulsa `intro`.

Se abre una ventana con fondo blanco o negro y una línea que termina en `%`. Ahí vas a escribir.

**1.2** Escribe esto exactamente y pulsa `intro`:

```
python3 --version
```

**Qué debería aparecer:**

```
Python 3.12.4
```

El número puede ser distinto. Lo que importa es que sea **3.10 o mayor** (3.10, 3.11, 3.12,
3.13…).

- **Si el número es 3.10 o mayor** → salta al paso 2.
- **Si el número es 3.9 o menor**, o si dice `command not found` → sigue con el paso 1.3.

**1.3 Instalar Python.** Ve a **python.org/downloads** en Safari. La página detecta tu Mac y
ofrece el botón amarillo *Download Python 3.x*. Descárgalo, abre el archivo `.pkg` y sigue el
instalador dándole a *Continuar* y *Instalar*. Te pedirá la contraseña de tu Mac.

Cuando termine, **cierra la ventana de Terminal y abre una nueva** (esto es importante: la
ventana vieja no ve la instalación nueva). Repite el paso 1.2 para comprobar.

---

## 2. Poner la carpeta del sistema en su sitio

**2.1** Descarga el archivo `SGR_B89_completo.zip`.

**2.2** Haz doble clic en el archivo. macOS lo descomprime solo y crea una carpeta llamada
`b89_sgr`.

**2.3** Arrastra la carpeta `b89_sgr` a tu carpeta de **Documentos**.

> **Sobre dónde ponerla:** evita el Escritorio si usas iCloud, y evita carpetas sincronizadas
> con Dropbox, Google Drive o OneDrive. Esas herramientas copian archivos mientras el sistema
> los está escribiendo y pueden dañar la base de datos. Documentos es un buen sitio.

**2.4** Vuelve a Terminal y escribe esto para entrar en la carpeta:

```
cd ~/Documents/b89_sgr
```

La `~` significa «mi carpeta de usuario». Pulsa `intro`. No aparece ningún mensaje: eso es
normal, quiere decir que funcionó.

**2.5** Comprueba que estás en el sitio correcto:

```
ls
```

**Qué debería aparecer** — una lista con estos nombres, entre otros:

```
MANUAL_MAC.md    README.md    app    requirements.txt    run.py    scripts
```

Si en su lugar dice `No such file or directory`, la carpeta no está donde crees. Prueba con el
truco del paso 2.6.

**2.6 Truco si no encuentras la carpeta.** Escribe `cd ` (con el espacio al final, sin pulsar
`intro`), y luego **arrastra la carpeta `b89_sgr` desde el Finder hasta la ventana de
Terminal**. La ruta se escribe sola. Entonces pulsa `intro`.

---

## 3. Crear el entorno del sistema

Esto crea una carpeta interna donde el sistema guarda sus componentes, sin mezclarse con nada
más de tu Mac.

**3.1** Escribe:

```
python3 -m venv .venv
```

Tarda entre diez y treinta segundos. No aparece ningún mensaje al terminar.

**3.2** Ahora **activa** ese entorno:

```
source .venv/bin/activate
```

**Qué debería aparecer:** la línea de Terminal ahora empieza con `(.venv)`, así:

```
(.venv) tunombre@MacBook-Pro b89_sgr %
```

> **Esto es lo que más se olvida.** Ese `(.venv)` tiene que estar visible **cada vez** que uses
> el sistema. Si cierras Terminal y vuelves más tarde, hay que activarlo otra vez. El paso 6
> resume la rutina diaria.

---

## 4. Instalar los componentes

**4.1** Con el `(.venv)` visible, escribe:

```
pip install -r requirements.txt
```

Esto descarga nueve componentes de internet. Tarda entre uno y tres minutos, y va imprimiendo
líneas que empiezan con `Collecting…` y `Downloading…`.

**Qué debería aparecer al final:**

```
Successfully installed SQLAlchemy-2.0.51 fastapi-0.140.0 openpyxl-3.1.5 ...
```

> **Si aparecen líneas amarillas** que dicen `WARNING: You are using pip version…`, ignóralas.
> Es un aviso, no un error.

**4.2** Si sale un error rojo que menciona `Could not find a version` o `No matching
distribution`, revisa la sección **Cuando algo no funciona** al final.

---

## 5. Configurar el sistema

Este es el paso más delicado del manual, y el único donde un descuido tiene consecuencias
serias. Tómate el tiempo.

**5.1** Crea tu archivo de configuración a partir del ejemplo:

```
cp .env.example .env
```

**5.2** Genera una clave secreta. Escribe esto:

```
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

**Qué aparece:** una línea larga de letras, números y guiones, algo así:

```
kJ8mP2nQ7rT4vX9wY1zB3cD5fG6hJ0kL8mN2pQ4rS6tU8vW0xY2z
```

**Selecciónala con el ratón y cópiala** (`⌘` + `C`). La vas a necesitar en un momento.

**5.3** Abre el archivo de configuración para editarlo:

```
nano .env
```

Se abre un editor de texto **dentro de la propia ventana de Terminal**. Se mueve con las
flechas del teclado; el ratón no funciona aquí.

> **Por qué `nano` y no TextEdit:** TextEdit convierte las comillas rectas `"` en comillas
> curvas `"` sin avisar. El sistema sabe descartarlas —así que arranca igual— pero es mejor no
> depender de eso: `nano` no toca nada de lo que escribes.

**5.4** Con las flechas, baja hasta la línea que empieza con `SECRET_KEY=`. Se ve así:

```
SECRET_KEY="cambia-esta-clave-por-una-cadena-larga-y-aleatoria"
```

Borra lo que está **entre las comillas** (con la tecla de borrar) y pega tu clave (`⌘` + `V`).
Debe quedar así, con las comillas intactas:

```
SECRET_KEY="kJ8mP2nQ7rT4vX9wY1zB3cD5fG6hJ0kL8mN2pQ4rS6tU8vW0xY2z"
```

**5.5** Baja hasta la línea `ADMIN_CLAVE=` y cambia también esa contraseña:

```
ADMIN_CLAVE="B89.Sgr2026*"
```

Pon una tuya, entre las comillas. Tiene que tener al menos 10 caracteres, con mayúscula,
minúscula, número y símbolo. Por ejemplo `Retama#Andina2026`.

**5.6** Guarda y cierra: pulsa `control` + `O`, luego `intro` para confirmar el nombre, y
después `control` + `X` para salir.

> ### Guarda el valor de `SECRET_KEY` en un sitio seguro
>
> Esa clave participa en el cifrado de las contraseñas. **Si la pierdes, un respaldo de la base
> de datos no sirve para volver a entrar**: nadie podrá iniciar sesión, ni tú.
>
> Guárdala donde guardas las credenciales importantes de la entidad —un gestor de contraseñas,
> o el sobre sellado que use B89— **junto con la indicación de a qué instalación
> corresponde**. Cámbiala **ahora**, antes de registrar cualquier usuario: cambiarla después
> invalida todas las contraseñas existentes.

---

## 6. Comprobar que todo quedó bien

**6.1** Escribe:

```
python scripts/verificar.py
```

Esto ejecuta 981 comprobaciones automáticas sobre el sistema completo. Tarda entre uno y dos
minutos, y va imprimiendo bloques con marcas de verificación.

**Qué debería aparecer al final:**

```
  RESULTADO: las 981 verificaciones pasaron, en 78 segundos.
```

Si dice eso, la instalación está correcta y puedes seguir.

Si alguna falla, aparecerá una línea con `✗` indicando cuál. Anótala completa antes de pedir
ayuda: dice exactamente qué salió mal.

---

## 7. Encender el sistema

**7.1** Escribe:

```
python run.py
```

**Qué debería aparecer:**

```
==========================================================================
  SGR — Sistema de Gestión de Riesgos
  B89 Payments S.A.C.  ·  v1.0.0
--------------------------------------------------------------------------
  Interfaz     http://127.0.0.1:8000
  API (docs)   http://127.0.0.1:8000/docs
  Base         sqlite:///./datos/sgr.db
--------------------------------------------------------------------------
  Ctrl+C para detener
==========================================================================
```

Y **el navegador se abre solo** en la pantalla de ingreso.

> **Si macOS pregunta** «¿Deseas que la aplicación python3 acepte conexiones entrantes de la
> red?», responde **Denegar**. El sistema funciona igual: solo lo usas desde este Mac, y
> denegar es lo más seguro.

**7.2** Deja esa ventana de Terminal **abierta**. Es el motor del sistema: si la cierras, el
sistema se apaga. Puedes minimizarla, pero no cerrarla.

**7.3** En el navegador, ingresa con:

- **Usuario:** `admin`
- **Contraseña:** la que pusiste en `ADMIN_CLAVE` en el paso 5.5

**7.4** El sistema te pedirá de inmediato definir una contraseña propia.

> **No es opcional ni se puede saltar.** Mientras la contraseña esté pendiente de cambio, el
> sistema rechaza cualquier operación: solo admite cambiarla, ver tu sesión y cerrarla. La
> contraseña de instalación no sirve para trabajar.

---

## 8. La rutina de todos los días

Una vez instalado, para usar el sistema son **tres líneas**:

```
cd ~/Documents/b89_sgr
source .venv/bin/activate
python run.py
```

Para **apagarlo**: haz clic en la ventana de Terminal y pulsa `control` + `C`. Aparece
`Application shutdown complete` y vuelve la línea con `%`.

### Atajo para no escribir tres líneas cada vez

**8.1** Crea un archivo de arranque:

```
nano ~/Documents/iniciar-sgr.command
```

**8.2** Escribe dentro exactamente esto:

```
#!/bin/bash
cd ~/Documents/b89_sgr
source .venv/bin/activate
python run.py
```

Guarda con `control` + `O`, `intro`, y sal con `control` + `X`.

**8.3** Dale permiso de ejecución:

```
chmod +x ~/Documents/iniciar-sgr.command
```

Desde ahora, **doble clic en `iniciar-sgr.command`** desde el Finder enciende el sistema. La
primera vez macOS pregunta si estás seguro de abrirlo: pulsa **Abrir**.

Puedes arrastrar ese archivo al Dock para tenerlo a mano.

### Si el Mac se duerme

Cuando cierras la tapa o el Mac entra en reposo, el sistema se suspende y las tareas
programadas —los avisos de planes vencidos, por ejemplo— no corren. Al despertar sigue
funcionando.

Si necesitas dejarlo trabajando un rato con la pantalla apagada, abre **otra** ventana de
Terminal y escribe:

```
caffeinate -i
```

Eso impide que el Mac se duerma mientras esa ventana esté abierta. Pulsa `control` + `C` para
levantar el impedimento.

---

## 8 bis. Al actualizar a una versión nueva

Cuando recibas un paquete actualizado, **vuelve a instalar las dependencias**. Una versión nueva
puede traer alguna que tu instalación no tiene, y el síntoma es confuso: una función concreta
falla mientras todo lo demás va bien.

Con el sistema detenido:

```
cd ~/Documents/b89_sgr
source .venv/bin/activate
pip install -r requirements.txt
python scripts/verificar.py
```

Si el verificador termina con *«las 981 verificaciones pasaron»*, la actualización quedó
completa.

> **Y haz una recarga forzada del navegador la primera vez:** `⌘` + `⇧` + `R`. El navegador
> guarda los archivos de la interfaz, y sin forzar la recarga podrías estar viendo la versión
> anterior de las pantallas contra el sistema nuevo. El sistema ya pide al navegador que
> revalide, pero la copia que tenga guardada de antes de esa corrección solo se descarta
> forzándola una vez.

---

## 9. El respaldo: cuatro cosas, no una

Esto es lo más importante del manual después de la clave secreta.

Con el sistema **apagado** (paso 8), copia:

```
datos/sgr.db          la base de datos con toda la información
datos/evidencias/     los documentos adjuntos
datos/apariencia/     el logotipo que hayas cargado
```

**Y la cuarta, que no es un archivo:** el valor de `SECRET_KEY`. Sin él, los tres primeros no
sirven para volver a entrar.

### Cómo hacerlo desde Terminal

Con el sistema apagado:

```
cd ~/Documents/b89_sgr
cp -R datos ~/Documents/respaldo-sgr-$(date +%Y-%m-%d)
```

Eso crea una carpeta con la fecha del día, por ejemplo `respaldo-sgr-2026-07-28`. Cópiala a un
disco externo o al almacenamiento que use la entidad.

> **Sobre Time Machine:** respalda automáticamente, pero puede copiar la base de datos mientras
> el sistema la está escribiendo, y esa copia puede quedar inservible sin que nada avise. Time
> Machine está bien como red de seguridad; el respaldo con el sistema apagado es el que
> realmente sirve para restaurar.

### Para restaurar

Apaga el sistema, borra la carpeta `datos`, pon la del respaldo en su lugar con ese nombre, y
comprueba que el `.env` tenga **la misma** `SECRET_KEY` que tenía cuando se hizo el respaldo.

---

## 10. Cuando algo no funciona

### «command not found: python3»

Python no está instalado. Vuelve al paso 1.3.

### «No such file or directory» al hacer `cd`

No estás donde crees. Usa el truco del paso 2.6: escribe `cd ` con espacio y arrastra la
carpeta desde el Finder.

### La línea de Terminal no muestra `(.venv)`

Olvidaste activar el entorno. Escribe `source .venv/bin/activate`. Es el olvido más frecuente,
y produce errores confusos como `ModuleNotFoundError: No module named 'fastapi'`.

### «ModuleNotFoundError: No module named 'fastapi'»

Casi siempre es lo anterior: falta el `(.venv)`. Si está activado y el error persiste, repite
el paso 4.1.

### «Address already in use» o «error while attempting to bind»

El puerto 8000 ya está ocupado, normalmente porque el sistema quedó encendido en otra ventana
de Terminal. Para ver qué lo ocupa:

```
lsof -i :8000
```

Si es un `python`, ciérralo pulsando `control` + `C` en su ventana. Si no encuentras la ventana:

```
pkill -f "python run.py"
```

Otra salida es cambiar el puerto: edita `.env` con `nano .env`, cambia `PORT=8000` por
`PORT=8010`, y usa `http://127.0.0.1:8010`.

### El sistema arrancó pero el navegador no se abrió

Abre Safari o Chrome a mano y escribe `http://127.0.0.1:8000` en la barra de direcciones.

### «El archivo no se puede abrir porque es de un desarrollador no identificado»

Le pasa al archivo `iniciar-sgr.command` del paso 8. Haz **clic derecho** sobre él, elige
**Abrir**, y confirma en el aviso. Solo hay que hacerlo la primera vez.

### El sistema no arranca después de editar `.env`

Suele ser una línea mal formada: falta una comilla de cierre, o quedó un espacio antes del
signo `=`. Abre el archivo con `nano .env` y compara la línea que cambiaste con las de arriba.

Si tienes dudas, empieza de nuevo:

```
rm .env
cp .env.example .env
nano .env
```

Y repite el paso 5.

> **Sobre las comillas curvas:** si editaste con TextEdit, es posible que convirtiera `"` en
> `"`. El sistema las descarta por su cuenta, así que **esto no impide que arranque**. Se
> menciona porque durante un tiempo no era así: la comilla quedaba dentro del valor y la clave
> secreta no era la que la entidad creía haber guardado, sin ningún aviso.

### Olvidé la contraseña del administrador

Si nadie puede entrar y no hay otro usuario con permisos de administración, la única salida es
empezar con una base nueva: apaga el sistema, **respalda** `datos/sgr.db` por si acaso, bórralo,
y arranca de nuevo. El sistema recrea la base con la cuenta `admin` y la contraseña de
`ADMIN_CLAVE`. **Se pierde toda la información registrada**, así que antes de hacerlo conviene
agotar las otras opciones.

### «database is locked»

SQLite no admite que varias personas escriban a la vez. Si vas a tener más de un usuario
trabajando simultáneamente, el sistema necesita PostgreSQL en lugar de SQLite. Es un cambio de
configuración que requiere apoyo técnico; no es opcional para uso multiusuario.

### Mac con procesador Intel

Todo funciona igual. Si algún componente da error al instalarse, puede faltar el compilador de
Apple. Instálalo con:

```
xcode-select --install
```

Se abre una ventana de macOS pidiendo confirmación. Tarda unos minutos. Después repite el paso
4.1.

---

## 11. Qué NO hacer

**No borres la carpeta `datos`.** Ahí está toda la información del sistema.

**No edites `datos/sgr.db` con ningún programa.** Ni Excel, ni un editor de texto, ni un visor
de bases de datos. Se corrompe.

**No pongas la carpeta en iCloud, Dropbox, Google Drive ni OneDrive.** Esas herramientas copian
archivos mientras el sistema los escribe y dañan la base de datos.

**No cambies `HOST=127.0.0.1`** en `.env` sin apoyo técnico. Ese valor es lo que impide que el
sistema sea accesible desde la red. Cambiarlo a `0.0.0.0` lo expone a toda la red de la
oficina, sin cifrado y sin firewall.

**No pongas `DEBUG=true` ni `SQL_ECHO=true`** en una instalación con información real. Ambos
hacen que los registros del sistema guarden datos que no deberían quedar escritos.

**No compartas el archivo `.env`.** Contiene la clave secreta y la contraseña inicial.

---

## 12. Referencia rápida de comandos

| Para qué | Qué escribir |
|---|---|
| Ir a la carpeta | `cd ~/Documents/b89_sgr` |
| Activar el entorno | `source .venv/bin/activate` |
| Encender el sistema | `python run.py` |
| Apagar el sistema | `control` + `C` |
| Comprobar la instalación | `python scripts/verificar.py` |
| Cargar datos de ejemplo | `python scripts/ejemplo.py` |
| Editar la configuración | `nano .env` |
| Guardar en `nano` | `control` + `O`, `intro`, `control` + `X` |
| Respaldar | `cp -R datos ~/Documents/respaldo-sgr-$(date +%Y-%m-%d)` |
| Ver qué ocupa el puerto | `lsof -i :8000` |
| Forzar el apagado | `pkill -f "python run.py"` |

---

## 13. Diferencias con la instalación en Windows

Si alguien de la entidad ya lo instaló en Windows y comparan notas, estas son las
equivalencias:

| | Windows | Mac |
|---|---|---|
| Activar el entorno | `.venv\Scripts\activate` | `source .venv/bin/activate` |
| Copiar un archivo | `copy .env.example .env` | `cp .env.example .env` |
| Separador de carpetas | `\` | `/` |
| Carpeta del proyecto | `C:\SGR\b89_sgr` | `~/Documents/b89_sgr` |
| Editor de configuración | Notepad | `nano` (**no** TextEdit) |
| Ver qué ocupa el puerto | `netstat -ano` | `lsof -i :8000` |

**Lo que es igual:** la base de datos, los reportes, la interfaz, los usuarios y las
contraseñas. Un respaldo hecho en Windows se restaura en Mac y al contrario, siempre que se
conserve el valor de `SECRET_KEY`.

**Una cosa que solo pasa en Mac:** TextEdit convierte las comillas rectas en curvas. El sistema
las descarta, pero conviene usar `nano` y no depender de eso. Y una que solo pasa en Windows:
allá hace falta un componente adicional para las zonas horarias que en Mac ya viene con el
sistema.

---

## 14. Después de instalar

El resto de la operación del sistema —registrar riesgos, evaluar controles, planes de acción,
indicadores, reportes, usuarios y permisos, apariencia, y cómo desestimar o eliminar un
registro— está en **`MANUAL_INSTALACION.md`**, a partir de su sección 8. Todo eso funciona
igual en Mac y en Windows, porque ocurre dentro del navegador.

Este manual cubre solo lo que cambia: poner el sistema en marcha en un Mac.
