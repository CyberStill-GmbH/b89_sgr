# SGR — Sistema de Gestión de Riesgos

Sistema local de gestión de riesgos de **B89 Payments S.A.C.**, construido sobre el
**Gestión de Riesgo Operacional** e **ISO 31000:2018**. Cubre riesgos de
Seguridad de la Información (SI), Continuidad del Negocio (CN) y Riesgo Operacional (RO).

Backend en FastAPI + SQLAlchemy, base SQLite (intercambiable por PostgreSQL), sin
dependencias de servicios externos: corre íntegramente en el equipo del analista.

---

## Despliegue con Docker

El stack de producción incluye backend, interfaz web estática, PostgreSQL y Redis con volúmenes
persistentes. La guía de configuración, arranque, respaldo y pruebas en contenedor está en
[DOCKER.md](DOCKER.md). El flujo de desarrollo y CI también corre pytest dentro de Docker.

## Datos de demostración

Para enseñar el sistema con contenido reconocible en lugar de con «Riesgo de ejemplo 1»:

```bash
PYTHONPATH=. python scripts/demo_chinchin.py
```

Carga la matriz de la integración con ChinChin: 35 riesgos valorados con la metodología de
B89, sus controles existentes, los planes de acción de los siete que no tienen control, un
proyecto que los agrupa y las tareas de uno de esos planes. Es aditivo y no duplica si se
corre dos veces.

Si una carga deja la base con un valor que el sistema no puede servir —y pasa: SQLite acepta
texto en una columna numérica sin protestar—, `scripts/reparar_areas.py` corrige el caso
conocido de la línea de defensa. El síntoma es un error 500 en cualquier pantalla que liste
áreas.

**No es una matriz de trabajo.** Los textos son una reconstrucción a partir del análisis que
se hizo de esa matriz, no el contenido literal del Excel aprobado. El número de fila original
queda en las observaciones de cada riesgo para poder cotejar. Antes de usarlo para gestionar
de verdad hay que reemplazar los textos y revisar las valoraciones con el área.


## Manuales

| Documento | Para quién |
|---|---|
| **`MANUAL_INSTALACION.md`** | Instalación en Windows y operación completa del sistema |
| **`MANUAL_MAC.md`** | Instalación en Mac, paso a paso, para quien no programa |
| **[`infrastructure/README.md`](infrastructure/README.md)** | Despliegue en AWS con Terraform: arquitectura, costo y operación |
| **`README.md`** | Este documento: arquitectura, decisiones de diseño y verificación |

El manual de Mac cubre solo la puesta en marcha, porque es lo único que cambia entre sistemas
operativos. La operación —riesgos, controles, planes, indicadores, reportes— ocurre dentro del
navegador y es idéntica.

---

## Puesta en marcha

```bash
# 1. Dependencias
pip install -r requirements.txt

# 2. Configuración local
cp .env.example .env          # en Windows:  copy .env.example .env
#    Edita .env y cambia SECRET_KEY y ADMIN_CLAVE antes de cargar datos reales.

# 3. Arranque
python run.py                 # agrega --reload durante el desarrollo
```

| Recurso | Dirección |
|---|---|
| **Interfaz del sistema** | http://127.0.0.1:8000 |
| API interactiva (Swagger) | http://127.0.0.1:8000/docs |
| API alternativa (ReDoc) | http://127.0.0.1:8000/redoc |
| Estado del servicio | http://127.0.0.1:8000/api/estado |

**Primer ingreso:** usuario `admin`, con la contraseña definida en `ADMIN_CLAVE`. El
sistema exige cambiarla de inmediato; la credencial de instalación no queda vigente.

Verificación del sistema en cualquier momento. Cada prueba parte de una base limpia,
así que conviene ejecutarlas antes de cargar información real:

```bash
# Todo de una vez, sobre una base limpia:
PYTHONPATH=. python scripts/verificar.py      # las 981 verificaciones, ~250 segundos

# O cada conjunto por separado:
PYTHONPATH=. python scripts/prueba_humo.py    # 37 verificaciones del núcleo
PYTHONPATH=. python scripts/prueba_fase2.py   # 61 verificaciones de la matriz
PYTHONPATH=. python scripts/prueba_fase3.py   # 60 verificaciones de eventos, KRI y avisos
PYTHONPATH=. python scripts/prueba_calibracion.py  # 26 de la calibración metodológica
PYTHONPATH=. python scripts/prueba_fase5.py   # 31 de reportes y exportación
PYTHONPATH=. python scripts/prueba_evidencias.py   # 38 de la carga de documentos
```

Para recorrer el sistema con **un riesgo de cada tipo** y toda su cadena —control evaluado,
plan de acción, evento, indicador con historia y evidencia adjunta—:

```bash
PYTHONPATH=. python scripts/ejemplo.py
```

Carga tres riesgos verosímiles para una financiera de microcrédito: uno operacional, uno de
seguridad de la información anclado en un activo, y uno de continuidad **sin controles a
propósito**, para ver cómo se muestra un riesgo cuyo residual no se puede calcular. Al
terminar indica qué mirar en cada pantalla. Solo funciona sobre una base vacía, para no
mezclar el ejemplo con información real.

Para ver el sistema con una matriz más amplia, carga la de demostración
—cuatro riesgos con controles evaluados, planes en distintos estados, eventos de pérdida
e indicadores con cinco meses de historia—:

```bash
PYTHONPATH=. python scripts/demostracion.py
```

Además de cargar los datos, comprueba que cada pantalla obtenga lo que necesita, así que
sirve como prueba del contrato entre la interfaz y la API. **Ejecútala solo antes de
registrar información real**, porque escribe en la misma base.

---

## Metodología implementada

### Escalas

| Probabilidad | Factor | Criterio | | Impacto | Factor |
|---|---|---|---|---|---|
| Muy baja | 1 | 1 vez cada 4 años o menos | | Muy bajo | 1 |
| Baja | 2 | 1 vez cada 2 a 3 años | | Bajo | 5 |
| Media | 4 | 1 vez al año | | Medio | 10 |
| Alta | 16 | 2 a 4 veces al año | | Alto | 15 |
| Muy alta | 32 | 5 o más veces al año | | Muy alto | 26 |

### Fórmulas

```
Riesgo inherente        = factor_probabilidad × factor_impacto
Exposición inherente    = impacto_soles × factor_probabilidad
Nivel de diseño         = Σ (variable × peso)        6 variables
Nivel de ejecución      = Σ (variable × peso)        3 variables
Solidez del control     = (nivel_diseño + nivel_ejecución) / 2
Solidez del conjunto    = promedio de la solidez de los controles vigentes
Probabilidad residual   = factor_probabilidad × (1 − efectividad × 0.5)
Riesgo residual         = probabilidad_residual × factor_impacto
```

### Pesos de evaluación de controles

| Diseño | Peso | | Ejecución | Peso |
|---|---|---|---|---|
| Según su diseño | 20 % | | Materialización del riesgo | 40 % |
| Oportunidad | 30 % | | Diseño y cobertura | 35 % |
| Periodicidad | 10 % | | Evidencia de ejecución | 25 % |
| Asignación de responsable | 10 % | | | |
| Documentación | 10 % | | | |
| Constancia de ejecución | 20 % | | | |

Cada variable se califica de 0 a 100. Si falta calificar alguna, el nivel queda sin
determinar, tal como en la matriz original en Excel.

### Umbrales

- **Criticidad del score:** Bajo ≤ 10 · Moderado ≤ 20 · Alto ≤ 80 · Muy alto > 80
- **Criticidad por importe (S/):** Bajo ≤ 23 971 · Moderado ≤ 47 942 · Alto ≤ 191 768 · Muy alto por encima
- **Efectividad del control:** Fuerte > 95 % · Moderado > 50 % · Débil ≤ 50 %
- **Plazo de tratamiento:** 3 meses (Alto y Muy alto) · 6 meses (Moderado) · 12 meses (Bajo)
- **Valoración:** Aceptable / Sujeto a monitoreo / Inaceptable, contra apetito y tolerancia

Todos estos valores son parámetros editables desde `/api/catalogos/parametros`, sin tocar
el código. El motor de cálculo vive en un único archivo (`app/core/metodologia.py`).

---

## Estructura del proyecto

```
b89_sgr/
├── run.py                       Lanzador local
├── requirements.txt
├── .env.example                 Plantilla de configuración
├── app/
│   ├── main.py                  Fábrica de la aplicación y registro de módulos
│   ├── core/
│   │   ├── config.py            Configuración por variables de entorno
│   │   ├── database.py          Motor, sesiones y base declarativa
│   │   ├── security.py          Hash de claves, tokens, catálogo de permisos, roles base
│   │   ├── metodologia.py       Escalas, pesos y fórmulas del cálculo
│   │   ├── codigos.py           Codificación automática (R-OPE-001, C-OPE-001.1, PA-001)
│   │   ├── fechas.py            Suma de meses y periodos de medición
│   │   ├── scheduler.py         Vigilante periódico de vencimientos
│   │   └── deps.py              Dependencias de sesión y verificación de permisos
│   ├── domain/
│   │   └── models.py            23 tablas del modelo de datos
│   ├── modules/                 Un paquete por dominio (router + service + schemas)
│   │   ├── auth/                ✅ Acceso, usuarios, roles
│   │   ├── catalogos/           ✅ Áreas, procesos, activos, parámetros
│   │   ├── auditoria/           ✅ Pista de auditoría (servicio)
│   │   ├── riesgos/             ✅ Matriz, cálculo, reevaluación, mapa de calor
│   │   ├── controles/           ✅ Evaluación de diseño y ejecución
│   │   ├── planes/              ✅ Avances, reprogramación, cierre validado
│   │   ├── eventos/             ✅ Base de eventos de pérdida
│   │   ├── kri/                 ✅ Indicadores, umbrales y mediciones
│   │   ├── seguimiento/         ✅ Revisiones periódicas y agenda
│   │   ├── notificaciones/      ✅ Motor de reglas y bandeja de avisos
│   │   ├── auditoria/           ✅ Pista de auditoría y bitácora de accesos
│   │   ├── reportes/            ✅ Libros de Excel, CSV e informe del Comité
│   │   └── evidencias/          ✅ Adjuntos con hash SHA-256 y verificación
│   │   └── reportes/            ⏳ Fase 4
│   └── static/                  Interfaz web
│       ├── index.html           Armazón: ingreso, membrete, riel, bandeja
│       ├── css/sgr.css          Hoja de estilos única, sin descargas externas
│       └── js/                  Módulos nativos del navegador, sin compilación
│           ├── api.js           Cliente de la API y manejo de sesión
│           ├── ui.js            Piezas compartidas: cuadros, diálogos, formato
│           ├── app.js           Enrutado por fragmento y armazón
│           └── vistas/          Una pantalla por archivo, más mapas.js compartido
├── scripts/
│   ├── seed.py                  Cuenta administradora inicial
│   ├── prueba_humo.py           37 verificaciones del núcleo
│   ├── prueba_fase2.py          61 verificaciones de riesgos, controles y planes
│   ├── prueba_vinculos.py       26 verificaciones del encadenamiento riesgo → control → plan
│   ├── prueba_seguridad.py      25 verificaciones de la valoración por activo
│   ├── prueba_gerencial.py      33 verificaciones del reporte gerencial en Word
│   ├── prueba_apariencia.py     41 verificaciones de la personalización
│   ├── prueba_registros.py      33 verificaciones de desestimación y eliminación
│   ├── prueba_contrato.py        9 verificaciones del contrato interfaz–API
│   ├── ejemplo.py               Carga un riesgo de cada tipo con su cadena completa
│   ├── pentest.py               93 pruebas de intrusión, con referencia CWE
│   ├── prueba_fase3.py          60 verificaciones de eventos, KRI y avisos
│   ├── prueba_calibracion.py    26 verificaciones de la calibración metodológica
│   ├── prueba_apetito.py        37 verificaciones del apetito de pérdida anual
│   ├── prueba_fase5.py          31 verificaciones de reportes y exportación
│   ├── prueba_evidencias.py     38 verificaciones de la carga de documentos
│   ├── prueba_accesos.py        43 verificaciones de roles propios y actividad
│   ├── prueba_importacion.py    47 verificaciones de plantillas e importación
│   ├── verificar.py             Ejecuta las 981 verificaciones de una sola vez
│   └── demostracion.py          Carga una matriz de ejemplo y verifica la interfaz
└── datos/                       Base SQLite y evidencias (no se versiona)
```

Cada módulo es autocontenido: agregar uno nuevo consiste en crear su paquete y sumar su
router en `app/main.py`. Ningún módulo importa a otro salvo a través de su servicio.

---

## La interfaz

Se abre en `http://127.0.0.1:8000`. No requiere compilación ni instalar Node: son módulos
nativos del navegador y una sola hoja de estilos. Tampoco descarga tipografías ni scripts
de internet, así que funciona igual en un equipo sin salida a la red.

| Sección | Qué resuelve |
|---|---|
| Tablero | Perfil de riesgo, mapa de calor con conmutador inherente/residual, y las cuatro cifras que importan |
| Agenda | Todo lo vencido y lo que vence pronto, en una sola pantalla |
| Riesgos | Matriz con filtros, y una ficha por riesgo con seis pestañas |
| Controles | Mapa de diseño frente a ejecución, y evaluación de las nueve variables con el aporte de cada una en vivo |
| Planes de acción | Mapa de apremio, avances, reprogramaciones y cierre validado |
| Eventos de pérdida | Base de eventos con agregación por categoría de Basilea |
| Indicadores | Mapa de semáforo frente a tendencia, umbrales y serie histórica |
| Reportes | Descargas en Excel y CSV, e informe para el Comité |
| Auditoría | Asientos con el detalle de cambios, y bitácora de accesos |
| Administración | Catálogos, usuarios, roles, metodología, parámetros y vigilancia |

El riel de navegación solo muestra las secciones que el perfil puede ver, y los botones de
acción aparecen según el permiso: un usuario con rol de Consulta ve la matriz completa
pero sin ningún botón que la modifique.

### Los cuatro mapas de calor

| Mapa | Ejes | Qué revela |
|---|---|---|
| **Riesgos** | Probabilidad × impacto, con los factores de la escala en los ejes | Dónde se concentra la exposición. Conmutador inherente / residual: comparar ambos muestra cuánto mueve el sistema de control a la matriz, y dónde no la mueve nada |
| **Controles** | Nivel de ejecución × nivel de diseño | Lo que la solidez promedia y borra: un control bien diseñado mal ejecutado es un problema de disciplina; uno mal diseñado bien ejecutado es esfuerzo desperdiciado |
| **Planes** | Holgura del compromiso × criticidad del riesgo | Ordena el trabajo: un plan vencido sobre un riesgo muy alto y otro vencido sobre uno bajo se ven iguales en un listado por fecha, y no lo son |
| **Indicadores** | Semáforo vigente × tendencia | La celda «Verde + Deteriora» es la más valiosa: indicadores que aún no alertan pero van en camino, que es la razón de ser de un sistema de alerta temprana |

En el mapa de controles la tinta va al revés que en el de riesgos, porque ahí un valor alto
es bueno: el verde queda arriba a la derecha.

### Criterios de diseño

Aplicación del **Manual de Marca B89 v1.0 (2026)**. El manual define dos mundos con la misma
paleta: campos saturados en marketing, y color **como acento** en producto. Esto es producto,
así que manda la proporción de la página 08 — 62 % lienzo blanco · 24 % tinta · 14 % color.

| Color | Valor | Uso |
|---|---|---|
| B89 Pink | `#ff5999` | Primario: acción de marca, foco, acentos |
| Tinta | `#0b0b0d` | Texto, menú lateral y botón primario |
| Texto secundario | `#63636c` | Apuntes y ayudas |
| Superficie hundida | `#f7f7f8` | El lienzo de la aplicación |
| Borde sutil | `#e4e4e8` | Separadores |
| Degradado firma | `105°, #ff2a9c → #ff8f15` | Ingreso y superficies destacadas |

**El rosa se usa como relleno sólido con la tinta encima, nunca al revés.** El manual lo dice
así —«tinta casi negra sobre color»— y los números lo sostienen: rosa con tinta encima da 6.6,
mientras que rosa como texto sobre blanco daría 2.8. Por eso el rosa nunca es texto.

**El botón primario del producto es la tinta, no el rosa**, como el «Enviar dinero» de la
página 13. El rosa queda para la acción de marca (`.boton.marca`) y el degradado para piezas
puntuales (`.boton.degradado`). Si cada guardar fuera rosa, el rosa dejaría de significar algo.

