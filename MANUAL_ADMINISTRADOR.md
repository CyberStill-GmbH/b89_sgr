# Manual de administrador — SGR
### Sistema de Gestión de Riesgos · B89 Payments S.A.C.

Para quien **administra** el sistema: cuentas, perfiles, catálogos, metodología, avisos y
auditoría.

Este manual cubre solo lo que un administrador ve de más. Las pantallas de trabajo —riesgos,
controles, planes, eventos, indicadores— están en el `MANUAL_USUARIO.md`, y también las usas.

---

## Índice

1. [Qué significa ser administrador acá](#1--qué-significa-ser-administrador-acá)
2. [Administración: las diecisiete pestañas](#2--administración-las-diecisiete-pestañas)
3. [Usuarios](#3--usuarios)
4. [Roles y accesos](#4--roles-y-accesos)
5. [Directorio corporativo (Entra ID)](#5--directorio-corporativo-entra-id)
6. [Verificación en dos pasos](#6--verificación-en-dos-pasos)
7. [Detalle de perfiles y Línea de reporte](#7--detalle-de-perfiles-y-línea-de-reporte)
8. [Catálogos: Áreas, Procesos, Activos](#8--catálogos-áreas-procesos-activos)
9. [Metodología](#9--metodología)
10. [Calibración](#10--calibración)
11. [Apetito de pérdida](#11--apetito-de-pérdida)
12. [Parámetros](#12--parámetros)
13. [Vigilancia y correo](#13--vigilancia-y-correo)
14. [Evidencia documental](#14--evidencia-documental)
15. [Importar](#15--importar)
16. [Apariencia](#16--apariencia)
17. [Auditoría](#17--auditoría)
18. [Tareas periódicas](#18--tareas-periódicas)
19. [Cuando algo falla](#19--cuando-algo-falla)

---

## 1 · Qué significa ser administrador acá

Tienes el rol **Administrador**, con los 39 permisos del sistema. Tres cosas que conviene tener
claras desde el principio:

**Tu cuenta es el respaldo de todo.** Si es una cuenta local —y debería serlo— entra con
contraseña propia y **no depende de Azure**. Es la que permite entrar si el directorio no
responde, el secreto vence o alguien borra el grupo. El sistema no te deja vincularla al
directorio, precisamente por eso.

**Nada de lo que hagas es invisible.** Cada operación tuya queda en la pista de auditoría, con
tu nombre. Es correcto: quien tiene todos los permisos es sobre quien más importa que haya
rastro.

**Nunca dejes una sola cuenta administradora.** El sistema impide desactivar la última cuenta
capaz de administrar, pero no puede impedir que la persona se vaya de vacaciones. Ten un
suplente designado.

---

## 2 · Administración: las diecisiete pestañas

`Gobierno → Administración`. Las pestañas que ves dependen de tus permisos:

| Pestaña | Requiere | Para qué |
|---|---|---|
| Áreas | catálogos | Estructura organizacional |
| Procesos | catálogos | Mapa de procesos |
| Activos de información | catálogos | Inventario de activos |
| Verificación en dos pasos | usuarios | Estado del 2FA por cuenta |
| Detalle de perfiles | usuarios | Qué ve cada perfil, pantalla por pantalla |
| Línea de reporte | usuarios | Quién reporta a quién |
| Usuarios | usuarios | Cuentas |
| Roles y accesos | usuarios | Perfiles y sus permisos |
| Directorio corporativo | usuarios | Conexión con Entra ID |
| Importar | catálogos | Carga masiva desde Excel |
| Apariencia | catálogos | Logo, colores, membrete |
| Apetito de pérdida | catálogos | Lo aprobado por el Comité |
| Calibración | configuración | Cómo se calcula el riesgo |
| Metodología | configuración | Escalas de probabilidad e impacto |
| Parámetros | configuración | Seguridad, sesiones, avisos |
| Evidencia documental | controles | Registros cerrados sin sustento |
| Vigilancia | reportes | Correo y reglas de aviso |

---

## 3 · Usuarios

`Administración → Usuarios`

La lista completa de cuentas: usuario, nombre, correo, área, perfiles, estado y último acceso.

### Crear una cuenta local

Botón **Nuevo usuario**. Se usa para quien **no está en el directorio corporativo**: auditores
externos, consultores, contratistas.

| Campo | Nota |
|---|---|
| **Usuario** | El nombre con el que entra. No se puede cambiar después. |
| **Nombre** | Como aparecerá en la pista de auditoría |
| **Correo** | **Ponlo siempre.** Sin correo, esa persona no recibe ningún aviso, y el sistema no puede avisarle nada. |
| **Área** | Para los filtros y reportes |
| **Contraseña inicial** | De tránsito. Marca «debe cambiarla» |
| **Roles** | Ver la sección siguiente |

### Acciones sobre una cuenta

- **Editar** — nombre, correo, área, perfiles.
- **Restablecer contraseña** — genera una temporal. Si la cuenta tiene correo, se la envía; si
  no, la muestra una sola vez.
- **Desactivar** — cierra sus sesiones abiertas de inmediato y le impide entrar. **No se
  borran cuentas**: su historial y su rastro de auditoría tienen que conservarse.

> Una cuenta del directorio corporativo **no tiene contraseña acá**, y el sistema rechaza
> restablecérsela. Su contraseña la administra Microsoft. Si necesita pasar a contraseña local,
> hay que desvincularla desde Directorio corporativo.

---

## 4 · Roles y accesos

`Administración → Roles y accesos`

Un rol es un conjunto de permisos. Vienen seis definidos:

| Rol | Permisos | Para quién |
|---|---|---|
| **Consulta** | 8 | Solo lectura |
| **Alta Dirección** | 12 | Tableros, reportes, perfil de riesgo |
| **Auditoría Interna** | 12 | Lectura completa + pista de auditoría |
| **Responsable de Proceso** | 18 | Primera línea: registra lo de su ámbito |
| **Gestor de Riesgos** | 29 | Segunda línea: administra la matriz |
| **Administrador** | 39 | Todo |

Puedes crear roles propios combinando permisos. Los 39 permisos están agrupados por módulo, cada
uno con su descripción.

**Al asignar perfiles, dos criterios:**

1. **El de menor alcance que sirva.** Es más fácil ampliar un permiso que explicar en una
   auditoría por qué alguien podía aprobar valoraciones.
2. **Separa quien ejecuta de quien valida.** `plan:validar` no debería estar en el mismo perfil
   que `plan:avanzar`: quien cierra un plan no debería ser quien lo ejecutó.

---

## 5 · Directorio corporativo (Entra ID)

`Administración → Directorio corporativo`

La conexión con Microsoft Entra ID. La puesta en marcha completa está en `MANUAL_AZURE.md`; acá
va la operación del día a día.

### Las tres garantías

- **Solo el grupo, nunca el inquilino.** El sistema lee únicamente los miembros de un grupo. No
  puede enumerar el directorio completo.
- **Las cuentas locales son intocables.** La sincronización solo escribe sobre cuentas de origen
  «entra». Tu cuenta administradora queda fuera de su alcance por construcción.
- **Nunca se queda sin administrador.** Antes de desactivar una cuenta con permiso de administrar
  usuarios, comprueba que quede otra activa.

### Las secciones

**Estado de la conexión** — el semáforo, cuántas cuentas hay de cada origen, y —en naranja— las
**cuentas que esperan un perfil**.

**Conexión con Entra ID** — inquilino, aplicación y grupo. El secreto no se escribe acá: va en el
archivo `.env`. Incluye un buscador de grupo por nombre y el botón **Probar conexión**.

**¿Por qué esta persona no puede entrar?** — escribes un correo y el sistema te dice qué grupo
está leyendo, cuántos miembros tiene, si esa persona está, y si su cuenta está habilitada.
Distingue las tres causas que producen el mismo síntoma.

**Cómo entran las personas del grupo** — qué pasa cuando alguien sale del grupo, si se crea la
cuenta al primer ingreso, si se refrescan los datos, y si se exige el segundo factor propio.

**Sincronizar el grupo** — el botón es **Ver qué cambiaría**, no «Sincronizar». Muestra la lista
completa de altas, bajas y conflictos **sin escribir nada**. Solo después aparece «Aplicar».

**Cuentas por procedencia** — las del directorio y las locales, con su perfil. Desde acá:
**Asignar perfil**, **Vincular a Entra ID** y **Volver a local**.

### El paso manual que no se puede saltar

**Las cuentas del directorio nacen sin perfil.** Estar en un grupo de Azure prueba que la persona
trabaja en la entidad; no dice qué puede hacer en la matriz de riesgos. Son dos decisiones y las
toman dos personas distintas.

Después de cada sincronización, revisa el aviso naranja y asigna los perfiles. Mientras tanto,
esas personas entran y ven una pantalla que les explica que falta ese trámite.

### Crear las cuentas antes de que la gente entre

**Es el flujo recomendado en la puesta en marcha.** Crea las cuentas a mano en Usuarios, con el
**correo corporativo de cada persona**, y repártele riesgos, controles y planes desde el primer
día. Cuando esas personas entren con Microsoft, el sistema las reconoce y adopta su cuenta:
conservan sus perfiles, sus asignaciones y su historial.

No hay que esperar a que nadie inicie sesión para poder asignarle trabajo.

**El correo es lo que hace que funcione.** El sistema compara el correo de la cuenta local con
el de la identidad de Entra:

| Situación | Qué hace |
|---|---|
| Mismo correo | **Vincula** automáticamente. Es la misma persona |
| La cuenta local no tiene correo y el usuario coincide | **Vincula**. No hay con qué contradecir la coincidencia |
| Correo **distinto** | **Conflicto**: no toca nada. Coincidir de nombre puede ser casualidad, y apropiarse de esa cuenta le daría a alguien el historial de otra |

Al vincularse, la contraseña local deja de servir. No es un efecto colateral: mientras la
conserve, sacar a la persona del grupo en Azure no le cerraría el acceso, y el control estaría
en otro sitio del que la entidad cree.

La cuenta de administración de respaldo nunca se vincula, aunque coincida.

### Conflictos que quedan

Los que salen con **correo distinto**. Se resuelven con **Vincular a Entra ID**, pegando el
Object ID de esa persona, después de confirmar que efectivamente es la misma.

---

## 6 · Verificación en dos pasos

`Administración → Verificación en dos pasos`

Qué cuentas tienen 2FA activo y cuáles no. Puedes **restablecerlo** para alguien que perdió su
teléfono y agotó los códigos de respaldo.

Restablecerlo **no lo activa**: deja a la persona en condiciones de volver a configurarlo desde
su cuenta. Queda registrado en la pista de auditoría.

> Las cuentas del directorio ya pasan por el segundo factor de Microsoft. El 2FA propio del SGR
> se les puede exigir además —es una casilla en Directorio corporativo— y viene exigido de
> fábrica: un control activo no debería desaparecer sin que alguien lo decida.

---

## 7 · Detalle de perfiles y Línea de reporte

**Detalle de perfiles** muestra, pantalla por pantalla, qué alcanza cada perfil, con su historial
de aprobación. Es el documento que se entrega cuando una revisión pregunta «¿quién puede hacer
qué?».

**Línea de reporte** define quién reporta a quién. No es decorativo: cuando un pendiente se pasa
de la fecha, el sistema **escala el aviso al jefe directo** según el parámetro
`escalamiento_dias`. Sin la línea de reporte cargada, ese escalamiento no ocurre.

---

## 8 · Catálogos: Áreas, Procesos, Activos

Los tres tienen **buscador** arriba de la lista, igual que el resto de pantallas de listado del
sistema: filtra por cualquier dato de la fila —no solo la primera columna— y no distingue
tildes ni mayúsculas, así que «captacion» encuentra «Captación». También se exportan desde Gobierno → Reportes.

### Dar de baja o eliminar

Son dos cosas distintas y conviene no confundirlas.

| | Qué hace | Cuándo usarlo | Quién |
|---|---|---|---|
| **Dar de baja** | Lo oculta de los listados y conserva su historial | Algo que la entidad usó y dejó de usar | Quien administra catálogos |
| **Eliminar** | Lo borra de la base. No se puede deshacer | Algo que nunca debió existir: un código mal escrito, una fila duplicada de una importación | **Solo Administrador** |

**Eliminar solo aparece para el perfil Administrador.** `catalogo:administrar` lo tiene también
Gestor de Riesgos, y borrar de la base no es atribución de la segunda línea de defensa. Los
demás perfiles ven el registro y no el botón.

**El sistema se niega si algo lo referencia**, y dice qué y cuántos:

> No se puede eliminar «Operaciones» porque está en uso.
> Lo referencian: 3 procesos, 1 cuenta de usuario.

Eliminarlo dejaría esos registros apuntando a algo que ya no existe. Si dejó de usarse, dale de
baja: conserva el historial, que es lo que puede pedir una revisión de la SBS.

Los tres son la base sobre la que se apoya todo lo demás. **Cárgalos antes que la matriz**: un
riesgo necesita un proceso y un área que ya existan.

- **Áreas** — la estructura organizacional.
- **Procesos** — el mapa de procesos, cada uno con su área, su responsable y su **criticidad**.

  **La criticidad se fija en el subproceso, no en el proceso.** Un proceso como «Captación de
  Recursos Externos» es demasiado amplio para tener un solo nivel: la negociación de una
  captación y su cancelación no pesan lo mismo, y obligarlas a compartir nivel obliga a elegir
  entre sobrevalorar la una o subestimar la otra.

  Tres niveles: **Bajo, Medio y Alto**. La columna del proceso muestra **la más alta de sus
  subprocesos**, y se recalcula sola cada vez que uno se crea, se edita o se da de baja. Sirve
  para ver de un vistazo qué procesos contienen algo crítico; no se puede editar ahí.

  Se puede filtrar la lista por nivel. Al actualizar desde una versión anterior, cada
  subproceso hereda el nivel que tenía su proceso: es el mejor punto de partida disponible, y
  hay que ajustarlo tramo por tramo.

  El botón **Subprocesos** abre la lista de tramos del proceso. **Cada subproceso puede tener su
  propio responsable**, porque un proceso de desembolso puede tener la evaluación crediticia a
  cargo de Riesgos y el abono a cargo de Operaciones. El que no lo declare hereda el del proceso,
  así no hay que repetir el dato cuando de verdad es el mismo.

  El responsable se puede **elegir de una cuenta del sistema** o **escribir a mano**:

  | | Cuándo usarlo | Qué gana |
  |---|---|---|
  | Cuenta del sistema | La persona ya tiene usuario | El nombre y el correo se leen de su cuenta y se mantienen solos. Si cambia de correo, no hay que volver acá |
  | Escrito a mano | Una jefatura sin cuenta todavía, un proveedor, un área que no usa el SGR | Queda documentado sin bloquear el registro |

  No se admite vincular una cuenta **desactivada** ni **sin correo**: el nombre seguiría
  apareciendo en pantalla y el aviso no le llegaría a nadie, sin que nada pareciera fallar.
- **Activos de información** — el inventario, con su clasificación. Es lo que ancla el impacto de
  un riesgo sobre confidencialidad, integridad y disponibilidad.

---

## 9 · Metodología

`Administración → Metodología` · requiere configuración

Las escalas de probabilidad e impacto. Vienen calibradas así:

| Nivel | Probabilidad | Factor | Criterio |
|---|---|---|---|
| 1 | Muy baja | 1 | Una vez cada 4 años o menos |
| 2 | Baja | 2 | Una vez cada 2 a 3 años |
| 3 | Media | 4 | Una vez al año |
| 4 | Alta | 16 | Entre 2 y 4 veces al año |
| 5 | Muy alta | 32 | 5 o más veces al año |

| Nivel | Impacto | Factor | Criterio |
|---|---|---|---|
| 1 | Muy bajo | 1 | Insignificante |
| 2 | Bajo | 5 | Menor, absorbido por el proceso |
| 3 | Medio | 10 | Relevante en el proceso o servicio |
| 4 | Alto | 15 | Significativo en resultados o clientes |
| 5 | Muy alto | 26 | Severo, con efecto regulatorio o reputacional |

**Los factores no son lineales a propósito.** Un impacto muy alto (26) pesa cinco veces más que
uno medio (10), no dos veces y medio. Es lo que hace que un riesgo catastrófico poco probable no
se diluya frente a muchos riesgos menores.

> ⚠️ **Cambiar una escala recalcula toda la matriz.** Un riesgo que hoy es «alto» puede pasar a
> «medio» sin que nadie lo haya tocado. Si la entidad decide cambiar la metodología: hazlo con
> la aprobación del Comité documentada, **respalda la base antes**, y avisa que las cifras del
> tablero van a moverse.

---

## 10 · Calibración

`Administración → Calibración` · requiere configuración

Cómo el motor combina los controles para obtener el riesgo residual.

| Parámetro | De fábrica | Qué hace |
|---|---|---|
| `agregacion_controles` | `capas` | Cómo se combinan varios controles sobre un mismo riesgo: **capas** (defensa en profundidad, recomendado), **promedio** (media simple) o **mejor** (solo el más sólido) |
| `efecto_por_tipo_control` | `true` | Si es verdadero, los preventivos reducen probabilidad y los detectivos y correctivos reducen impacto, como clasifica COSO |
| `escala_criticidad` | `factores` | **factores** usa los factores de la escala; **normalizada** usa niveles 1 a 5 (hasta 25) |
| `factor_mitigacion` | `0.5` | Qué proporción de la probabilidad puede eliminar un control perfecto. Con 0.5, un control impecable reduce el riesgo a la mitad; con 1, lo lleva a cero |

**Sobre `factor_mitigacion`.** El 0.5 de fábrica es una postura conservadora y deliberada:
sostiene que ningún control elimina un riesgo por completo. Subirlo a 1 hace que un control
impecable lleve el residual a cero, lo cual es cómodo y rara vez es cierto.

**Estos cuatro valores son metodología, no configuración técnica.** Cámbialos con aprobación del
Comité y déjalo documentado: cambian el perfil de riesgo de toda la entidad.

---

## 11 · Apetito de pérdida

`Administración → Apetito de pérdida`

Lo que el Comité aprobó tolerar en pérdidas por ejercicio, sobre el patrimonio efectivo.

- **Lo aprobado frente a lo perdido, por ejercicio** — la comparación año a año.
- **Consumo del ejercicio** — cuánto se lleva perdido contra lo aprobado.

Se declara por año. Los porcentajes sugeridos de fábrica son 45 % (apetito) y 65 % (tolerancia),
pero **lo que vale es lo que apruebe el Comité**, no el sugerido.

Cuando la pérdida acumulada supera el apetito, se emite un aviso automático. Es una de las once
reglas de vigilancia.

---

## 12 · Parámetros

`Administración → Parámetros` · requiere configuración

Los parámetros de acceso y sesión. Se aplican de inmediato, sin reiniciar.

| Parámetro | De fábrica | Qué controla |
|---|---|---|
| `max_intentos_fallidos` | 3 | Intentos consecutivos antes de bloquear una cuenta |
| `bloqueo_minutos` | 15 | Cuánto dura ese bloqueo |
| `login_max_por_origen` | 30 | Intentos por dirección de origen antes de frenar. Protege de que alguien tantee muchas cuentas desde un mismo sitio |
| `inactividad_minutos` | 5 | Minutos de inactividad antes de cerrar la sesión. Con 0 se desactiva |
| `sesion_maxima_minutos` | 480 | Duración máxima aunque se esté usando |
| `escalamiento_dias` | 2 | Días tras el vencimiento en que el aviso copia al jefe directo |

**Sobre `escalamiento_dias`:** admite varios separados por comas —`2,5,10`— para insistir
escalando. Escribe `0` para desactivarlo. **Dejarlo vacío no lo desactiva**: un parámetro en
blanco vuelve al valor de fábrica.

**Sobre `inactividad_minutos`:** el 5 de fábrica es agresivo para uso diario. Para un área que
trabaja con el sistema abierto todo el día, 20 o 30 es más razonable. Súbelo con criterio, no lo
desactives.

---

## 13 · Vigilancia y correo

`Administración → Vigilancia` · requiere reportes

El detalle completo está en `MANUAL_CORREO.md`. Lo esencial:

### Servidor de correo

Se configura desde la pantalla, **sin reiniciar**. La contraseña se guarda **cifrada** con una
clave derivada de `SECRET_KEY`, que vive en el `.env`: un respaldo de la base, por sí solo, no la
entrega.

Botón **Enviar prueba** — manda un correo real y devuelve el error exacto si falla.

> Si cambias `SECRET_KEY` o restauras la base en otro servidor, la contraseña deja de descifrarse
> y hay que reescribirla. La pantalla lo detecta y lo dice.

### Las once reglas de vigilancia

Planes por vencer y vencidos · permisos temporales por vencer y vencidos sin revocar · indicador
en umbral rojo · indicador sin medición · riesgo con reevaluación atrasada · riesgo alto sin
controles evaluados · control con evaluación atrasada · pérdida acumulada sobre el apetito ·
evento sin causa raíz tras 30 días.

De cada una se ajusta: días de antelación, si avisa al responsable, **destinatarios fijos** (para
lo que le compete a un área entera) y si está activa.

**Revisar ahora** fuerza una evaluación inmediata sin esperar al ciclo.

---

## 14 · Evidencia documental

`Administración → Evidencia documental`

Tres listas de lo que se cerró **sin sustento adjunto**:

- Controles evaluados sin evidencia
- Planes cerrados sin acta
- Eventos cerrados sin sustento

Es la pantalla que conviene revisar **antes** de una visita de la SBS, no durante. Un plan
cerrado sin acta es un plan que, ante un revisor, no se puede demostrar que se ejecutó.

---

## 15 · Importar

`Administración → Importar`

Carga masiva desde Excel. Es lo que usarás en la semana de parametrización.

1. **Descarga la plantilla** — hay una por módulo, y un juego completo.
2. Llénala respetando las columnas.
3. Súbela.
4. El sistema muestra **Filas que hay que corregir** antes de escribir nada, y **Registros
   creados** después.

Los errores señalan la fila y la columna concreta. Si un texto no cabe —los nombres de riesgo,
control, proceso, subproceso, evento, indicador, área y activo admiten hasta **500 caracteres**;
los nombres de persona o unidad, 300— la revisión lo dice con el largo exacto y sugiere pasar el detalle a la
columna **Descripción**, que no tiene límite. Nunca es la base la que rechaza la carga: eso
deshacía todo el archivo por una sola celda.

**Nada se escribe hasta que revisas los errores.** Carga siempre en este orden: áreas → procesos
→ activos → riesgos → controles → planes. Un riesgo no puede apuntar a un proceso que todavía no
existe.

---

## 16 · Apariencia

`Administración → Apariencia`

Logotipo, colores de criticidad, colores del cromado, tipografías y textos del membrete.

Los **colores de criticidad** no son solo estética: son los que la gente lee de un vistazo en el
tablero y en la matriz. Si la entidad tiene una convención propia, respétala.

---

## 17 · Auditoría

`Gobierno → Auditoría` · requiere auditoría

Tres registros distintos, y conviene no confundirlos:

- **Pista de auditoría** — qué cambió, quién, cuándo, y el antes y el después de cada campo.
- **Bitácora de accesos** — quién entró, desde dónde, con qué éxito. Distingue el ingreso con
  contraseña del ingreso con Microsoft.
- **Registro de actividad** — cada operación, incluidas las consultas. Es el más voluminoso.

Todo es filtrable por fecha, usuario, entidad y acción, y exportable.

> El registro de actividad se depura solo a los 365 días (`RETENCION_ACTIVIDAD_DIAS`). La pista
> de auditoría **no se depura**: es el respaldo de la gestión ante el regulador.

---

## 18 · Tareas periódicas

| Cuándo | Qué |
|---|---|
| **Diario** | Revisar la bandeja de avisos |
| **Semanal** | Directorio corporativo: ¿hay cuentas esperando perfil? |
| **Semanal** | Ver qué cambiaría en la sincronización, y aplicarla |
| **Mensual** | Usuarios: ¿hay cuentas activas de gente que ya no está? |
| **Mensual** | Evidencia documental: ¿hay cierres sin sustento? |
| **Mensual** | Verificar que el respaldo se está ejecutando **y restaurarlo** |
| **Trimestral** | Revisar perfiles asignados contra los cargos reales |
| **Anual** | Registrar el apetito aprobado para el ejercicio |
| **Antes de que venza** | Renovar el secreto de Entra ID |

**Sobre el respaldo, otra vez:** tiene que incluir la base de datos, la carpeta
`datos/evidencias` **y el archivo `.env`**. Sin el `.env`, la base restaurada en otro servidor no
deja entrar a nadie, porque las contraseñas están cifradas con `SECRET_KEY`.

---

## 19 · Cuando algo falla

| Síntoma | Qué revisar |
|---|---|
| Alguien entra y no ve nada | Le falta el perfil. Directorio corporativo → Asignar perfil |
| «No estás en el grupo autorizado» sobre alguien que sí está | Directorio corporativo → ¿Por qué esta persona no puede entrar? |
| «No tiene permiso para leer el directorio» con los permisos concedidos | Probar conexión: dice qué permisos trae el testigo. Si sale vacío, el consentimiento no llegó o los permisos son «Delegada» en vez de «Aplicación» |
| No llegan los avisos | Vigilancia → Enviar prueba. Y revisar que las cuentas tengan correo |
| El sistema no arranca tras actualizar | Revisar el registro. Suele ser una columna nueva y falta permiso `ALTER` en la base |
| «La contraseña guardada no se puede descifrar» | `SECRET_KEY` cambió, o la base se restauró en otro servidor. Reescribir la contraseña del correo |

### Herramientas de línea de comandos

```
python scripts/verificar.py                        # las 1145 verificaciones
python scripts/revisar_conexion.py                 # a qué base está conectado
python scripts/diagnostico_entra.py                # qué ve de Azure
python scripts/diagnostico_entra.py correo@b89.io   # por qué alguien no entra
```

Ninguno escribe nada. Se pueden ejecutar en producción sin consecuencias.

---

*Este manual describe el sistema al 7 de agosto de 2026. Conviene revisarlo después del piloto,
con las dudas reales que aparezcan.*
