# Las dos entidades

El SGR se despliega **una vez por entidad**: una instalación para B89 Payments S.A.C. y otra
para B89 S.A. Mismo código, dos copias, dos bases.

## Por qué así y no una instalación compartida

Las dos entidades no comparten supervisor, ni matriz, ni comité, ni cuentas. La separación por
instalación la garantiza el motor de base de datos: un riesgo de una entidad no es *invisible*
desde la otra, es que **no está ahí**. Una instalación compartida tendría que conseguir lo
mismo filtrando cada consulta de los veintidós módulos —listados, reportes, exportaciones,
avisos, sincronización con Entra ID, matriz de accesos—, y bastaría que una se escapara para
que un usuario de una entidad viera la matriz de la otra. En un sistema que sostiene la
gestión de riesgos de una entidad regulada, esa no es una concesión razonable.

Lo que se pierde es la vista consolidada de grupo: no hay un mapa de calor que sume las dos
entidades. Si el Directorio lo pide, se resuelve de dos maneras —exportar las dos matrices y
consolidar fuera, o abordar el trabajo de multi-entidad, que toca los veintidós módulos y
exige alcance por usuario, códigos únicos por entidad y apetito por entidad—. Conviene medir
primero cuánta falta hace: el consolidado suele necesitarse una vez al trimestre, y una
exportación resuelve eso sin poner en riesgo el aislamiento del resto del año.

## Cómo se instala cada una

1. Copia la carpeta del sistema dos veces, con nombres distintos.
2. En cada copia, toma la plantilla de `entidades/` que corresponde y guárdala como `.env` en
   la raíz de esa copia:
   - `entidades/payments.env.example` → B89 Payments S.A.C., puerto 8000
   - `entidades/b89sa.env.example` → B89 S.A., puerto 8001
3. Genera una `SECRET_KEY` **distinta para cada una**. No es un detalle de estilo: de ella se
   derivan los hashes de contraseña y el cifrado de las credenciales guardadas en base.
   Compartirla haría que una copia de seguridad de una entidad sirviera contra la otra.
4. Arranca cada una con `python run.py` desde su propia carpeta.

El resto del procedimiento —dependencias, servicio, proxy inverso, HTTPS, Entra ID, correo— es
el de `MANUAL_INSTALACION.md`, aplicado dos veces.

## Microsoft 365: qué se registra dos veces

Cada instalación necesita **su propio registro de aplicación en Entra ID y su propio grupo de
sincronización**. No es burocracia: compartir el registro haría que una instalación pudiera
leer el directorio de la otra entidad, que es exactamente lo que la separación en dos
instalaciones evita.

Lo que cambia entre una y otra:

| En el portal de Azure | Payments | B89 S.A. |
|---|---|---|
| Registro de aplicación | uno propio | uno propio |
| `ENTRA_CLIENT_SECRET` (en su `.env`) | el suyo | el suyo |
| Grupo de sincronización | personas de Payments | personas de B89 S.A. |
| URI de retorno | la de su host y puerto | la de su host y puerto |

La URI de retorno tiene que coincidir carácter por carácter con la registrada en Azure, y como
cada instalación escucha en un puerto distinto, son dos URIs distintas. Es el error más común
al levantar la segunda instalación.

Para el correo, las dos pueden usar el mismo buzón de envío o uno por entidad. Si usan el
mismo, la política de acceso de Exchange tiene que incluir a ambas; el procedimiento está en
`MANUAL_CORREO.md`.

## Qué NO se comparte

| Elemento | Motivo |
|---|---|
| Base de datos | Es la separación real entre las dos entidades |
| `SECRET_KEY` | De ella dependen los hashes y el cifrado de credenciales |
| Cuentas de usuario | Cada entidad administra las suyas |
| Grupo de Entra ID | El directorio sincroniza personas de una entidad, no del grupo |
| Registro de aplicación y secreto de Entra | Compartirlo daría a una instalación acceso al directorio de la otra |
| URI de retorno de Entra | Cada instalación escucha en su propio puerto |
| Apetito y tolerancia | Los aprueba el Directorio de cada entidad, sobre su patrimonio |
| Matriz, controles, planes, eventos, KRI | Son el objeto de la separación |

## Qué sí es igual en las dos

La marca, la paleta, el logotipo y la metodología: las dos son B89 y las dos operan bajo la
POL-GIR-01. Si alguna vez conviene distinguirlas en pantalla, cada instalación puede cargar su
propio logotipo desde Administración → Apariencia sin tocar la otra.