**Los estados no usan la marca.** El semáforo regulatorio necesita cinco niveles y el manual
define cuatro estados, así que el quinto —«Muy alto»— se deriva oscureciendo el Error, sin
inventar un hue nuevo, como pide la página 06. Además, los tonos plenos del manual no alcanzan
4.5 de contraste como *texto* sobre su propio tinte: acá el tono pleno va al relleno y al borde
—que es lo que dice la página 08— y el texto usa la versión oscurecida del mismo hue.

**Forma y movimiento** (pág. 10): rejilla de 4 px, radios 8/12/16/20/28/36, pill para todo lo
accionable, tarjeta blanca de radio 20 con sombra suave y **sin borde**, press `scale(.97)`,
hover que sube el brillo en vez de oscurecer, y anillo de foco rosa.

**Las mascotas** (pág. 12): Remi acompaña la pantalla de ingreso sobre el degradado firma, y
Mundi el vacío inicial de una cuenta sin perfil. Van sobre color plano, nunca sueltas sobre el
lienzo, y no aparecen en filtros sin resultados: ahí una ilustración celebraría una búsqueda
fallida.

**El amarillo de marca y el ámbar de estado conviven** porque se distinguen por familia y por
tratamiento:

| Rol | Tratamiento | Ejemplo |
|---|---|---|
| Accionable | Amarillo puro **sólido** con texto negro | Botón principal, pestaña activa |
| Estado | Relleno **pálido** con texto del color del estado | Chip «Moderado» en ocre |
| Informativo | Arena desaturada, **sin amarillo ni rojo** | Panel de ayuda de un formulario |

El acento B89 es puro y muy claro (luminancia 0.83); el ámbar del semáforo es ocre y
oscuro (`#9b5909`). Un chip de estado no se confunde con un botón.

**Una decisión que conviene conocer:** en piezas de comunicación el amarillo funciona como
fondo. Acá se usa en acentos y no en grandes superficies, porque este es un instrumento de
datos que se mira durante horas y una extensión amplia de amarillo puro cansaría la vista sin
aportar información. El membrete negro con filete amarillo conserva la firma visual.

## Personalización de la apariencia

Los colores, las tipografías, el logotipo y los textos del membrete se cambian en
Administración → Apariencia. El criterio que gobierna el módulo es que **la apariencia de
fábrica no se altera**:

- `sgr.css` conserva sus valores tal como están y **nunca se reescribe**.
- El tema emite una hoja aparte, cargada después, con **solo las variables modificadas**.
- Si no se cambió nada, esa hoja no contiene ninguna regla.
- «Restablecer» **borra** el parámetro en lugar de escribir los valores originales, así que el
  sistema los vuelve a leer de la hoja base y no queda una copia que pueda desalinearse.

La prueba lo verifica byte a byte: `sgr.css` es idéntico antes y después de todo el ciclo de
personalizar, cambiar, cargar un logotipo y restablecer.

**Un valor vacío devuelve ese elemento a su aspecto de fábrica**, sin tocar los demás.

### Dos cuidados del módulo

**Contraste.** Un acento claro con texto claro produce botones que no se leen. El sistema mide
la relación de contraste de cuatro combinaciones y advierte cuando baja del mínimo, con la
cifra. No bloquea: la identidad la decide la entidad.

**Los colores de criticidad van aparte.** El verde, el ámbar y el rojo comunican significado y
no estilo. Se pueden cambiar, pero están en su propia sección con la advertencia de que en una
sesión de Comité un «Muy alto» en color frío no transmite lo mismo.

### Logotipo

Se admiten **PNG y WEBP** hasta 512 KB, con comprobación de la **firma del archivo** y no solo
de su extensión. Los otros formatos se rechazan por razones distintas, y el mensaje lo explica:

**SVG queda excluido por seguridad.** Un SVG es un documento, no una imagen: puede llevar
scripts, manejadores `onload` u `onerror`, y `javascript:` en sus atributos. El logotipo se
muestra en todas las pantallas y se sirve sin sesión, así que filtrar esos vectores uno por uno
es una carrera que no conviene correr. Se descarta el formato entero.

**JPG queda excluido porque no tiene transparencia.** El membrete es negro, y un JPG sin canal
alfa aparecería dentro de un rectángulo blanco. No es seguridad: es que el logotipo se vería
mal, y eso es más visible que cualquier otra cosa.

### Qué se sirve sin sesión y qué no

La hoja del tema y el logotipo se sirven **sin exigir sesión**, porque el navegador los pide en
la pantalla de ingreso y una etiqueta `<link>` no envía el encabezado de autorización. Ambos
exponen únicamente colores y una imagen institucional.

**Eso es solo de lectura.** Toda operación que modifique la apariencia exige sesión y el
permiso `config:administrar`:

| Operación | Sin sesión |
|---|---|
| Leer `tema.css` | Permitido |
| Ver el logotipo | Permitido |
| Ver la configuración completa | 401 |
| Cambiar los colores | 401 |
| Cargar o quitar el logotipo | 401 |
| Restablecer la apariencia | 401 |

Un perfil de consulta puede ver la pantalla pero recibe 403 al guardar. Las pruebas de
intrusión lo verifican y comprueban además que, tras los intentos, la apariencia siga siendo
la de fábrica.

Las tipografías se eligen entre las instaladas en Windows y macOS: el sistema debe funcionar
sin conexión, así que no se descargan familias. El nombre de la familia se valida contra los
caracteres que cerrarían la regla, para que no se pueda inyectar CSS por ahí.

---

### Tipografía

La interfaz usa **Satoshi**, la familia única del manual de marca. El sistema se construye con peso, no con familias distintas. Satoshi no viene con el sistema operativo: si sus archivos no están en `app/static/fonts/`, la interfaz cae a la familia de interfaz del equipo. Ver `FUENTES.md`:
el sistema debe funcionar sin conexión. Se puede cambiar en Administración → Apariencia, entre
las familias ya instaladas en el sistema operativo.

Las cifras van en monoespaciada tabular para que los importes y los códigos se alineen en
columna al compararlos.

### Contraste

Todas las combinaciones de color y texto superan el mínimo de 4.5:1, salvo el contador de
avisos (4.35), donde se conserva el rojo de marca exacto y se compensa con negrita. Hay una
hoja de muestra en `/muestra-paleta.html` con la paleta, los chips, los botones y el medidor,
para revisarlos sin recorrer el sistema.

**Toda cifra va en monoespaciada con cifras tabulares**, porque los códigos, scores e
importes son asientos que deben alinearse en columna al compararlos.

**El mapa de calor muestra los factores de la escala en los ejes**, no solo las etiquetas. El
número de cada celda es el producto de su fila por su columna, de modo que la aritmética
de la escala queda a la vista: se ve, mirando la cuadrícula, por qué la fila de
probabilidad alta supera el umbral de 80 en casi todo su recorrido.

---

## El riesgo de seguridad de la información se valora por el activo

**Un riesgo SI no se valora en dinero.** El impacto económico es propio del riesgo
operacional y del de continuidad del negocio; un riesgo de seguridad se valora por el daño al
activo que afecta.

Consecuencias, todas aplicadas por el sistema:

| | RO y CN | SI |
|---|---|---|
| Impacto estimado en soles | Se pide | **Se rechaza** |
| Activo de información afectado | No aplica | **Obligatorio** |
| Exposición económica | Se calcula | No se calcula |
| Score y criticidad | Probabilidad × impacto | Igual |

**El impacto se ancla en la dimensión comprometida**, no en la criticidad general del activo.
Si el riesgo compromete la confidencialidad, el impacto se lee de la confidencialidad del
activo, no de una disponibilidad alta que el riesgo no toca. Si afecta a varios activos, manda
el más expuesto en esa dimensión.

El sistema **sugiere** el nivel y no lo impone: el analista puede apartarse, pero entonces la
ficha lo señala —«registrado 2 · el inventario sugiere 4»— junto con qué revisar. Eso mantiene
el juicio del analista sin permitir que la matriz y el inventario se contradigan en silencio.

En la exposición del portafolio solo suman RO y CN, que es coherente: el apetito de pérdida se
expresa en soles y los riesgos SI no aportan un importe. Pero sí cuentan en el reparto por
criticidad, en el mapa de calor y en la valoración frente al apetito por score.

### La criticidad de un activo es el máximo de sus dimensiones

`criticidad = MAX(confidencialidad, integridad, disponibilidad)`

Se toma el máximo y no el promedio. Es conservador a propósito, porque una sola dimensión comprometida basta para producir un
incidente grave: un activo con confidencialidad 5 e integridad y disponibilidad 2 es **Muy
alta**, no «Baja» como daría el promedio.

---

## El nombre de la metodología es un parámetro

**El membrete no lo muestra.** La barra superior lleva la entidad y «Sistema de Gestión de
Riesgos», y nada más: la referencia metodológica vive en Administración → Metodología, que es
donde alguien la busca cuando la necesita, y en la portada de los reportes. En una barra que se
ve en todas las pantallas solo estorba.

### Cambiar un valor por defecto no alcanza para una base ya creada

Es un error fácil de cometer y costó una entrega. La siembra de parámetros es idempotente y
**solo escribe los que faltan**, así que corregir el valor por defecto en el código no toca la
fila que ya existe: una instalación en marcha conserva el texto antiguo indefinidamente. Fue
exactamente lo que pasó con la referencia metodológica —se corrigió en el código y siguió
apareciendo en pantalla— porque la base se había sembrado antes.

Ahora hay una tabla de **valores obsoletos** que se revisa en cada arranque. El reemplazo es
conservador: solo actúa si el valor guardado coincide **exactamente** con uno de los conocidos
como obsoletos. Si la entidad lo personalizó, su texto se respeta.



Ninguna pantalla, reporte ni plantilla menciona un documento de origen. El texto que aparece en el
membrete y en la portada de los documentos sale del parámetro `metodologia`, con el valor
neutro «Gestión de Riesgo Operacional · ISO 31000:2018» de fábrica. Cada entidad pone la
referencia que le corresponda.

Lo que queda fijo en el código es **la mecánica del cálculo** —probabilidad por impacto,
solidez de diseño y ejecución, residual sobre inherente— que es práctica común de riesgo
operacional y no de una metodología en particular. Los valores con que se aplica son
todos parámetros.

---

## Escalas de valoración editables

Las escalas de probabilidad e impacto **no son constantes del código**: se editan en
Administración → Escalas de valoración, porque cada entidad usa su propia
progresión de factores.

| Preset | Factores | Score máximo |
|---|---|---|
| Geométrica amplia | 1, 2, 4, 16, 32 · 1, 5, 10, 15, 26 | 832 |
| Lineal 1 a 5 | 1, 2, 3, 4, 5 | 25 |
| Geométrica suave | 1, 2, 4, 8, 16 | 256 |

Se editan la etiqueta, el factor y el criterio de cada nivel. **La cantidad de niveles es
fija en cinco**: la cuadrícula del mapa de calor, las validaciones de entrada y las
plantillas de importación están construidas sobre cinco, así que cambiarla no es un
parámetro sino una modificación de alcance mayor.

**La validación que importa es la monotonía.** Si el factor del nivel 4 no supera al del 3,
subir la probabilidad de un riesgo *bajaría* su score y toda la matriz dejaría de tener
sentido sin que nada avisara. El sistema lo rechaza con esa explicación.

Hay simulación previa —revalora la matriz sin guardar— y al aplicar se recalcula todo y
queda asentado con los factores anteriores y los nuevos. El score máximo se **calcula** de
las escalas y ya no es el 832 fijo que estaba escrito en el código: al cambiar a una escala
lineal, los umbrales 10/20/80 dejan de tener sentido porque 80 pasa a ser inalcanzable, y la
respuesta lo advierte.

---

## Cómo se encadenan riesgo, control y plan

La jerarquía del sistema no es una convención de pantallas: está impuesta por el modelo.

```
Riesgo  R-OPE-001
  └── Control  C-OPE-001.1        mitiga el riesgo; su código deriva de él
        └── Plan de acción  PA-001    corrige la debilidad del control
```

**Un control siempre pertenece a un riesgo.** No existe un control suelto: su código se
deriva del riesgo que mitiga (`C-OPE-001.1`, `C-OPE-001.2`) y su evaluación es lo que produce
el riesgo residual de ese riesgo y de ningún otro.

**Un plan corrige la debilidad de un control**, y el riesgo se deriva del control. No se
piden las dos cosas: si se indican ambas y no coinciden, el sistema lo rechaza explicando
que el control pertenece a otro riesgo. La ruta natural del alta es
`POST /api/controles/{id}/planes`.

**La única excepción** es el plan cuya acción consiste en *crear un control que todavía no
existe*: no hay control al que asociarlo, así que se cuelga del riesgo con
`POST /api/planes` indicando `riesgo_id`. En los listados esos planes se distinguen con la
etiqueta «control nuevo», y su origen queda como «Evaluación de riesgos» en lugar de
«Debilidad de control».

Un plan sin control ni riesgo se rechaza: no habría forma de saber qué está tratando.

### Dónde se dan de alta

Cada pantalla permite crear lo que le corresponde, pidiendo el vínculo en el formulario:

| Pantalla | Botón | Qué pide primero |
|---|---|---|
| Riesgos | Registrar un riesgo | — |
| Controles | Registrar un control | El riesgo que mitiga |
| Planes | Registrar un plan | El control que corrige, o el riesgo si la acción es crear un control |
| Controles (por fila) | Plan | Nada: el control ya está determinado |
| Ficha del riesgo | Agregar control · Agregar plan | El plan pregunta sobre cuál de los controles del riesgo |

---

## Evidencia documental

Se pueden adjuntar documentos a los controles, planes de acción, eventos de pérdida,
riesgos, revisiones de seguimiento e indicadores. Es lo que convierte una evaluación en algo
demostrable: sin el acta de arqueo adjunta, la evaluación del control afirma que opera pero
no lo prueba.

| Dónde | Cómo se llega |
|---|---|
| Control | Botón **Evidencia** en la lista de controles y en la ficha del riesgo; también desde el diálogo de evaluación |
| Plan de acción | Botón **Evidencia** en la lista de planes y en la ficha del riesgo |
| Evento de pérdida | Botón **Evidencia** en la lista de eventos |
| Riesgo | Pestaña **Evidencia** de su ficha |
| Cobertura | *Administración → Evidencia documental* |

**Límite de 20 MB por archivo**, ajustable con `MAX_UPLOAD_MB` en el `.env`. Se admiten PDF,
imágenes, documentos de Office, CSV, TXT, correos (.msg, .eml), ZIP, XML y firmas .p7s.

### Cómo se protege la carga

**El nombre que envía el navegador nunca construye la ruta en disco.** Se guarda para
mostrarlo y proponerlo al descargar, pero el archivo se almacena con un identificador que
genera el sistema. Un nombre como `../../../.env.pdf` no puede escapar de la carpeta porque
nunca llega a tocar el sistema de archivos.

**Se valida por extensión y por firma del contenido.** Solo se aceptan los tipos de la lista
blanca; si los primeros bytes no corresponden a la extensión declarada, el archivo se guarda
pero la respuesta lo advierte.

**El tamaño se controla mientras se escribe**, no por lo que declara el cliente, y si se
excede el límite el archivo parcial se borra del disco.

**Cada archivo lleva su hash SHA-256**, calculado al guardar. El botón *Verificar* lo
recalcula sobre el archivo almacenado y lo compara: es lo que permite demostrar ante una
auditoría que la evidencia no se alteró. La verificación queda asentada.

**Al retirar un documento, el asiento de auditoría conserva su nombre y su hash**, de modo
que la pista siga mostrando qué evidencia existió y quién la quitó.

**Los permisos se derivan de la entidad**, sin un permiso propio de evidencias: quien puede
evaluar un control puede adjuntar su respaldo, y quien solo puede consultarlo solo puede
descargarlo.

### Cobertura documental

`/api/evidencias/cobertura` señala dónde falta respaldo: controles evaluados sin ningún
adjunto, planes cerrados sin acta y eventos cerrados sin sustento. Son los tres puntos que
una auditoría revisa primero.

---

## Importación

Ocho plantillas de Excel, que se descargan vacías y se cargan llenas. Cada una trae **tres
hojas**: los datos por llenar, las instrucciones columna por columna, y los valores admitidos
con los códigos que ya existen en el sistema.

| # | Plantilla | Requiere antes |
|---|---|---|
| 1 | Áreas | — |
| 2 | Procesos | Áreas |
| 3 | Riesgos | Procesos |
| 4 | Controles | Riesgos |
| 5 | Planes de acción | Controles |
| 6 | Eventos de pérdida | Riesgos |
| 7 | Indicadores | Riesgos |
| 8 | Mediciones de indicadores | Indicadores |

El orden importa porque las referencias van por código: un control necesita su riesgo y un
plan necesita su control. Hay también un **juego completo** en un solo libro, con las ocho
hojas en ese orden, que es lo que conviene para una carga inicial.

### Revisar antes de cargar

El flujo tiene dos pasos separados a propósito:

**Revisar** lee el archivo completo, resuelve las referencias y devuelve el detalle de todo lo
que está mal, con el número de fila del Excel y la columna. **No modifica nada.**

**Aplicar** vuelve a validar y, solo si no queda ningún error, da de alta en **una sola
transacción**. Si una fila falla, se deshace todo.

Esa separación es la decisión central del módulo. Una carga parcial es peor que ninguna: deja
la matriz en un estado que nadie sabe describir, con la mitad de los riesgos cargados y sin
saber cuáles. Desde la interfaz el botón de confirmar solo se habilita cuando la revisión no
encontró ningún problema.

### Lo que no se importa

**Los códigos los genera el sistema.** `R-OPE-001`, `C-OPE-001.1`, `PA-001`, `KRI-01`: no se
escriben en la plantilla. Las columnas de código que sí hay que llenar son las que hacen
referencia a otro registro.

**Los valores calculados tampoco.** Score, criticidad, exposición, solidez, efectividad,
pérdida neta, severidad, semáforo y tendencia los deriva el sistema. Un riesgo importado queda
con exactamente la misma valoración que uno registrado en el formulario, porque
**la importación reutiliza los servicios de cada módulo**, no escribe en la base por su cuenta.

Ese último punto es lo que evita que la importación se convierta en una puerta trasera. Un
riesgo operacional importado sin factor ni categoría de evento se rechaza igual que en el
formulario, y las nueve calificaciones de un control importado propagan el residual al riesgo.

### Tolerancias y límites

- Las columnas se localizan **por su título**, no por su posición: reordenarlas o llenar solo
  las necesarias no rompe la carga.
- Un libro de una sola hoja se acepta aunque tenga otro nombre, que es lo que pasa cuando
  alguien copia los datos a un archivo nuevo.
- La fila de ejemplo de la plantilla lleva una marca y el importador la ignora.
- Hasta 2 000 filas por archivo.
- La importación **crea, no actualiza**. Un código que ya existe se informa como error en vez
  de duplicar o sobrescribir.

---

## Reporte gerencial en Word

Además de la exportación a Excel, el sistema genera un **documento de Word con texto
explicativo**, pensado para revisarlo y darle la forma definitiva antes de presentarlo al
Comité. La diferencia con el Excel es directa: el Excel entrega los datos, este documento
entrega la lectura.

Se arma **por secciones**, así que sirve para un reporte de un solo tema —indicadores,
controles, planes— para uno integral, o para cualquier combinación:

| Sección | Qué reporta |
|---|---|
| Resumen ejecutivo | Lo que exige decisión, en prosa y al principio |
| Perfil de riesgo | Distribución por criticidad, valoración y exposición |
| Matriz de riesgos | El cuadro completo más una lectura de los riesgos severos |
| Ambiente de control | Efectividad, y el cruce de diseño frente a ejecución |
| Planes de acción | En curso, vencidos y cerrados en el periodo |
| Eventos de pérdida | Por categoría, y los que contradicen la matriz |
| Indicadores | Estado, alerta temprana y mediciones del periodo |
| Apetito de pérdida | Consumo del ejercicio frente a lo aprobado |
| Seguimiento | Revisiones del periodo y reevaluaciones atrasadas |
| Metodología | Escalas y calibración con la que se emitió |

Cinco de las diez secciones **se acotan al periodo** —eventos, planes, indicadores,
seguimiento y resumen— porque reportan lo que ocurrió dentro de él. Las demás describen el
estado al cierre, porque un riesgo o un control no «ocurren» dentro de un mes.

### El texto sale de las cifras, no de una plantilla

Esto es lo que distingue el documento de un volcado con encabezados. Los párrafos se redactan
a partir de los datos reales:

- Si no hay planes vencidos, **lo dice explícitamente** en lugar de omitir el tema.
- Si hay un riesgo por encima de la tolerancia, **lo nombra por su código** y enuncia las tres
  salidas posibles: aceptar formalmente, reforzar controles o dejar la actividad.
- Si un indicador está en verde pero deteriorándose, lo presenta como alerta temprana **con su
  recorrido de valores**.
- Si un evento produjo más pérdida que el impacto estimado del riesgo, lo señala como señal de
  que la valoración quedó desactualizada.
- Si la base de eventos está vacía, advierte que **eso no significa ausencia de riesgo**.

Un texto que se escribe igual haya o no hallazgos no sirve para presentar nada, y por eso la
prueba verifica el contenido del texto y no solo que el archivo se genere.

### Forma del documento

Usa **Satoshi**, con el membrete en la tinta casi negra y filete en el rosa de marca
de la entidad. Los encabezados usan
estilos propios de Word, así que la tabla de contenido funciona al insertarla. Las filas de
criticidad van sombreadas con los tonos del semáforo.

Cada documento **deja constancia de la calibración con la que se emitió**, porque un reporte
obtenido con otra calibración no es comparable con este sin advertirlo.

---

## Reportes y exportación

| Reporte | Contenido |
|---|---|
| **Consolidado** | Un libro con portada, resumen, matriz, controles, planes, eventos, indicadores, mediciones, seguimiento y metodología |
| Matriz | 32 columnas: valoración inherente, controles, residual, exposición y ciclo |
| Controles | Las nueve variables de evaluación, con niveles de diseño y ejecución |
| Planes | Compromiso, compromiso original, reprogramaciones, avance y cierre validado |
| Eventos | Pérdida bruta, recuperación, neta, evitada, severidad y causa raíz |
| Indicadores | Umbrales, semáforo vigente, tendencia y próxima medición |
| Mediciones | Serie histórica completa, periodo por periodo |
| Seguimiento | Constancia de las revisiones, con score antes y después |

Cada reporte está disponible en Excel y CSV; el consolidado solo en Excel. El CSV usa punto
y coma como separador y lleva marca de orden de bytes, porque Excel en configuración
regional peruana espera ambas cosas y sin ellas abre todo en una columna y con los acentos
roídos.

Tres criterios que conviene no perder al modificar el módulo:

**El resumen del consolidado son fórmulas, no cifras pegadas.** Usa `COUNTIF` y `SUM` sobre
la hoja Matriz, así que si alguien filtra o corrige una fila los conteos se actualizan
solos. Un resumen con números calculados en Python miente en cuanto alguien toca el libro.

**Cada libro declara con qué calibración se generó.** La misma matriz produce criticidades
distintas según la escala y el factor de mitigación vigentes. Sin esa constancia no se puede
explicar por qué un riesgo figuraba como «Alto» en un reporte y como «Moderado» en otro.

**Solo se usan funciones que cualquier Excel evalúa.** Nada de `XLOOKUP`, `FILTER` ni
`UNIQUE`: se ordena y filtra en Python antes de escribir las celdas.

El **informe para el Comité** (`/api/reportes/informe-comite`) no es un volcado de tablas:
reúne lo que obliga a decidir —riesgos inaceptables, riesgos sin controles evaluados, planes
vencidos y reprogramados, indicadores en rojo, eventos sin causa raíz— junto con la
calibración con la que se obtuvieron esas conclusiones.

---

## Respaldo

**Desde que hay evidencia documental, respaldar la base de datos ya no es suficiente.** Los
archivos viven fuera de ella, así que el respaldo debe incluir las dos cosas:

```
datos\sgr.db          la base de datos
datos\evidencias\     los documentos adjuntos
```

Copiar solo la base deja los registros de evidencia apuntando a archivos que no existen: el
sistema lo detectará al intentar descargarlos o al verificar la integridad, pero los
documentos no se podrán recuperar. Conviene detener el servidor antes de copiar, o al menos
hacerlo cuando nadie esté trabajando.

---

## Roles propios y control de acceso

**Un rol se define por pantallas, no por permisos.** Para cada una de las 14 pantallas se
decide si el perfil no la ve, solo la consulta, o también puede modificar. Una pantalla sin
acceso no aparece en el menú de ese usuario, y en las de solo lectura no se muestra ningún
botón que modifique.

La escritura arrastra la lectura: no tiene sentido poder registrar un riesgo sin poder verlo.
El sistema lo aplica al guardar, así que un rol nunca queda en un estado incoherente.

| Pantalla | Solo lectura | También escritura |
|---|---|---|
| Tablero | Consultar el perfil de riesgo | *(no aplica)* |
| Agenda y seguimiento | Ver pendientes | Registrar revisiones |
| Riesgos | Consultar la matriz | Crear, modificar y dar de baja |
| Aprobación de valoraciones | Ver la matriz | Aprobar valoraciones |
| Controles | Ver el inventario | Crear, modificar y evaluar |
| Planes de acción | Ver los planes | Crear, modificar, reportar avance |
| Cierre de planes | Ver los planes | Validar y cerrar |
| Eventos de pérdida | Ver la base | Registrar y cerrar |
| Indicadores | Ver los indicadores | Definir y medir |
| Reportes | Ver el informe del Comité | Exportar a Excel y CSV |
| Auditoría y actividad | Consultar los registros | *(no aplica)* |
| Catálogos institucionales | Ver áreas y procesos | Administrarlos |
| Usuarios y roles | Ver las cuentas | Crear cuentas y definir roles |
| Parámetros y apetito | Ver la configuración | Cambiar calibración y apetito |

**Los roles base se pueden editar**, y solo dos quedan fuera:

*El rol que administra usuarios y roles.* Se identifica por lo que hace, no por su nombre —que
alguien puede cambiar—. Si se le quitara ese permiso, nadie podría devolvérselo y la única
salida sería borrar la base de datos.

*El rol que el propio usuario tiene.* Es separación de funciones: sin esta regla, cualquiera
con permiso de administrar usuarios podría ampliarse los privilegios editando su perfil, y el
asiento de auditoría mostraría una operación perfectamente autorizada. Quien define un perfil
no puede ser quien lo usa. Para cambiar el suyo, lo pide a otro administrador.

Cualquier rol se puede **duplicar**, incluido el protegido, y la copia sí se edita. La API
informa de cada rol si es editable y por qué no, así que la interfaz no reimplementa las
reglas y no puede desincronizarse de ellas. También se admite definir un rol por permisos
sueltos, para un ajuste fino, y el sistema deduce cómo se ve eso en pantallas.

Cada creación o cambio de rol queda asentado **en palabras**, no como una lista de permisos:
«Escritura en: Eventos de pérdida. Solo lectura en: Riesgos, Controles, Planes de acción».

---

## Registro de actividad

El sistema guarda **dos registros distintos, y los dos hacen falta**:

| | Pista de auditoría | Registro de actividad |
|---|---|---|
| **Responde** | Qué cambió y de qué valor a qué valor | Qué hizo cada persona |
| **Incluye** | Solo modificaciones | También consultas y descargas |
| **Guarda** | El antes y el después de cada campo | La operación, los filtros usados y el resultado |

La diferencia importa: **una fuga de información no deja rastro en la auditoría**, porque no
modifica nada. Quien descarga el inventario completo de controles y se lo lleva no aparece en
ningún asiento de auditoría, pero sí en el registro de actividad.

Cada operación se anota con un nombre legible —«Consultó la matriz de riesgos», «Descargó el
reporte consolidado», «Restableció la contraseña de un usuario»— y no como una ruta, para que
el registro se revise sin ser programador. Se clasifican en siete naturalezas: lectura,
escritura, **descarga**, acceso, seguridad, configuración y sistema.

La descarga se separa de la lectura a propósito: extraer información a un archivo es lo que
permite que salga del sistema. El contador de descargas cuenta solo las completadas; un
intento denegado se registra aparte, porque no extrajo nada.

**Los accesos denegados quedan registrados con el usuario que los intentó**, y un intento de
inicio de sesión fallido no queda anónimo: se anota el nombre que se intentó usar. En la
revisión de una cuenta concreta se ve su reparto por hora del día y las direcciones desde
las que operó, que es lo que permite detectar uso fuera del horario habitual.

### Tres decisiones del módulo

**No se guarda el contenido de lo enviado.** Solo la ruta, los filtros de consulta y el
resultado. Conservar el cuerpo de cada petición duplicaría información sensible —incluidas
contraseñas— en una tabla que se conserva durante meses.

**Se descarta el ruido.** La bandeja de avisos se consulta sola cada dos minutos; anotarlo
llenaría el registro de líneas idénticas y dejaría enterrado lo que importa. La lista de
rutas excluidas es visible desde la propia pantalla. Consultar el registro tampoco se
registra a sí mismo.

**El registro nunca interrumpe una operación.** Si falla al escribir, se traga el error y
deja seguir la petición: un sistema que se cae porque no pudo escribir su bitácora es peor
que uno sin bitácora.

Se configura con `REGISTRO_ACTIVIDAD` y `RETENCION_ACTIVIDAD_DIAS` en el `.env`, y el
vigilante periódico depura solo lo que excede el plazo.

---

## Revisión de seguridad

El sistema pasó por una revisión antes de producción, con herramientas y con ataques.

### Herramientas aplicadas

| Herramienta | Qué cubre | Resultado |
|---|---|---|
| **Bandit** | Análisis estático de seguridad en Python (SAST) | 0 hallazgos de severidad media o alta |
| **pip-audit** | Vulnerabilidades conocidas en las dependencias | Sin vulnerabilidades |
| **Ruff** | Corrección, malas prácticas y reglas de seguridad | Limpio en las reglas de seguridad y de código muerto |
| **`scripts/pentest.py`** | 93 ataques sobre la aplicación en ejecución | Sin hallazgos |

SonarQube requiere un servidor propio, así que su papel lo cubren Bandit y Ruff, que aplican
la misma clase de reglas sobre el código.

### Segunda revisión: hallazgos de una auditoría externa

**La contraseña de instalación servía por API de forma indefinida (CWE-1392).** La dependencia
que exige la contraseña vigente existía en `deps.py` y **no estaba cableada en ningún
endpoint**: la interfaz mostraba el diálogo de cambio obligatorio, pero con `curl` se saltaba.
Ahora la comprobación vive en `usuario_actual`, la dependencia por la que pasa toda la API, y
no endpoint por endpoint: una comprobación que hay que recordar añadir en cada ruta nueva es
una comprobación que tarde o temprano se olvida. Solo se admiten cambiar la contraseña,
consultar la propia sesión y cerrarla.

**El paquete llevaba `.ruff_cache`** con rutas absolutas del entorno donde se construyó. El
`.gitignore` se reescribió cubriendo esa y las demás cachés, `datos/apariencia/`, y los
artefactos de empaquetado.

**`/docs` y `/redoc` no se podían cerrar.** Con `DOCS_HABILITADAS=false` las tres rutas
—incluida `/openapi.json`— devuelven 404. Y `run.py` abría la documentación de la API en el
navegador al arrancar en lugar de la interfaz.

**Un rol propio con `usuario:administrar` podía degradarse** dejando al sistema sin nadie capaz
de administrarlo. Ahora, antes de quitarle ese permiso, se comprueba que quede al menos un
usuario activo que lo conserve por otro rol.

**No había límite de tasa por origen (CWE-307).** El bloqueo por cuenta no impide tantear
muchas cuentas distintas desde el mismo sitio. Se añadió una ventana deslizante configurable
—30 intentos fallidos cada 5 minutos de fábrica— con `Retry-After` en la respuesta. Un ingreso
correcto no consume cuota.

### Segunda vuelta: el resto del informe

**El navegador ya no recibe el token de sesión.** El ingreso lo devolvía en el cuerpo además de
la cookie, y la interfaz lo guardaba en memoria: si alguna vez existiera una inyección, esa
credencial sería alcanzable y la cookie `HttpOnly` no. Ahora el navegador pide `solo_cookie` y
la respuesta omite el token. Los clientes que no son navegador —scripts, la documentación
interactiva, las pruebas— lo siguen recibiendo, porque el encabezado `Authorization` es su
única vía.

**`X-Forwarded-For` solo se respeta con un proxy declarado.** Se hacía caso a esa cabecera
siempre, así que cualquiera podía falsear la dirección que queda en la bitácora de accesos: el
registro que sirve justamente para investigar un incidente. Ahora requiere
`PROXY_CONFIABLE=true`.

**El hash señuelo se calcula cuando se necesita.** Se obtenía al importar el módulo, con la
pimienta de ese instante; si cambiara, dejaría de igualar el costo del hash real y la fuga por
temporización volvería sin que nada avisara. Ahora se recalcula si la pimienta cambia.

**Las dependencias están ancladas a una versión exacta.** Con rangos abiertos, la instalación
de hoy y la de dentro de seis meses pueden traer versiones distintas, y un cambio de
comportamiento en una biblioteca aparecería como un defecto del sistema.

**El volcado de consultas SQL se separó de `DEBUG`.** `DEBUG=true` activaba `echo` en el ORM y
los registros quedaban con los valores de cada consulta. Ahora es `SQL_ECHO`, un interruptor
propio que viene apagado.

### Lo que se corrigió

**Enumeración de usuarios por temporización (CWE-208).** El mensaje de error del ingreso era
genérico, pero si el usuario no existía el sistema rechazaba sin calcular el hash: 7 ms frente
a 184 ms. Eso permitía averiguar qué cuentas existen midiendo el tiempo, sin acertar ninguna
contraseña. Ahora la rama del usuario inexistente verifica contra un hash señuelo, y la
diferencia bajó a 0 ms.

**Pimienta del hash de contraseñas.** `SECRET_KEY` existía en la configuración, la documentación
pedía cambiarla, y **no se usaba en ninguna parte**. Ahora es la pimienta del hash: se mezcla
con cada contraseña antes de derivarla, de modo que quien se lleve una copia de `sgr.db` no
puede intentar contraseñas sin conocerla. Se admite el formato anterior para no romper las
cuentas existentes, y cada hash antiguo se reemplaza en el siguiente ingreso correcto.

**Cabeceras de seguridad.** No había ninguna. Se añadieron `X-Content-Type-Options`,
`X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` y una **política de contenido** que
prohíbe el script incrustado: si alguna pantalla llegara a inyectar marcado, el navegador se
negaría a ejecutarlo.

**Marca Secure de la cookie.** No era configurable, así que detrás de HTTPS la cookie de
sesión habría viajado igual sin exigir cifrado. Ahora es `COOKIE_SECURE` en el `.env`.

**Se retiró la capacidad de asignar HTML en la interfaz.** El constructor de nodos admitía una
opción `html` que asignaba `innerHTML`. Se usaba con literales, pero mientras la opción
existiera bastaba que alguien le pasara un dato para abrir una inyección, y ese error no se
detecta leyendo la pantalla. Ya no existe: todo el texto se asigna con `textContent`.

**Cambiar la contraseña no cerraba las demás sesiones.** Desactivar una cuenta sí lo hacía, y
un administrador restableciendo la clave de otro también, pero cuando un usuario cambiaba su
propia contraseña las sesiones abiertas con la anterior sobrevivían hasta ocho horas. Es
justamente el escenario que motiva un cambio de contraseña: sospechas que alguien la tiene. Ya
se cierran todas, conservando la sesión desde la que se hizo el cambio.

**Saneado de nombres de archivo.** La ubicación en disco nunca dependió del nombre del
navegador, pero el nombre saneado podía conservar secuencias de puntos que después se
devuelven en un encabezado de descarga. Ahora se colapsan.

### Lo que resistió sin cambios

Inyección SQL en los filtros —todo pasa por el ORM y no hay una sola consulta construida con
texto—, travesía de rutas en la carga de archivos, escalada de privilegios desde un perfil de
consulta, referencia directa a objetos de otro usuario, bloqueo por fuerza bruta, invalidación
del token al cerrar sesión, imposición de valores calculados desde la API, y la política de
contraseñas frente a las cuatro claves débiles habituales.

La pista de auditoría no guarda contraseñas ni huellas de sesión, y el registro de actividad
guarda la ruta y los filtros pero nunca el cuerpo de la petición.

### Cuatro falsos positivos que conviene conocer

La primera pasada arrojó once hallazgos y cuatro eran defectos de la propia prueba, no del
sistema. Vale documentarlos porque volverán a aparecer si alguien repite el ejercicio:

- Buscar la subcadena «clave» en la pista de auditoría encuentra `debe_cambiar_clave` y
  `clave_actualizada_en`, que son una marca booleana y una fecha.
- Buscar «clave» en el registro de actividad encuentra **el propio ataque de inyección** que
  el registro capturó. Era el sistema funcionando.
- Un riesgo de probabilidad 1 e impacto 1 tiene valoración «Aceptable» legítimamente; no es
  que la API haya aceptado el valor inyectado.
- El nombre saneado de un archivo puede conservar puntos sin que exista travesía, porque la
  ruta en disco la decide un identificador interno.

---

## Por qué una sesión en el servidor y no un token autocontenido

La sesión es un identificador opaco de 384 bits que se guarda **hasheado** en la base y viaja
en una cookie `HttpOnly` con `SameSite`. También se admite por encabezado `Authorization`, para
scripts y para la documentación interactiva de la API.

No es JWT, y es deliberado:

| | Sesión en el servidor | Token autocontenido en el navegador |
|---|---|---|
| Robo por inyección de script | La cookie `HttpOnly` no es legible por JavaScript | `localStorage` sí lo es: una inyección se lleva el token |
| Revocación inmediata | Se borra la fila y el token muere | Imposible sin una lista de revocados en el servidor |
| Cerrar sesión | Efectivo | Nominal: el token sigue siendo válido hasta que expire |
| Bloquear una cuenta | Efectivo de inmediato | La sesión sobrevive lo que le quede de vigencia |
| Costo | Una consulta por petición | Ninguna |

El argumento a favor del token autocontenido es no consultar la base en cada petición, y tiene
sentido cuando hay muchos servicios que no comparten almacenamiento. Acá hay **un proceso y un
archivo local**: el ahorro es nulo y la pérdida de revocación es real. Para una entidad
supervisada, «bloqueamos la cuenta pero su token funciona ocho horas más» no es una respuesta
aceptable.

Y una lista de tokens revocados en el servidor —que es lo que hace falta para que un JWT sea
revocable— **es una sesión en el servidor**, con más piezas.

Lo que no es antiguo es cómo se transporta: `SameSite` se generalizó entre 2016 y 2019, y la
recomendación vigente de OWASP para aplicaciones de navegador es exactamente esto —un
identificador opaco de sesión en una cookie con `HttpOnly`, `SameSite` y `Secure`—.

### Dónde el framework moderno sí aporta

No en la autenticación, sino en el borde de los datos: la validación declarativa fue lo que
rechazó el `score` inyectado, los importes negativos y los niveles fuera de escala en las
pruebas de intrusión; la inyección de dependencias es la que resuelve los permisos por
operación; y la documentación de la API se genera del propio código, así que no puede quedar
desactualizada.

---

## Zona horaria

El sistema **guarda en UTC y muestra en la hora de la entidad**. Las dos decisiones son
deliberadas y distintas.

Guardar en UTC evita que un cambio de zona altere retroactivamente lo ya registrado: un asiento
de auditoría de hace seis meses sigue apuntando al mismo instante aunque mañana la entidad
opere desde otro país.

Mostrar en la zona configurada —y no en la del equipo de quien mira— importa en una entidad
supervisada: la hora de un asiento de auditoría no puede depender de cómo tenga el reloj el
usuario que abre la pantalla, porque entonces la pantalla y el reporte impreso dirían horas
distintas del mismo hecho.

Se configura con `ZONA_HORARIA` en el `.env`, y viene en `America/Lima` (UTC−5, sin horario de
verano). Se aplica en las pantallas, el reporte de Word, los libros de Excel y las plantillas
de importación.

**El defecto que esto corrigió.** La base guarda instantes UTC sin marca de zona y la API los
devolvía tal cual —`2026-07-28T20:00:00`, sin `Z`—. JavaScript interpreta una cadena de fecha y
hora sin desplazamiento como hora **local**, así que la pantalla mostraba las 20:00 cuando en
Lima eran las 15:00: cinco horas de más. Ahora la interfaz marca esas cadenas como UTC antes de
formatearlas, y lo hace en la zona de la entidad.

`tzdata` es una dependencia obligatoria: en Linux y macOS la base de zonas viene con el
sistema, pero en Windows no.

---

## Un formulario a medio llenar no se pierde por un clic

El diálogo **ya no se cierra al pulsar fuera**. Era la forma más fácil de perder un formulario
a medio llenar: un clic desafortunado en el velo y todo lo escrito desaparecía sin preguntar. Un
cierre accidental que destruye trabajo no es una comodidad.

Las vías de salida son **Cancelar, la cruz y Escape**, y las tres pasan por el mismo guardián:
si hay algo escrito, se pide confirmación antes de descartarlo.

La pregunta se muestra **en el pie del propio diálogo**, no en otro encima. Un diálogo de
confirmación sobre otro obliga a resolver qué pasa si se cierra el de arriba, y la respuesta
nunca es obvia. Así se puede volver a editar sin haber perdido nada.

Se compara el **contenido** del formulario con su estado inicial, no un indicador de «se pulsó
una tecla»: quien escribe algo y lo borra no perdió nada, y preguntarle sería ruido. Y guardar
con éxito cierra sin preguntar, porque ya no hay nada que confirmar.

### Los campos numéricos no imponen precisiones inventadas

Los porcentajes de apetito y tolerancia tenían `step="0.01"`, así que el navegador rechazaba
**0.065** con el mensaje «los dos valores válidos más aproximados son 0.06 y 0.07». La API nunca
tuvo ese límite: lo imponía la interfaz.

Sobre un patrimonio efectivo de decenas de millones, la tercera cifra significativa del apetito
son miles de soles de diferencia. Ahora admiten cualquier decimal.

Los importes en soles conservan `0.01`, que ahí es correcto: son céntimos.

### Y un «null» que se mostraba en pantalla

La vista previa de los límites terminaba con `replaceChildren(..., condicion ? nodo : null)`.
`replaceChildren` **no filtra los valores nulos** como sí hace el ayudante `n()`: convierte el
`null` en un nodo de texto y la palabra «null» aparecía debajo de las cifras.

---

## La política de contenido y lo que la interfaz usa

`prueba_contrato.py` comprueba que la interfaz no use ningún esquema de dirección que la propia
política de seguridad bloquee. Existe porque el caso ocurrió, y de una forma instructiva.

La carga del código QR se cambió de `<img src="/api/mfa/qr.svg">` a `fetch` más
`URL.createObjectURL`, para poder leer el motivo del servidor si fallaba. Eso produce una
dirección `blob:`, y la política admite `'self'` y `data:` pero no `blob:`. El navegador bloqueó
la imagen y apareció el icono de imagen rota.

**Nada en el servidor fallaba.** El endpoint devolvía su SVG correctamente y las pruebas de la
API pasaban. Era la política del propio sistema impidiendo que su interfaz mostrara su propio
recurso.

La corrección **no amplía la política**: se conserva el `fetch` para detectar el fallo y leer el
motivo, y en el caso bueno la imagen se cuelga de la misma dirección, que `'self'` ya admite. Una
segunda petición local no cuesta nada; ampliar `img-src` con `blob:` para toda la aplicación por
una pantalla, sí.

La prueba se verificó al revés: se reintrodujo el defecto a propósito y la comprobación falló
con el mensaje correcto.

---

## La cuenta de la sesión vive en el membrete

El nombre, el perfil y las acciones de la sesión estaban en el pie del menú lateral y ocupaban
**un tercio de su altura** para mostrar algo que no se consulta ni una vez por sesión. Al añadir
la entrada de «Mi cuenta» el bloque pasó a competir por el espacio con las secciones, que sí se
usan todo el tiempo.

Ahora es un **círculo con las iniciales** arriba a la derecha, junto a los avisos, que despliega
el nombre, el perfil, *Mi cuenta* y *Salir*. La información sigue accesible y deja de ocupar
espacio permanente.

El menú se cierra por **tres vías**, y las tres hacen falta: al pulsar fuera —o se queda abierto
estorbando—, con Escape —o no hay salida por teclado— y al elegir una opción —o queda abierto
sobre la pantalla que se acaba de abrir—.

El botón declara `aria-haspopup`, `aria-expanded` y los papeles de menú, para que un lector de
pantalla anuncie que despliega algo en lugar de leer dos letras sin contexto.

---

## La interfaz que se sirve es la que está en el disco

Los archivos de la interfaz se envían con `Cache-Control: no-cache`, que no significa «no
guardes» sino «pregunta antes de usar lo guardado».

Sin esa cabecera el navegador aplica su propia heurística y puede servir una copia guardada sin
consultar al servidor. Para un archivo de código eso es un problema de **corrección**, no de
rendimiento: tras actualizar el sistema, la persona sigue ejecutando la interfaz anterior contra
la API nueva.

**El síntoma no parece un problema de caché**, y por eso cuesta encontrarlo. Una pantalla que
todavía no existía en la copia guardada aparece vacía. Una pestaña nueva no está. Una ruta nueva
«no existe». Y como el armazón HTML y los módulos se guardan por separado, puede pasar con unos
y no con otros, dejando la interfaz a medio actualizar.

Con la marca de versión que el servidor ya enviaba, la respuesta habitual de la revalidación es
un **304 sin cuerpo**. En una instalación local no cuesta nada.

---

## El nombre de usuario no distingue mayúsculas

Un defecto con consecuencia de datos, no solo de comodidad. Antes se podían crear **dos cuentas
distintas** que solo diferían en mayúsculas:

```
crear «Ana.Torres»:  201
crear «ana.torres»:  201  ← dos cuentas con el mismo nombre
ingresar «ANA.TORRES»: 401  ← no entraba en ninguna
```

Dos personas con el mismo nombre en la matriz de auditoría, y nadie sabría cuál hizo qué.

Ahora el nombre se guarda en minúsculas, la búsqueda no distingue, y crear un duplicado por
mayúsculas devuelve 409. **Y al arrancar se normaliza una base ya creada**: es el mismo problema
que tuvieron los parámetros y los permisos de rol, porque cambiar la regla en el código no toca
lo que ya está guardado.

Si al normalizar dos cuentas colisionan, **no se fusionan**. Decidir cuál conserva los permisos y
qué pasa con lo que cada una registró tiene consecuencias, y no corresponde tomar esa decisión en
un arranque silencioso: se informan para que alguien las resuelva.

---

## Restablecimiento de contraseña

Tres vías, y ninguna deja cambiar la contraseña de otro sin demostrar nada.

| Vía | Cuándo sirve |
|---|---|
| **Un administrador la restablece** | Siempre, incluso sin correo configurado |
| **Pedido por correo** | Requiere `SMTP_ENABLED=true` y correo en la cuenta |
| **Por segundo factor** | Requiere verificación en dos pasos activa |

En las tres, la contraseña emitida es **temporal**: caduca en 30 minutos aunque no se use, y al
entrar con ella el sistema veda toda la API salvo cambiarla. Se reutiliza el control que ya
existía para la contraseña de instalación, en lugar de inventar un estado nuevo.

La vigencia se anota en **una tabla propia** porque hacía falta distinguir dos situaciones que
comparten la misma marca de «debe cambiar la contraseña»: la cuenta que un administrador acaba de
crear, cuya contraseña inicial puede esperar a mañana, y la temporal de un restablecimiento, que
viaja por correo y debe caducar pronto.

### Por qué el segundo factor exige los dos códigos

La recuperación por verificación en dos pasos pide el código de la aplicación **y** uno de los de
recuperación en papel.

Con el de la aplicación bastando solo, cualquiera que tenga el teléfono desbloqueado toma la
cuenta: el segundo factor pasaría de ser un segundo factor a ser la credencial única. Pidiendo
además el papel, siguen haciendo falta dos cosas distintas.

**Tiene un costo:** quien perdió el papel y solo tiene el teléfono no se recupera por esta vía. Es
deliberado. La alternativa convierte un robo de dispositivo en una toma de cuenta con permisos de
administración.

### Ninguno de los formularios dice qué cuentas existen

El pedido por correo responde **siempre lo mismo**, exista o no la cuenta y tenga o no dirección.
La recuperación por segundo factor responde **igual** para una cuenta inexistente que para un
código errado: distinguirlas revelaría quién tiene la verificación puesta.

Y hay un límite de tres pedidos cada quince minutos por cuenta, para que nadie llene el buzón de
otra persona con contraseñas temporales.

### Lo que no está verificado

El envío por SMTP **no se ha probado contra un servidor real**. La lógica de envío ya existía en
el módulo de notificaciones y se reutilizó, pero desde el entorno de desarrollo no hay salida a
un servidor de correo. Con `SMTP_ENABLED=false` el sistema **lo dice** en lugar de fallar en
silencio: «el envío de correo no está configurado, así que ningún mensaje sale del sistema».

---

## Carga masiva del mapeo perfil × pantalla

La plantilla **Qué concede cada perfil** carga de una vez el nivel de cada perfil de acceso sobre
cada pantalla de un aplicativo. Una fila por cruce:

```
Aplicativo           | Perfil de acceso | Pantalla                 | Nivel
Sistema de Precios   | CISO             | CONSULTA DE PRECIOS      | Lectura
Sistema de Precios   | CISO             | PARAMETRIZACION DE TASAS | Escritura
```

**Es formato largo y no una rejilla**, al contrario que la plantilla de perfiles del SGR. La razón
es que las pantallas cambian de un aplicativo a otro: una hoja con las pantallas como columnas solo
serviría para un aplicativo, y para el siguiente habría que rehacerla.

Los cruces que **no aparecen** quedan sin acceso, así que solo hacen falta las filas donde el perfil
concede algo. Y volver a cargar con **«Sin acceso»** retira lo concedido: es la forma de corregir
una carga anterior sin tocar el resto.

### La pantalla se resuelve dentro de su aplicativo

El nombre de una pantalla solo es único **dentro** de un aplicativo: dos sistemas pueden tener una
«Parámetros» y no son la misma cosa. Resolverla con el registro genérico de referencias habría
encontrado la del aplicativo equivocado sin que nada avisara.

**Y esa comprobación ocurre al revisar, no al aplicar.** El primer intento validaba la pantalla solo
al escribir, así que la revisión daba por buena una fila que iba a fallar — y una revisión que
promete algo que no cumple es peor que un error. Ahora hay validaciones propias por plantilla para
las reglas que no se pueden expresar como una referencia genérica.

El aviso **lista las pantallas que sí existen** en ese aplicativo, para ver el error de tecleo en el
momento en lugar de ir a buscarlas.

---

## Carga masiva de los perfiles del sistema

Una plantilla **Perfiles del sistema** con una fila por perfil y **una columna por pantalla**. En
cada celda va el nivel: *Sin acceso*, *Solo lectura*, *Registro* o *Lectura y escritura*.

El formato largo —una fila por cada cruce de perfil y pantalla— habría necesitado ciento veintiocho
filas para describir ocho perfiles. Así son ocho, y la hoja se lee como la matriz de accesos que ya
se usa en el sistema.

**Las columnas se generan del registro de pantallas**, no están escritas en la plantilla. Si mañana
se añade una pantalla, la plantilla la trae sin que nadie la añada acá; escribirlas a mano habría
dejado la plantilla desfasada en la primera pantalla nueva.

Tres detalles de uso:

- Una **celda vacía** es «Sin acceso». No hace falta llenar las dieciséis columnas de cada perfil,
  solo aquellas donde concede algo.
- Las pantallas que **no distinguen** registro de escritura no ofrecen esa opción en su columna.
- Se admiten variantes al escribir —«lectura» o «Solo lectura»— porque rechazar una fila por eso
  sería pedantería cuando el sentido es inequívoco. Un nivel que no se entiende sí se rechaza, y
  las demás filas siguen.

La plantilla **crea** perfiles; no modifica los que ya existen. Un nombre repetido se rechaza con
esa explicación, en lugar de sobrescribir un alcance que alguien aprobó.

---

## El detalle al pulsar una fila

Un control, un plan de acción o un evento de pérdida abren su **detalle** al pulsar la fila, con
todos los campos que la tabla no puede mostrar y las acciones que corresponden.

Es un diálogo y no una pantalla propia por una razón concreta: quien revisa una lista quiere ver un
registro y volver, y una ruta nueva obligaría a navegar y regresar **perdiendo los filtros** que
tenía puestos.

### Las acciones se separan por lo que hacen

| Acción | Permiso | Qué es |
|---|---|---|
| Evaluar un control | `control:evaluar` | Registrar una calificación fechada |
| Reportar avance | `plan:avanzar` | Registrar cómo va |
| Cerrar un plan o evento | `plan:validar` / `evento:cerrar` | Cerrar el ciclo |
| **Modificar** | `X:editar` | Cambiar lo ya registrado |

Un perfil con nivel de **registro** ve «Evaluar» y «Reportar avance» pero **no** ve «Modificar».
Sin esa separación, para que alguien pudiera reportar cómo va su plan habría que darle también la
posibilidad de cambiarle el alcance.

Cada acción **cierra el detalle antes de abrir su diálogo**: dos diálogos apilados obligan a
resolver qué pasa al cerrar el de arriba, y la respuesta nunca es obvia.

### Lo que el detalle señala

No es solo una ficha. Un control sin evaluar lo advierte —«el sistema lo cuenta como si no
existiera hasta que alguien lo califique»— y un evento **sin causa raíz** también, porque es el
dato que convierte una pérdida en aprendizaje.

### El evento no tiene «Modificar»

El diálogo de eventos que existe **crea uno nuevo**. Conectarlo al detalle habría registrado otro
evento en lugar de corregir el que se estaba mirando, así que el botón no aparece. Es mejor que
falte que haga algo distinto de lo que dice.

---

## Las referencias de las plantillas admiten código o nombre

Una plantilla que pide el **código** de un catálogo obliga a quien la llena a buscar
equivalencias, que es justo lo que la carga masiva viene a evitar: tiene delante el nombre del
área o del aplicativo, no su código interno.

Y hay catálogos que **no tienen código en absoluto** —los aplicativos, los perfiles del sistema—
así que exigirlo hacía imposible cargar sus pantallas o sus aprobaciones.

Ahora la referencia se resuelve por **código o por nombre**, sin distinguir mayúsculas, en las doce
plantillas a la vez. Si el mismo texto coincidiera con dos registros, el sistema lo dice en lugar
de adivinar.

El aviso cuando no existe menciona las dos formas y remite a la hoja «Valores admitidos», que ya
lista lo que existe.

**Un defecto adicional que salió al probarlo:** el lector no tenía registrados los catálogos
`aplicativo` ni `rol`, así que cualquier plantilla que se refiriera a ellos fallaba al revisar el
archivo — con un error que le llegaba a quien cargaba los datos en lugar de a quien añadió la
plantilla. Hay una comprobación nueva que verifica que los dos registros estén alineados.

---

## Cuatro niveles de acceso, no tres

Entre *solo lectura* y *lectura y escritura* hay un tercer nivel: **registro**.

Añade información sin alterar lo registrado: reporta el avance de su plan, registra la medición de
su indicador, informa un evento de pérdida. Lo que no puede es **cambiar lo que ya está**.

| Nivel | Qué permite |
|---|---|
| Sin acceso | No ve la pantalla |
| Solo lectura | Consulta |
| **Registro** | Añade información sin modificar lo existente |
| Lectura y escritura | Además modifica lo registrado |

Cada nivel arrastra los de abajo: la escritura incluye el registro. Al contrario no, que es la
razón de existir del nivel.

### El defecto que destapó

Reportar el avance de un plan exigía **`plan:editar`**. Para que alguien pudiera decir «cómo va mi
plan» había que darle también la posibilidad de cambiarle el alcance, las fechas y el responsable.
Eran dos cosas distintas bajo el mismo permiso.

Ahora existe `plan:avanzar`, separado. Verificado con un rol de registro:

```
reportar avance:   HTTP 200  ← puede
modificar el plan: HTTP 403  ← no puede
```

Los demás casos ya estaban separados en los permisos —`kri:medir` frente a `kri:editar`,
`control:evaluar` frente a `control:editar`— así que el nivel los agrupa sin inventar nada.

### Y el viaje de ida y vuelta

Al reabrir un rol, el formulario lo muestra **en el nivel con que se creó**. Sin eso, editar un rol
de registro lo habría subido a escritura sin que nadie lo decidiera. El cálculo comprueba de mayor
a menor privilegio y distingue los permisos que solo están en escritura de los que también están
en registro: al revés, quien puede editar aparecería como si solo pudiera registrar.

---

## Comprobar a qué base está conectado el sistema

```
python scripts/revisar_conexion.py
```

«El sistema no usa la base nueva» tiene **cinco causas** que sin mirar dentro no se distinguen, y el
diagnóstico las separa una por una:

| Causa | Lo que dice |
|---|---|
| No existe `.env` | Está usando los valores de fábrica, y el de fábrica es SQLite |
| `.env` sin la línea | «Hay 4 líneas comentadas con DATABASE_URL. Una línea que empieza con # es un comentario: no configura nada» |
| Se editó `.env.example` | Lo advierte: el sistema lee `.env`; el ejemplo solo es plantilla |
| Falta el conector | `pip install pyodbc`, y comprueba también los drivers ODBC del sistema |
| El servidor no responde | El error del motor, y qué revisar en orden |

Si todo está bien, cuenta las tablas y los registros que encuentra. **La contraseña se oculta** en
toda la salida, porque este resultado se pega en tiquetes y en correos.

El membrete de arranque también nombra el motor por lo que es:

```
  Base         SQL Server
               mssql+pyodbc://sgr:••••••@srv-sql:1433/SGR?driver=ODBC+Driver+18…
```

o, si sigue en SQLite, lo dice con su consecuencia: *«archivo local, sin escrituras
concurrentes»*.

> **La línea del `.env.example` está comentada.** Copiar el ejemplo a `.env` no configura ningún
> servidor: hay que descomentar una de las líneas `DATABASE_URL` y ajustarla. El archivo ahora lo
> advierte donde antes solo mostraba el ejemplo.

## Llevar la base a SQL Server

Todo el acceso a datos pasa por SQLAlchemy, así que cambiar de motor es **cambiar una línea**:

```
DATABASE_URL=mssql+pyodbc://usuario:clave@servidor:1433/SGR?driver=ODBC+Driver+18+for+SQL+Server
```

Con autenticación de Windows, `&trusted_connection=yes` en lugar del usuario y la clave. Con
certificado propio, `&TrustServerCertificate=yes`.

El conector **no viene en `requirements.txt`**: `pyodbc` necesita el ODBC Driver 18 instalado en el
sistema operativo, y anclarlo haría fallar la instalación en cualquier equipo que no lo tenga —que
es la mayoría de los equipos donde se prueba.

```
pip install pyodbc
```

### Lo que ya está preparado

| Comprobado | Estado |
|---|---|
| Ninguna columna de texto sin longitud | ✅ SQL Server las rechaza; SQLite las acepta callando |
| Ningún módulo con SQL propio de SQLite | ✅ Los `PRAGMA` viven aislados tras su guarda |
| Tipos usados | ✅ Todos con equivalente directo: `String`→NVARCHAR, `JSON`→NVARCHAR(MAX), `Boolean`→BIT |

Las cuatro comprobaciones están en la suite, así que un `PRAGMA` o un `VARCHAR` sin longitud que
alguien añada mañana falla antes de llegar al servidor.

### Scripts para entregar al DBA

En una empresa el administrador de la base ejecuta scripts y no deja que una aplicación cree tablas
en su servidor. `scripts/generar_sql.py` produce lo que se le puede entregar:

```
python scripts/generar_sql.py
```

| Archivo | Qué trae |
|---|---|
| `00_LEEME.txt` | El orden de ejecución y lo que los scripts no hacen |
| `01_esquema.sql` | Las 39 tablas con claves, restricciones e índices |
| `02_datos.sql` | Los INSERT de lo registrado hoy |

Con `--solo-esquema` se omite el segundo, que es lo que se quiere para una instalación nueva.

**El DDL lo genera SQLAlchemy con el dialecto de SQL Server**, no está escrito a mano: escribirlo
significaría mantener dos definiciones del modelo, y la segunda se desactualiza en el primer cambio
que alguien olvide replicar.

Los dos scripts corren en una transacción con `XACT_ABORT`: cualquier error los aborta completos. Un
esquema a medias o una carga parcial son peores que no haber empezado.

### Tres defectos que solo aparecieron en un SQL Server real

El primer esquema generado **no se pudo ejecutar**. Los tres fallos son del tipo que SQLite acepta
sin protestar, así que ninguna prueba local los habría encontrado.

**Las claves foráneas iban en línea dentro de cada `CREATE TABLE`.** Si una tabla se crea antes que
aquella a la que apunta, SQL Server rechaza la restricción con «references invalid table». Ahora se
añaden al final con `ALTER TABLE`, y el orden deja de importar.

**Iban sin nombre.** SQL Server inventaba uno como `FK_plan_acci__riesg_208CD6FA`, y cuando algo
falla ese mensaje no dice qué restricción es. Las 47 llevan ahora nombre propio:
`FK_supervision__supervisor_id__usuario`.

**Los `GO` intermedios sepultaban la causa.** `GO` no es una instrucción de SQL Server: es una marca
que sqlcmd usa para partir el archivo en lotes. Con un error, la transacción se deshace pero la
ejecución **continúa** con los lotes siguientes, que fallan al no encontrar lo que el rollback
borró. El error que se ve es el último de una cascada, no el primero. Cada script es ahora **un solo
lote**, con un único `GO` al final.

#### Y la causa de fondo: rutas de cascada convergentes

SQL Server rechaza que varias rutas de borrado en cascada lleguen a la misma tabla —error 1785— y
este modelo las tiene: al borrar un riesgo se llega a `plan_accion` por dos caminos, directo y a
través de `kri`. La tabla `supervision` era aún más clara, con dos claves hacia `usuario` ambas en
cascada.

Las 47 restricciones se emiten con `ON DELETE NO ACTION`. **No se pierde nada**: la aplicación borra
los registros dependientes por su cuenta, con `cascade="all, delete-orphan"` en el modelo. La
restricción de la base es la última red, no el mecanismo.

Lo que sí cambia: un `DELETE` directo sobre la base será rechazado en lugar de arrastrar lo
dependiente. Para eso están las pantallas, que comprueban las dependencias antes y explican qué las
bloquea.

Las cuatro condiciones están en la suite, así que un DDL que vuelva a fallar por esto se detecta
antes de llegar al servidor.

### El defecto de codificación que esto destapó

El primer DDL salía con **`VARCHAR`**, y ahí el prefijo `N` de los literales no salva nada: la
conversión ocurre al escribir en la columna. `VARCHAR` guarda un byte por carácter según la página
de códigos del servidor, así que «Créditos» y «Ñandú» **se corrompen al insertarse sin que nada
falle**. Datos malos en silencio, que es el peor tipo de defecto.

Se corrigió en un solo sitio —`app/core/dialecto_mssql.py`— con tres reglas de compilación:

| SQLAlchemy | Antes | Ahora |
|---|---|---|
| `String(n)` | `VARCHAR(n)` | `NVARCHAR(n)` |
| `Text` | `VARCHAR(max)` | `NVARCHAR(MAX)` |
| `DateTime` | `DATETIME` | `DATETIME2` |

En un solo sitio y no en las ciento cincuenta columnas del modelo, por dos razones: cambiarlas una
por una deja la puerta abierta a que la próxima se declare mal, y así **el ajuste vale para los dos
caminos a la vez** —el que crea las tablas desde la aplicación y el que genera el script—. Si solo
se hubiera corregido el generador, los dos habrían producido esquemas distintos y nadie lo habría
notado hasta encontrar datos corruptos.

`DATETIME2` es por precisión: `DATETIME` redondea a incrementos de 3,33 ms, y dos asientos de
auditoría del mismo instante habrían perdido su orden.

La suite comprueba en cada ejecución que no aparezca ningún `VARCHAR` pelado.

### Llevar los datos que ya existen

Cambiar el motor sin llevar lo registrado no sirve de nada. `scripts/migrar_base.py` lo copia:

```
python scripts/migrar_base.py --destino "mssql+pyodbc://…" --revisar
python scripts/migrar_base.py --destino "mssql+pyodbc://…" --aplicar
```

**Crea el esquema** con las definiciones del sistema, así que no hay DDL que escribir ni dos
versiones del modelo que mantener. **Copia en orden de dependencias** —primero las tablas
referenciadas— porque al revés una clave foránea fallaría a media copia. Y **conserva los
identificadores**: la matriz, las asignaciones y las evidencias apuntan a registros por su
identificador, y renumerarlos rompería todas esas referencias.

Si el destino ya tiene tablas del sistema, **se detiene**. Mezclar dos bases es la forma más rápida
de terminar con registros duplicados y nadie sabiendo cuáles son buenos.

### Cuatro cosas que el guion no puede hacer

1. **Copiar `datos/evidencias/`.** Los archivos adjuntos viven en disco, no en la base: sin esa
   carpeta las evidencias quedan referenciadas y ausentes.
2. Copiar `datos/apariencia/` si se personalizó el logo.
3. **Conservar el mismo `SECRET_KEY`.** Es la pimienta de los hashes de contraseña: con otro valor
   ninguna contraseña existente volvería a validar y habría que restablecerlas todas.
4. Ejecutar `scripts/verificar.py` contra la base nueva antes de dar la migración por buena.

### Lo que NO está verificado

**No se ha probado contra un SQL Server real.** La migración se verificó copiando entre dos bases
SQLite —68 registros, la contraseña del administrador seguía validando en la copia— y la auditoría
de tipos y de SQL específico es estática.

Lo que hay que comprobar en el servidor, en este orden: que `--revisar` conecte, que `--aplicar`
cree el esquema sin errores de tipo, y que `verificar.py` pase contra la base nueva. Si algo falla
será en la creación del esquema, y el guion lo dirá con el error del motor.

---

## Responsables de gestión vinculados a cuentas

El campo `responsable` de un plan, un control o un indicador es texto libre. Para documentar está
bien; para **gestionar** no alcanza: la persona no puede entrar y ver qué tiene asignado.

Y hay un fallo silencioso peor: el recordatorio se manda al `correo_responsable`, que **también se
teclea**. Un dedazo ahí y el aviso no llega a nadie sin que nada falle. Al vincular la cuenta, el
correo sale del registro del usuario y ese fallo desaparece.

### Cuando no hay nada, la pantalla explica por qué

Un «no tienes gestiones asignadas» a alguien que sí las tiene es el peor mensaje posible: **no
parece un defecto, parece que el sistema no sirve**.

Así que la pantalla vacía trae el diagnóstico, con los datos del propio sistema:

- **Con qué nombre se compara** — el de la cuenta, que puede no ser el que figura escrito
- Cuántas gestiones no tienen cuenta vinculada
- **Cuáles llevan tu nombre sin estar vinculadas**, una por una
- Los nombres que figuran como responsables y a cuántas gestiones corresponden

Y la causa en una frase: «Hay 3 gestiones cuyo responsable dice *Administrador del SGR*, que es tu
nombre, pero no están vinculadas a tu cuenta. Se registraron antes de que el vínculo automático
existiera».

Eso es lo que le ocurre a cualquiera que actualice: **el enganche vincula al guardar, así que lo
registrado antes no está vinculado**. Se resuelve de una vez en «Vincular responsables», donde el
sistema ya ofrece la cuenta sugerida.

### El vínculo se crea al guardar

Un enganche del ORM lo hace: al guardar cualquier riesgo, control, indicador o plan, si el
responsable coincide con **una** cuenta activa se vincula, y si se cambia a alguien sin cuenta se
desvincula.

Está en el ORM y no en cada endpoint porque esos cuatro modelos se guardan desde catorce sitios
—formularios, importación masiva, reevaluaciones, cierres— y bastaría olvidar uno para que el
defecto volviera por ese camino.

**Hacen falta dos momentos y no uno.** Antes de escribir se sabe *qué* cambió, pero los registros
nuevos no tienen identificador; después de escribir el identificador existe, pero las colecciones
de cambios ya se vaciaron. Mirar solo el segundo momento no encuentra nada: fue exactamente el
defecto del primer intento.

### Se vincula, no se obliga

**No se exige que el responsable tenga cuenta.** Hay responsables que no la tienen: un proveedor
durante una implantación, un área que no usa el SGR, o una jefatura antes de que sistemas cree la
cuenta. Exigirla para registrar un plan empujaría a no registrarlo, y un plan sin registrar es
peor que uno con el responsable en texto.

Cuando hay cuenta se vincula; cuando no, queda el texto y el sistema **cuenta el hueco** en
`/api/asignaciones/huecos`. No es una lista de errores: es la lista de gestiones que **nadie puede
atender desde el sistema**, y saber cuántas son dice si el seguimiento funciona de verdad o solo
está documentado.

Cuando el nombre escrito a mano coincide con una cuenta, el sistema la **sugiere**: es la forma de
vincular lo ya registrado sin volver a teclearlo. Si coincide con más de una persona no sugiere
nada, porque adivinar entre dos es peor que no adivinar.

### La sincronización desde un único sitio

Al vincular, el servicio escribe **el vínculo y el texto** a la vez, desde una sola función. Si
guardara solo el vínculo, el campo de texto seguiría mostrando lo que alguien escribió antes y
habría dos versiones de la verdad.

### Lo que hace que sirva

`/api/mis-pendientes` — lo que cada persona tiene asignado, agrupado por tipo, con lo que vence
primero arriba y lo atrasado distinguido. Sin esta vista, atar la gestión a una cuenta no cambia
nada para quien la tiene que atender.

Se rechaza asignar a una cuenta **desactivada** —produciría una gestión que nadie atiende— y se
avisa cuando la cuenta **no tiene correo**: verá la gestión al entrar, pero no llegará el
recordatorio.

### Modificar sin perder la historia

Riesgos, controles y planes tienen **«Modificar»** en su lista, además de la ficha. Los endpoints
`PATCH` existían desde el principio; lo que faltaba era el botón.

Es distinto de desestimar, **que sigue estando**: un dedazo en el nombre o un responsable
equivocado no debería obligar a retirar el registro y crear otro, porque se perdería su historial
—las evaluaciones de un control, los avances de un plan— que es justamente lo que sostiene la
valoración residual y lo que una revisión mira.

Dos cosas que estos diálogos deliberadamente **no** permiten cambiar:

- Las **calificaciones de diseño y efectividad** de un control. Se registran evaluándolo, con su
  fecha y su evaluador; editarlas desde acá convertiría una evaluación fechada en un campo
  cualquiera.
- El **avance y el cierre** de un plan. Tienen sus propias validaciones y su propio registro.

En la lista de riesgos el botón detiene la propagación del clic, porque la fila entera navega al
detalle: sin eso, pulsarlo abriría la ficha y el diálogo a la vez.

### Las dos pantallas

**Mis pendientes** —la primera entrada del menú, sin permiso asociado— muestra lo que cada persona
tiene a su cargo, agrupado por tipo, con lo atrasado destacado en rojo y los días de retraso. Es la
razón de ser del vínculo: sin ella, atar el responsable a una cuenta no cambia nada para quien
tiene que atender la gestión.

Si alguien no tiene nada asignado, la pantalla lo dice **y explica la causa probable**: que su
nombre esté registrado como texto y no vinculado a su cuenta.

**Vincular responsables** —solo con `plan:editar`— recorre las gestiones cuyo responsable está en
texto libre, muestra la cuenta sugerida cuando el nombre coincide, y permite vincularlas una por
una o **todas las sugeridas de una vez**. Es el camino para lo que ya está registrado, sin
teclearlo de nuevo.

El vinculado en bloque se hace **en serie y no en paralelo**: son escrituras sobre SQLite, que no
admite concurrencia, y una ráfaga produciría bloqueos.

### Los campos que NO se tocaron

`aprobado_por`, `validado_por` y `evaluado_por` registran un acto de alguien que puede no ser una
persona con cuenta —el Comité de Riesgos, un auditor externo— y forzarlos a un usuario sería
confundir dos cosas distintas. Un área y un proceso tienen responsable pero no son tareas que
alguien deba atender, así que tampoco entran.

---

## Detalle y aprobación de los perfiles del sistema

El mismo control de la matriz de accesos, aplicado al **propio SGR**. En Administración →
*Detalle de perfiles*: qué pantallas ve cada perfil, con qué nivel, quién aprobó ese alcance y
quién lo ejecutó.

### La pieza que le da valor: el desvío

Cada aprobación guarda la **instantánea de los permisos** de ese momento. Comparándola con los
actuales, el sistema detecta el perfil al que alguien añadió una pantalla después de aprobarlo.

Sin la instantánea, un perfil modificado se ve exactamente igual que uno intacto, y ese es el
hallazgo que motiva tener el registro. Tres estados:

| Estado | Qué significa |
|---|---|
| **Conforme** | El alcance actual es el aprobado |
| **Sin aprobación** | Nadie documentó quién autorizó su alcance |
| **Cambió tras aprobarse** | Hay permisos que nadie autorizó |

El aviso no acusa: un cambio puede ser legítimo y solo faltarle el registro de la autorización.
Dice qué añadir o retirar y ofrece registrar la modificación.

### Quién aprueba y quién ejecuta

Se piden **por separado**, y cuando coinciden el sistema lo marca —en el panorama, en el reporte y
en la pista de auditoría, esta última en mayúsculas—. Que la misma persona autorice y aplique un
cambio de privilegios es exactamente lo que una revisión de accesos busca detectar.

También se rechaza una ejecución anterior a la aprobación, explicando que si el cambio se aplicó
antes de autorizarlo **eso es lo que hay que documentar**, no una fecha que corregir.

### El perfil administrador queda fuera

Tiene todos los permisos por construcción, así que detallar su alcance es enumerar el sistema
completo y aprobar «todo» no dice nada. Figura como *No aplica*, no como un hueco. De ese perfil
lo que importa es **quién lo tiene**, y eso se ve en la pantalla de usuarios.

El perfil se identifica por lo que hace y no por su nombre: uno llamado «Soporte TI» con permiso
de administrar usuarios es administrativo aunque no se llame así.

### Evidencia, carga masiva y reporte

Cada evento de aprobación admite su **acta o correo** adjunto, con el módulo de evidencias. La
plantilla *Aprobaciones de perfiles* permite cargar de una vez el histórico que ya está en actas.
Y el reporte trae dos hojas: **Alcance** (perfiles × pantallas, para anexar a un acta) y
**Aprobaciones** (la secuencia completa con la columna «Aprueba = ejecuta»).

### Quién lo ve

`usuario:ver` para consultarlo —se añadió a **Auditoría Interna**, porque verificar los
privilegios del sistema es función de la tercera línea— y `usuario:administrar` para registrar
aprobaciones. Revisar y autorizar son funciones distintas.

---

## Matriz de accesos y permisos temporales

Dos instrumentos de revisión de accesos, en Vigilancia. Son distintos de los permisos del propio
SGR: acá se documenta el acceso que las personas tienen en **los sistemas de la entidad** —el
core, el correo, la mesa de dinero— para poder revisarlo y detectar quién tiene más de lo que su
cargo justifica.

### La matriz

Filas = **cargos**. Columnas = **aplicativos**. En cada cruce, el perfil que corresponde.

Las filas son cargos y no personas a propósito: la matriz describe lo que corresponde a una
**posición**, y lo que tenga cada persona se compara contra eso. Si fueran personas, cambiaría con
cada contratación y dejaría de servir como referencia.

**El perfil es un catálogo editable**, no texto libre ni una lista fija. Cada aplicativo nombra
sus perfiles a su manera —«Supervisor», «Aprobador de desembolsos», «Consulta CTS»— así que una
lista cerrada no serviría. Pero con texto libre en cada celda, «Admin», «admin» y «ADMINISTRADOR»
serían tres perfiles distintos y ningún reporte podría agrupar por nivel de privilegio. Se amplía
desde la pantalla, incluso al vuelo mientras se llena la matriz.

Cada perfil se puede marcar como **privilegiado**. Eso permite responder «cuántos cargos tienen
acceso administrativo» sin depender de cómo se llame el perfil en cada sistema.

**La cifra que conviene mirar primero es la cobertura.** Una matriz a medio llenar da una falsa
sensación de control: lo que no aparece no significa «sin acceso», significa «no se revisó». El
resumen la calcula, y además señala los aplicativos donde nadie tiene acceso declarado.

**Borrar una celda no es lo mismo que declarar «Sin acceso».** Borrarla significa que nadie se
pronunció; el perfil «Sin acceso» significa que alguien decidió que no debe tenerlo. En una
revisión, la primera es un hueco y la segunda una decisión.

### Los permisos temporales

Registran las excepciones: una suplencia por vacaciones, un acceso para una migración, un
proveedor durante una implantación. Son accesos concedidos **fuera** de lo que la matriz establece
y que hay que retirar.

Sin este registro se conceden por correo y nadie los revoca, que es una de las observaciones más
repetidas en una revisión de accesos.

La persona se guarda como texto y no como usuario del SGR: el acceso concedido es en **otro**
sistema, y quien lo recibe puede no tener cuenta acá.

**El contraste con la matriz es lo que hace útiles a los dos juntos.** No basta saber que hay
permisos temporales: hay que saber cuáles conceden algo que el cargo no tendría de ordinario,
porque esos son los que importa retirar a tiempo. El sistema los lista y explica en qué consiste
el exceso — «la matriz prevé Consulta para este cargo y el permiso concede Administrador».

### La pantalla de la línea de reporte

En **Administración → Línea de reporte**: quién reporta a quién, cuántos no tienen jefe registrado
—sus atrasos no pueden escalar— y en qué días ocurre el escalamiento según el parámetro vigente.

**Solo administración designa.** Si una persona pudiera elegir a su propio jefe, el escalamiento
sería algo que se puede evitar: bastaría designar a alguien que no vaya a mirar el correo.

| Perfil | Consultar | Designar |
|---|---|---|
| Administración | Sí | **Sí** |
| Auditoría Interna | Sí | No |
| Los demás | No | No |

Auditoría consulta porque necesita verificar que el escalamiento pueda ocurrir; revisar y decidir
son funciones distintas. El panel oculta los botones a quien no puede designar, **y el servidor lo
rechaza igual**: la interfaz no es el control.

En el selector no aparece la propia persona —nadie puede ser su propio jefe, y ofrecerlo para luego
rechazarlo haría perder el tiempo— y se advierte cuando un jefe candidato no tiene correo, porque
sin él el escalamiento no saldría.

### Escalamiento al jefe directo

Un recordatorio que se repite sin llegar a nadie más no consigue nada. Pasado cierto plazo, lo que
mueve una gestión atrasada es que **su jefe se entere**.

Cada usuario puede tener un **jefe directo** registrado, y el aviso de vencimiento lo copia cuando
el atraso alcanza los días configurados.

Los días se ajustan en **Administración → Parámetros → grupo «acceso»**, en `escalamiento_dias`:

| Valor | Qué hace |
|---|---|
| `2` | Copia al jefe al segundo día de atraso |
| `2,5,10` | Insiste escalando: al segundo, al quinto y al décimo |
| `0` | Desactiva el escalamiento |

**No escala todos los días a propósito.** Un aviso diario al jefe deja de leerse en una semana, y
entonces el escalamiento no sirve para nada.

Se rechaza que alguien sea **su propio jefe** —escalarle su propio atraso no informa a nadie— y
que se formen **ciclos**: con «A reporta a B» y «B reporta a A», escalar entraría en un bucle y el
aviso no saldría de esas dos personas. El sistema recorre la cadena hacia arriba para detectarlo.

La relación se guarda en una tabla propia, así que **cambia sin tocar el registro de la persona**,
que es lo que ocurre en una reorganización.

Cuando no se puede escalar, el aviso **dice por qué**: que el encargado es un área y no una
persona, que no tiene jefe registrado, o que el jefe no tiene correo. Un escalamiento que no ocurre
en silencio es peor que no tenerlo.

> **`0` desactiva, no la celda vacía.** Un parámetro en blanco vuelve al valor de fábrica —así
> funciona la lectura de parámetros en todo el sistema— así que dejarlo vacío no desactivaba nada
> y el escalamiento seguía ocurriendo sin que nadie entendiera por qué.

### El aviso va a quien retira el acceso

El recordatorio de vencimiento iba a quien figura en el permiso, que normalmente es **quien lo
aprobó** —una gerencia— y no quien lo retira. Retirar un acceso lo hace mesa de ayuda,
infraestructura o el área que administra el aplicativo: si el aviso no les llega, el acceso sigue
vigente aunque el sistema haya avisado a alguien.

Cada permiso designa su **encargado del retiro**, que puede ser **un área o una persona**, porque
en la práctica es una de las dos: «que lo vea infraestructura» o «que lo haga Rosa». Al elegir el
tipo, la lista se llena de las áreas registradas o de las cuentas del sistema.

Se guarda la **referencia y no el correo copiado**: si el área cambia de responsable o la persona
de correo, el aviso sigue llegando sin que nadie actualice cada permiso.

| Situación | A dónde va el aviso |
|---|---|
| Encargado designado con correo | A ese correo |
| Encargado sin correo | Solo a la bandeja, y el aviso lo dice |
| Sin encargado | Al responsable del aplicativo, y el aviso lo señala |

El mensaje incluye **a cargo de quién está el retiro**, y cuando nadie lo está, lo advierte: un
permiso sin encargado es un acceso que nadie va a retirar.

El encargado se designa al conceder el permiso o después, sobre uno que ya existe.

### Los avisos van por el motor que ya existía

Dos reglas nuevas junto a las de planes e indicadores, en lugar de un vigilante paralelo:

| Regla | Cuándo |
|---|---|
| `permiso_por_vencer` | 7 días antes del vencimiento · Advertencia |
| `permiso_vencido` | Al pasar el plazo sin revocarse · **Crítica** |

Revocar exige **constancia**: el acceso se retira en el aplicativo y esto solo lo documenta. Sin
decir quién lo hizo y con qué ticket, la anotación no prueba nada. La auditoría anota además
cuántos días se excedió el plazo.

### Carga masiva

Dos plantillas nuevas —**Cargos** y **Aplicativos**— sobre la misma maquinaria de importación que
ya existía, con su revisión previa y su carga en una sola transacción.

### El sustento del acceso

Conceder un acceso temporal y cambiar lo que la matriz establece para un cargo nacen de una
autorización, que casi siempre es un correo. Ese documento **se adjunta**, reutilizando el módulo
de evidencias que ya existía —con su hash, su validación de formato y su límite de tamaño— en
lugar de un mecanismo paralelo.

Sin poder adjuntarlo, el registro dice qué se decidió pero **no prueba que alguien lo haya
autorizado**, y en una revisión de accesos eso es precisamente lo que se pide.

**No se bloquea el registro sin sustento.** Exigir el archivo en el momento de crear el permiso
empujaría a no registrarlo: el correo puede llegar después, o estar en un buzón que la persona no
tiene a mano. En lugar de bloquear, la falta **se hace visible**:

- Columna propia en la tabla, con el botón en rojo cuando falta
- Contada en el resumen, separando el total de los vigentes
- Marcada como **FALTA** en el reporte, con la celda resaltada

Es el mismo criterio que el sistema usa con los controles sin evidencia: no impedir el registro,
pero no dejar que el hueco pase inadvertido.

### La pantalla

La rejilla deja **fijas la primera columna y la cabecera**. Con treinta aplicativos, al
desplazarse a la derecha se pierde de vista de qué cargo es la fila, y sin ese dato la matriz no
se puede leer.

En una celda estrecha el nombre del perfil no cabe —«Aprobador de desembolsos» son veinticuatro
caracteres— así que se recorta y el completo va en el título, junto con la observación y quién lo
aprobó. Los perfiles privilegiados llevan marca visual: es lo que se busca al revisar una matriz,
y no debería depender de leer cada celda.

Cuatro pestañas: **Matriz**, **Permisos temporales**, **Excepciones** y **Cargos y aplicativos**.

### Qué concede cada perfil, pantalla por pantalla

La matriz dice «el Cajero tiene perfil *Usuario* en el core». Esa frase **no permite juzgar si el
acceso es adecuado**: hay que saber qué permite el perfil *Usuario*. Sin este nivel, aprobar una
matriz es aprobar nombres de perfiles cuyo contenido nadie documentó.

En la pestaña *Qué concede cada perfil* se registran las **pantallas de cada aplicativo** y se
detalla el nivel de cada perfil sobre cada una:

```
Sistema de Créditos (crítico)
Perfil    Consulta   Parámetros *
CISO         L            E
Cobertura 100 % · 1 pantalla sensible · 1 escritura sobre sensibles
```

`L` es solo lectura, `E` lectura y escritura, vacío sin acceso.

Las pantallas pertenecen a un aplicativo, no son globales: «Parámetros» del core y «Parámetros»
del correo son cosas distintas aunque se llamen igual, y el sistema admite el mismo nombre en
aplicativos distintos.

**Las pantallas sensibles se marcan** —aquellas cuyo uso indebido tiene consecuencia directa:
aprobar un desembolso, modificar una tasa, cerrar un periodo— y una **escritura sobre una pantalla
sensible se resalta**. Es lo que conviene revisar primero.

La rejilla solo muestra los perfiles que **aplican a ese aplicativo**: los que la matriz usa ahí,
más los que ya tienen alguna pantalla mapeada. Mostrar el catálogo completo la llenaría de
perfiles que no vienen al caso.

Se arma por aplicativo y no en una rejilla global porque una tabla que juntara las pantallas de
todos los sistemas tendría la mayoría de celdas vacías **por definición**, no por falta de
información.

### Renombrar, desactivar y eliminar

Recursos humanos cambia la denominación de los puestos, así que **los cargos y los aplicativos se
editan**. Renombrar no rompe nada: el identificador no cambia, y la matriz y los permisos siguen
apuntando al mismo cargo, con su histórico de lo aprobado.

Hay tres operaciones y conviene no confundirlas:

| | Cuándo | Qué pasa |
|---|---|---|
| **Renombrar** | Cambió la denominación del puesto | Todo se conserva |
| **Desactivar** | El puesto dejó de existir | Sale de la matriz vigente; el histórico queda |
| **Eliminar** | Se tecleó por error | Solo si nada depende de él |

Los **perfiles de acceso** también se renombran y se eliminan, pero **no se desactivan**: o están
en el catálogo o no. Desactivar uno dejaría celdas de la matriz apuntando a un perfil que ya no se
puede elegir, que es un estado peor que no tenerlo.

Las **pantallas de un aplicativo** sí se borran en cascada con sus asignaciones de perfil, al
contrario que los cargos: una asignación sobre una pantalla que ya no existe no documenta nada.

Antes de eliminar se consulta qué depende del registro. Si tiene accesos declarados o permisos
asociados, se rechaza explicando que lo que corresponde es desactivarlo: borrar se llevaría por
delante lo aprobado.

### El detalle de un permiso

Al pulsar una fila se abre el detalle con lo que la tabla no puede mostrar: **quién lo solicitó,
quién lo aprobó, quién registró el retiro y con qué constancia**, cuándo se registró, los días que
se excedió del plazo, y el contraste con lo que la matriz prevé para el cargo.

Son las preguntas que se hacen al revisar un acceso, y estaban en la base sin forma de
consultarlas.

### El sustento del cargo

Además del permiso y de la celda, **el cargo admite sustento**: la descripción de puesto aprobada
o el correo de recursos humanos que define sus funciones. Es lo que justifica los accesos que la
matriz le asigna.

### El reporte

`GET /api/accesos/reporte.xlsx` — un libro con tres hojas: la matriz con la cabecera girada y los
paneles fijos, los permisos temporales con los **días de exceso** calculados, y las excepciones.

Es un libro propio y no una hoja del consolidado, por dos razones. De uso: el destinatario de este
reporte es quien revisa accesos, y no le sirve recibirlo dentro de veinte hojas sobre riesgos
operacionales. De riesgo: el consolidado es una función larga con fórmulas encadenadas entre
hojas, y añadirle piezas tiene más probabilidad de romper algo que de aportar.

### Quién lo ve

`acceso:ver` para Auditoría Interna y Alta Dirección; `acceso:administrar` para el Gestor de
Riesgos y Administración. Un perfil de consulta **no lo ve**: la matriz dice dónde están los
privilegios de la entidad.

---

## Segundo factor de autenticación

Verificación en dos pasos con aplicación autenticadora: Microsoft Authenticator, Google
Authenticator, Authy, 1Password, Bitwarden o cualquiera que siga el estándar.

**El algoritmo TOTP se implementa con la biblioteca estándar**, no con una dependencia. Son
cuarenta líneas, el RFC 6238 no deja ambigüedad, y trae vectores de prueba oficiales que la
suite comprueba en cada ejecución: se verifica contra la especificación, no contra lo que este
código produzca. Una implementación consistente consigo misma pero equivocada generaría códigos
que ninguna aplicación reconoce. La única dependencia añadida es `qrcode`, para el código QR, y
si falta el sistema sigue funcionando ofreciendo escribir la clave a mano.

El secreto vive en **una tabla propia** y no en columnas de `usuario`: es una credencial, se
revoca y se regenera sin tocar la cuenta, y quien consulte la tabla de usuarios no la tiene
delante. Como tabla nueva, se crea al arrancar sin migración.

### Cuatro decisiones

**Generar el secreto no activa el factor.** Queda pendiente hasta que la persona escriba un
código válido, lo que demuestra que la aplicación quedó bien configurada. Sin ese paso, un error
al escanear el QR dejaría a alguien fuera de su propia cuenta sin forma de entrar.

**Un código no se puede usar dos veces.** Un código TOTP vale treinta segundos, así que quien lo
viera —por encima del hombro, en una captura compartida— podría usarlo en esa ventana. Se guarda
el contador del último aceptado y no se admite ninguno igual o anterior.

**Se toleran treinta segundos de desfase, no más.** Los relojes de los teléfonos se desvían y
rechazar un código correcto por eso genera llamadas al área de sistemas. Verificado: ±30 s se
aceptan, ±60 s no.

**Ocho códigos de recuperación, guardados como hash.** Se muestran una sola vez, con la
advertencia antes de la lista. Ni un administrador puede volver a leerlos. Sin caracteres que se
confundan al leerlos a mano —cero y O, uno y I y L—, porque se apuntan en papel y se teclean
cuando alguien ya se quedó fuera.

### El ingreso pasa a tener dos pasos

El primer paso valida la contraseña y **no emite sesión ni cookie**: devuelve un testigo de un
solo uso, con tres minutos de vida, que ata el segundo paso al primero. Sin ese testigo,
cualquiera podría saltarse la contraseña enviando un nombre y un código.

Un código errado **no consume el testigo**: quien se equivoca al teclear reintenta sin volver a
escribir la contraseña. Un testigo usado sí se consume.

Que la respuesta del primer paso revele que la cuenta tiene segundo factor no es una fuga: para
llegar ahí hubo que acertar la contraseña.

En la interfaz, el panel de ingreso **se transforma** en lugar de abrirse un diálogo. En ese
punto la contraseña ya se validó pero no hay sesión, así que un diálogo cerrable con Escape
dejaría la pantalla sin salida, y uno no cerrable atraparía a quien se equivocó de cuenta.

### Control administrativo

En Administración → *Verificación en dos pasos*: qué cuentas lo tienen activo, cuántos códigos
de recuperación les quedan, cuándo lo usaron por última vez, y la **revocación**.

La revocación existe para el caso que ocurre de verdad: alguien cambió de teléfono o lo perdió y
ya gastó sus códigos. Sin ella, la única salida sería intervenir la base de datos.

Exige un **motivo**, cierra las sesiones abiertas de esa cuenta —si el dispositivo se perdió,
una sesión abierta desde él no debe seguir viva— y queda en la pista de auditoría con el nombre
de quien la hizo. Eso importa: revocar un segundo factor es exactamente el movimiento que
alguien haría para tomar una cuenta ajena.

**Entrar con un código de recuperación también se anota**, y en mayúsculas: significa que la
persona no tuvo acceso a su aplicación autenticadora.

Cada persona configura y retira el suyo desde **Mi cuenta**, sin permiso especial.

---

## Sesión e intentos de acceso

Cinco controles, **editables desde el sistema** en Administración → Parámetros → grupo
«acceso». El `.env` solo aporta el valor de partida la primera vez; a partir de ahí manda lo
guardado, y **el cambio surte efecto en la operación siguiente sin reiniciar nada**.

| Parámetro | De fábrica | Qué hace |
|---|---|---|
| `inactividad_minutos` | **5** | Cierra la sesión tras ese tiempo sin actividad. `0` lo desactiva |
| `max_intentos_fallidos` | **3** | Bloquea la cuenta en ese intento fallido |
| `bloqueo_minutos` | 15 | Cuánto dura el bloqueo |
| `sesion_maxima_minutos` | 480 | Tope absoluto de una sesión, aunque se use |
| `login_max_por_origen` | 30 | Intentos fallidos por dirección antes de frenar |

Verificado que el cambio es inmediato: con la inactividad en 5 minutos una sesión de 7 minutos
recibe 401; cambiado a 20, la misma situación devuelve 200; con 0, diez horas de ocio no la
cierran. Y el bloqueo pasa de saltar en el tercer intento a saltar en el sexto.

### Por qué se lee en cada uso y no se guarda en memoria

Un valor cacheado obligaría a reiniciar el sistema para que un cambio tuviera efecto, que es
justamente lo que se quería evitar. El costo es una consulta sobre una tabla de treinta filas por
operación de acceso.

Los dos contadores que viven en memoria —el límite por origen y el bloqueo simulado de cuentas
inexistentes— se construyen al importar el módulo, así que se **ajustan en cada intento**. Sin
eso, las cuentas inexistentes seguirían la política antigua y las reales la nueva, y esa
diferencia de comportamiento volvería a delatar cuáles existen: el oráculo que se cerró al
igualar los mensajes.

### Los tres controles originales

| Parámetro | De fábrica | Qué hace |
|---|---|---|
| `INACTIVIDAD_MINUTOS` | **5** | Cierra la sesión tras ese tiempo sin actividad |
| `MAX_INTENTOS_FALLIDOS` | **3** | Bloquea la cuenta en ese intento fallido |
| `BLOQUEO_MINUTOS` | 15 | Cuánto dura el bloqueo |
| `TOKEN_MINUTES` | 480 | Tope absoluto de una sesión, aunque se use |

### El sondeo automático no cuenta como actividad

La interfaz refresca la campana de avisos cada dos minutos por su cuenta. Si eso contara como
actividad, **una pantalla abierta mantendría la sesión viva indefinidamente** y el cierre por
inactividad no serviría para nada.

El refresco se marca con la cabecera `X-Sondeo-Automatico` y el servidor no renueva la marca de
actividad para esas peticiones. Verificado: tras un sondeo la sesión sigue ociosa desde cuatro
minutos; tras una operación real, desde cero.

Al expirar, **la sesión se revoca**, no solo se rechaza la petición: el token no vuelve a
servir. Y la interfaz dice **por qué** se cerró, porque «la sesión expiró» sin explicación
parece un fallo del sistema y no una medida deliberada.

La marca de actividad se escribe como máximo una vez cada treinta segundos, para no escribir en
la base en cada petición sin que el resultado cambie.

### Enumeración de usuarios: el texto delataba lo que el tiempo ocultaba

Al bajar el bloqueo a tres intentos apareció un hallazgo que llevaba ahí desde el principio y
que la medición de tiempos no podía ver:

```
EXISTENTE:    «Usuario o contraseña incorrectos. Te quedan 2 intentos…»
INEXISTENTE:  «Usuario o contraseña incorrectos.»
```

El contador de intentos restantes solo podía calcularse para una cuenta real, así que **el texto
revelaba en el primer intento si el usuario existía**. El sistema igualaba escrupulosamente el
tiempo de respuesta con un hash señuelo mientras el mensaje daba la respuesta gratis.

La corrección tiene dos partes. Un **bloqueo simulado** en memoria reproduce la secuencia
completa para cuentas inexistentes: mismo contador descendente, mismo bloqueo al agotarlo,
mismos códigos de estado. Y el aviso de cuenta bloqueada **dejó de contar los minutos
restantes**: los dos caminos arrancan su cuenta atrás en instantes distintos, y una diferencia
de milisegundos bastaba para que uno dijera «14 minutos» y el otro «15». Ahora enuncia la regla
—«el bloqueo dura 15 minutos desde el último intento fallido»—, que es igual de útil para quien
se quedó fuera y no delata nada.

Verificado en los cuatro intentos: `401=401 · 401=401 · 403=403 · 403=403`.

### Una lección sobre la prueba de temporización

Bajar el límite a tres intentos **rompió la prueba que medía la fuga por temporización**, y el
motivo importa: al tercer fallo la cuenta se bloquea, el sistema responde sin calcular ningún
hash —7 ms frente a 150— y la prueba acabó midiendo la rama del bloqueo en lugar de la de
verificación. Reportó una fuga de 140 ms que no existía.

Ahora la prueba limpia los contadores entre repeticiones y calienta el señuelo antes de medir.
Diferencia: **0 ms**.

---

## Del tablero al detalle

Las cinco cifras del tablero **llevan al listado que las explica**, ya acotado a lo que cada
una cuenta:

| Cifra | Destino |
|---|---|
| Riesgos inaceptables | La matriz filtrada por valoración inaceptable |
| Sin controles evaluados | La matriz filtrada por riesgos sin residual calculable |
| Planes vencidos | Los planes vencidos, o los abiertos si no hay ninguno vencido |
| Indicadores en rojo | Los indicadores cuya última medición superó el umbral rojo |
| Apetito consumido | Los eventos de pérdida, que son el origen de la cifra |

Y las filas de sus dos tablas abren el detalle: un indicador va a su ficha, y un plan va a la
ficha del riesgo que trata, donde aparece con sus avances y junto al control que corrige.

**Por qué importa:** una cifra que invita a pulsarse y no lleva a ninguna parte es peor que una
cifra sin más, porque quien la pulsa supone que la pantalla está rota. Cuando la cifra es cero y
no hay nada que mirar, la tarjeta se queda quieta a propósito.

### Cómo funciona

La dirección admite filtros —`#/riesgos?valoracion=Inaceptable`—, el enrutador los separa antes
de resolver la ruta y los entrega a la pantalla como un objeto. Los tres listados los aplican
encima de sus filtros propios.

Las tarjetas se construyen como **enlaces** y no como recuadros con un manejador de clic,
porque un enlace ya trae de fábrica lo que hace falta: se alcanza con el tabulador, responde al
intro, muestra el destino en la barra de estado y se puede abrir en otra pestaña.

Cuando un listado llega acotado, **lo dice**: aparece una franja con el criterio aplicado y un
botón para quitarlo. Sin eso, el usuario ve una lista corta sin saber por qué faltan registros.

---

## Retirar un registro: desestimar o eliminar

Son dos operaciones distintas y el sistema no las confunde, porque una es de gestión y la otra
de corrección.

| | Desestimar | Eliminar |
|---|---|---|
| Qué hace | Aparta de la gestión, deja el registro en el histórico | Borra la fila y libera el código |
| Para qué | Una decisión de gestión: el riesgo ya no aplica, el control se retiró | Un error de tecleo |
| Quién | Cualquier perfil con el permiso del módulo | **Solo administración** |
| Exige | Motivo, quién aprobó, fecha, acta | Que nada dependa del registro |
| Reversible | Sí | No |

### Desestimar

Exige un **sustento de al menos veinte caracteres**, quién lo aprobó —normalmente el Comité de
Riesgos—, la fecha de la aprobación, que no puede ser futura, y opcionalmente la referencia del
acta. El registro queda inactivo pero sigue existiendo: aparece en el histórico, en la
auditoría y en el registro de desestimados.

El mínimo de veinte caracteres no es capricho. «Ya no aplica» no permite reconstruir la
decisión seis meses después, cuando alguien pregunte por qué ese riesgo salió de la matriz.

Las constancias viven en **una tabla propia** y no como columnas en cada modelo, por dos
razones. La práctica: añadir columnas a una base ya creada exigiría una migración, y una tabla
nueva la crea el sistema al arrancar sin tocar lo existente. La de fondo: así se puede
responder «qué se desestimó este año y con qué respaldo» de una sola consulta, en vez de
recorrer cinco módulos.

**Desestimar un control recalcula el riesgo residual de inmediato.** Es el efecto que más
importa: sin ese recálculo la matriz seguiría mostrando una mitigación que ya no está en pie.

### Eliminar

Existe para un caso: el registro se creó por equivocación y consumió un correlativo. **El
borrado es físico a propósito**, porque es lo único que devuelve el código a la numeración: con
una baja lógica la fila seguiría ocupándolo y el siguiente registro saltaría al número
siguiente.

Tres garantías:

**Nunca borra algo con dependencias.** Un riesgo con controles, un control con evaluación o un
indicador con mediciones no se elimina: eso ya no es un tecleo, es información que alguien
construyó encima. El rechazo dice qué depende del registro y que lo que corresponde es
desestimarlo.

**El código vuelve a estar disponible.** Verificado: se elimina `R-OPE-001` y el siguiente
riesgo registrado vuelve a tomar `R-OPE-001`.

**Queda constancia.** La pista de auditoría vive en otra tabla, así que sobrevive al borrado con
un retrato de lo eliminado: qué código era, qué decía y cuándo se había creado. Conviene saber
que SQLite **también reasigna el identificador interno**, no solo el correlativo; por eso el
asiento guarda ese retrato y no solo una referencia numérica.

### Cómo lo expresa cada modelo

Los cinco no lo marcan igual, y la irregularidad está concentrada en una tabla del servicio en
lugar de repartida en condiciones:

| Registro | Cómo se marca el retiro |
|---|---|
| Riesgo, indicador | Marca de inactivo |
| Control | Marca de inactivo, y estado «Obsoleto» |
| Plan de acción | Estado «Cancelado», con el motivo en su conclusión |
| Evento de pérdida | Estado «Descartado» |

Un plan y un evento tienen un ciclo de vida con estados, donde «cancelado» o «descartado» dice
más que una marca de inactivo. **Un evento de pérdida nunca se borra por esta vía**: se
descarta. Un evento que desaparece de una base que alimenta el reporte regulatorio es peor que
uno marcado como descartado, porque el segundo se puede explicar.

**Un plan cerrado no se devuelve a la gestión.** Reabrirlo borraría el hecho de que se cumplió;
si hace falta volver a intervenir, se registra un plan nuevo.

---

## Seguridad de acceso

- Contraseñas con **PBKDF2-HMAC-SHA256**, 240 000 iteraciones y sal por usuario.
- Sesiones como **tokens opacos** guardados por huella SHA-256: se pueden revocar de
  inmediato (cierre de sesión, bloqueo, restablecimiento de clave).
- **Bloqueo temporal** tras 5 intentos fallidos, configurable.
- **Política de contraseñas:** longitud mínima, mayúsculas, minúsculas, dígitos, símbolos,
  sin repeticiones ni palabras institucionales; vigencia de 90 días.
- **Bitácora de accesos** con intentos exitosos y fallidos, IP y agente.
- **Pista de auditoría** con valores antes y después de cada cambio; las contraseñas
  nunca se copian a la pista.

### Roles base

| Rol | Alcance |
|---|---|
| Administrador | Control total, incluidos usuarios y parámetros |
| Gestor de Riesgos | Segunda línea: matriz, controles, planes, eventos, KRI |
| Responsable de Proceso | Primera línea: registro y reporte de su ámbito |
| Auditoría Interna | Tercera línea: lectura y pista de auditoría |
| Alta Dirección | Tableros, reportes, aprobación y validación |
| Consulta | Solo lectura |

Los permisos son granulares (`riesgo:crear`, `control:evaluar`, `plan:validar`, …), 33 en
total. Los roles base no se pueden alterar; se crean roles propios a partir de ellos.

---

## Vigilancia de vencimientos

Al arrancar, el sistema levanta un hilo en segundo plano que evalúa periódicamente ocho
reglas y emite avisos a la bandeja interna. No requiere instalar ningún servicio: el
intervalo se define con `SCHEDULER_INTERVAL_MIN` y se desactiva con `SCHEDULER_ENABLED=false`.

| Regla | Condición |
|---|---|
| `plan_por_vencer` | Plan abierto cuyo compromiso vence dentro de la antelación configurada |
| `plan_vencido` | Plan que superó su fecha de compromiso sin cerrarse |
| `kri_en_rojo` | Indicador cuya última medición supera el umbral rojo |
| `kri_sin_medir` | Indicador sin medición en la periodicidad prevista |
| `riesgo_reevaluacion_vencida` | Riesgo con reevaluación atrasada o próxima |
| `riesgo_sin_controles` | Riesgo alto o muy alto sin controles evaluados |
| `control_evaluacion_vencida` | Control que superó su fecha de reevaluación |
| `evento_sin_causa_raiz` | Evento abierto sin análisis de causa raíz |

Las reglas son datos, no código: antelación, destinatarios y vigencia se ajustan desde
`/api/notificaciones/reglas`. Un aviso ya emitido no se repite durante varios días, para
que la bandeja siga siendo útil. El envío por correo es opcional: si el SMTP no está
configurado, el aviso queda igualmente registrado en la bandeja.

Se puede forzar una pasada en cualquier momento con
`POST /api/notificaciones/vigilancia/ejecutar`, útil en el cierre de mes.

---

## Estado del desarrollo

| Fase | Contenido | Estado |
|---|---|---|
| 1 | Núcleo, modelo de datos, acceso, catálogos, auditoría, metodología | **Completa** |
| 2 | Riesgos, controles y planes de acción | **Completa** |
| 3 | Eventos de pérdida, KRI, seguimiento, notificaciones | **Completa** |
| 4 | Interfaz web | **Completa** |
| 5 | Reportes y exportación a Excel | **Completa** |

El modelo de datos de las cinco fases ya está creado, de modo que las fases siguientes
solo agregan lógica y rutas sobre tablas existentes: no habrá migraciones destructivas.

---

## Nota sobre el orden de las rutas

FastAPI resuelve las rutas **en orden de declaración**, así que una ruta literal debe
declararse antes que una con parámetro en la misma posición. `/api/controles/mapa-calor`
tiene que ir antes de `/api/controles/{control_id}`, y `/api/evidencias/archivo/{id}` antes
de `/api/evidencias/{entidad}/{entidad_id}`. Si se declara al revés, la ruta literal queda
inalcanzable y el síntoma es confuso: un error de validación que dice que «mapa-calor» no es
un número entero. Ocurrió dos veces durante el desarrollo; ambas están anotadas en el código
donde importa.

---

## Nota de rendimiento

Las relaciones del modelo usan carga anticipada solo donde la API serializa la colección
(controles y planes de un riesgo, subprocesos de un proceso, mediciones de un indicador,
roles de un usuario). Las referencias del hijo hacia su padre usan carga diferida a
propósito: combinarlas con las colecciones del padre genera ciclos de carga que multiplican
las consultas de forma explosiva. Conviene mantener ese criterio al agregar relaciones
nuevas — una sola referencia `lazy="joined"` de vuelta al padre bastó para llevar el mapa
de calor de 0,02 a 48 segundos con apenas cuatro riesgos.

---

## Apetito de pérdida

El sistema maneja **dos límites distintos**, y conviene no confundirlos porque responden
preguntas diferentes:

| | Apetito por score | Apetito de pérdida |
|---|---|---|
| **Qué mide** | Cada riesgo de la matriz | El conjunto, en un ejercicio |
| **Unidad** | Score residual | Soles de pérdida acumulada |
| **Dónde se ajusta** | Administración → Calibración | Administración → Apetito de pérdida |
| **Cada cuánto cambia** | Rara vez | Cada año |

El apetito de pérdida lo aprueba el Comité de Riesgos como un **porcentaje del patrimonio
efectivo al cierre del año**. Tanto la base como los porcentajes son editables, y **se
declara una fila por ejercicio** en lugar de sobrescribir un parámetro:

```
2025   base S/ 165 000 000   apetito 0.45 % = S/ 742 500    tolerancia 0.65 % = S/ 1 072 500
2026   base S/ 192 400 000   apetito 0.45 % = S/ 865 800    tolerancia 0.65 % = S/ 1 250 600
```

**Por qué una fila por año y no un parámetro.** La pérdida de un ejercicio se mide contra el
apetito de ese ejercicio. Si el valor se sobrescribiera, una revisión posterior no podría
explicar por qué una pérdida de 2025 se consideró aceptable cuando ocurrió: la estaría
comparando contra el límite de 2026. Cada declaración conserva su base, sus porcentajes,
quién la aprobó y el acta de la sesión.

**Los montos en soles no se declaran, se derivan.** Si el patrimonio efectivo se rectifica
tras el cierre auditado, basta corregir el monto base y los dos límites se recalculan. El
formulario muestra las cifras resultantes mientras se escribe.

**El consumo es lo que se lleva a la sesión.** `/api/apetito/consumo` contrasta la pérdida
acumulada del ejercicio contra los dos límites y devuelve el porcentaje consumido, el margen
restante y qué corresponde hacer:

| Situación | Qué implica |
|---|---|
| Dentro del apetito | No requiere decisión del Comité |
| Sobre el apetito | Informar al Comité y reforzar los controles de los riesgos que se materializan |
| Sobre la tolerancia | Excede el límite aprobado; exige decisión formal |

La regla de vigilancia `perdida_sobre_apetito` emite un aviso cuando se cruza cualquiera de
los dos umbrales, sin repetirlo en cada pasada. El consumo aparece también en el tablero, en
la portada del reporte consolidado, en la hoja de metodología y en el informe del Comité.

**Validaciones:** el apetito no puede superar la tolerancia, los porcentajes deben estar
entre 0 y 100, el monto base debe ser positivo y no puede haber dos declaraciones del mismo
ejercicio.

---

## Calibración metodológica

Hay cuatro decisiones que el sistema **no toma por la entidad**, porque son
política de riesgo y no programación. Ambas son parámetros con efecto real, se ajustan en
*Administración → Calibración* y cada cambio revalora la matriz completa dejando constancia
en la pista de auditoría.

### 1. Lectura de la escala de criticidad

Los umbrales 10 / 20 / 80 admiten dos lecturas:

| Modo | Score | Qué implica |
|---|---|---|
| `factores` | producto de los factores de la escala, hasta **832** | Lectura más directa. Matriz severa: con el umbral muy alto en 80, la fila de probabilidad alta cae en «Muy alto» en casi todo su recorrido. |
| `normalizada` | producto de los niveles, hasta **25** | La matriz 5×5 habitual. Los umbrales 10/20/80 pierden sentido y hay que bajarlos; el preset sugerido usa 4 / 9 / 16. |

El valor de fábrica es `factores`, que es la lectura más directa de los umbrales.

### 2. Cómo se combinan varios controles sobre un mismo riesgo

**Ninguna norma prescribe una fórmula.** Ni el Reglamento para la Gestión del Riesgo
Operacional (Res. SBS 2116-2009), ni el Reglamento para la Gestión de la Seguridad de la
Información y la Ciberseguridad (Res. SBS 504-2021), ni COSO. Lo que aportan son principios,
y de ellos salen los tres modos que el sistema admite:

| Modo | Fórmula | Consecuencia |
|---|---|---|
| **`capas`** *(recomendado)* | `1 − Π(1 − solidez_i)` | Defensa en profundidad. Un control débil siempre aporta algo y **nunca perjudica**; cada control adicional aporta menos que el anterior |
| `promedio` | media de las solideces | Media simple. **Documentar honestamente un control débil empeora el residual**, así que premia ocultar controles |
| `mejor` | solo el más sólido | El más conservador: asume que los demás no aportan aseguramiento independiente |

El modo `capas` es el criterio de defensa en profundidad de NIST y de la familia ISO/IEC
27000, que es el marco de referencia que invoca la Res. SBS 504-2021 en sus considerandos.
COSO lo sostiene por dos vías: su Principio 10 pide seleccionar «una combinación de tipos de
actividades de control» —lo que solo tiene sentido si la combinación aporta más que cada
parte—, y su tratamiento de deficiencias admite que un control compensatorio mitigue a otro,
que es composición y no promedio.

El valor de fábrica pasó a `capas`. Con `promedio`, un riesgo al que se le agregaba un
control débil subía de residual 120 a 165; ahora se queda en 120.

### 3. El tipo de control determina sobre qué actúa

Un control **preventivo** evita que el evento ocurra: actúa sobre la **probabilidad**. Uno
**detectivo** no lo evita, lo descubre: limita el daño que alcanza a producirse antes de ser
advertido, así que actúa sobre el **impacto**. Uno **correctivo** actúa después, reduciendo la
consecuencia: también sobre el impacto.

Es la clasificación de COSO y de la práctica de riesgo operacional. Tratar los tres como si
redujeran lo mismo sobreestima la mitigación: un arqueo de caja no impide el faltante, solo lo
descubre.

Se activa con `efecto_por_tipo_control`, y viene activo de fábrica. Desactivado, todos los
controles reducen la probabilidad, que es la lectura más directa metodológico.

El tope del factor de mitigación se aplica al efecto **total** sobre el score, no a cada
dimensión por separado: así «factor 0.5» sigue significando exactamente lo mismo —los
controles pueden eliminar hasta la mitad del riesgo— sin importar cómo se reparta.

### 4. Alcance máximo de la mitigación por controles

`factor_mitigacion` es la proporción de la probabilidad que un control perfecto puede
eliminar, entre 0 y 1:

| Valor | Efecto sobre un inherente de 240 |
|---|---|
| `0.5` | Residual 120 — sigue siendo «Muy alto». Es la lectura más directa, y significa que casi ningún riesgo alto puede llegar a residual aceptable. |
| `0.75` | Residual 60 |
| `1.0` | Residual 0 — un control perfecto anula el riesgo residual |

El valor de fábrica es `0.5`.

### Simular antes de decidir

`POST /api/catalogos/calibracion/simular` responde, riesgo por riesgo, la criticidad
vigente y la que resultaría con otra calibración, más el conteo de los que cambiarían de
clasificación o de valoración. **No modifica nada.** En la interfaz es la misma pantalla:
se elige la escala, se mueve el factor de mitigación y el efecto aparece de inmediato; el
botón de aplicar solo actúa cuando el Comité resuelve.

Un valor incoherente se rechaza al guardar: un modo de escala inexistente, un factor de
mitigación fuera de `[0, 1]` o un umbral no numérico.

