# Manual de usuario — SGR
### Sistema de Gestión de Riesgos · B89 Payments S.A.C.

Para quien **usa** el sistema: registra riesgos, reporta avances, informa eventos, mide
indicadores o consulta el tablero.

Si además administras el sistema —creas cuentas, cambias parámetros, conectas el directorio—
usa el `MANUAL_ADMINISTRADOR.md`.

---

## Índice

1. [Entrar al sistema](#1--entrar-al-sistema)
2. [Lo que ves depende de tu perfil](#2--lo-que-ves-depende-de-tu-perfil)
3. [Tablero](#3--tablero)
4. [Mis pendientes](#4--mis-pendientes)
5. [Riesgos](#5--riesgos)
6. [Controles](#6--controles)
7. [Planes de acción](#7--planes-de-acción)
8. [Eventos de pérdida](#8--eventos-de-pérdida)
9. [Indicadores (KRI)](#9--indicadores-kri)
10. [Agenda](#10--agenda)
11. [Matriz de accesos](#11--matriz-de-accesos)
12. [Reportes](#12--reportes)
13. [Tu cuenta](#13--tu-cuenta)
14. [Preguntas frecuentes](#14--preguntas-frecuentes)

---

## 1 · Entrar al sistema

Abre `https://sgr.b89.io` en el navegador. Verás dos formas de entrar.

### Con tu cuenta corporativa — botón «Entrar con Microsoft»

Es la vía normal si trabajas en la entidad. Pulsas el botón, Microsoft te pide tu usuario y
contraseña de siempre, y vuelves al sistema ya dentro. **Tu contraseña nunca pasa por el SGR**:
la escribes en la página de Microsoft.

Solo funciona si estás en el grupo autorizado del directorio. Si no lo estás, el sistema te lo
dice y tienes que pedir que te incorporen.

### Con usuario y contraseña del sistema

El formulario de arriba. Es para las cuentas que no vienen del directorio corporativo:
consultores, auditores externos, y la cuenta de administración.

### La primera vez que entras

**Si tu cuenta vino del directorio**, puede que entres y **no veas ninguna pantalla**. No está
roto: falta que un administrador te asigne un perfil. El sistema te muestra una explicación y un
botón «Volver a comprobar». Avísale al administrador con tu nombre de usuario; en cuanto te lo
asigne, pulsas ese botón y ya.

**Si te dieron una contraseña temporal**, el sistema te obliga a cambiarla antes de dejarte
hacer cualquier otra cosa. Es una sola pantalla y no se puede saltar.

### Si te piden un código de seis dígitos

Tu cuenta tiene verificación en dos pasos. Ábre la aplicación de autenticación de tu teléfono
(Microsoft Authenticator, Google Authenticator) y escribe el código que muestra. Cambia cada
treinta segundos.

### Si olvidaste la contraseña

«¿Olvidaste tu contraseña?» debajo del formulario. Si tu cuenta tiene correo registrado, recibes
una contraseña temporal que vale unos minutos. Si no, tienes que pedírsela a un administrador.

> Quien entra con Microsoft **no tiene contraseña en el SGR**. Si la olvidaste, la que olvidaste
> es la de Microsoft, y eso lo resuelve el área de sistemas.

---

## 2 · Lo que ves depende de tu perfil

El menú de la izquierda no es igual para todos. Si alguien te dice «entra a Reportes» y no ves
esa opción, no está oculta: tu perfil no la incluye.

| Perfil | Para quién | Qué puede hacer |
|---|---|---|
| **Consulta** | Cualquiera que solo necesita mirar | Ver la matriz, controles, planes. Nada más. |
| **Responsable de Proceso** | Primera línea de defensa | Registrar riesgos y eventos de su ámbito, reportar avances de sus planes |
| **Gestor de Riesgos** | Segunda línea de defensa | Administrar la matriz, evaluar controles, definir indicadores, hacer seguimiento |
| **Auditoría Interna** | Tercera línea de defensa | Lectura de todo, más la pista de auditoría |
| **Alta Dirección** | Gerencias y Comité | Tableros, reportes y perfil de riesgo de la entidad |
| **Administrador** | Quien administra el sistema | Todo, incluidos usuarios y parámetros |

El menú se agrupa en cuatro bloques: **Panorama**, **Matriz**, **Vigilancia** y **Gobierno**.

---

## 3 · Tablero

`Panorama → Tablero` · requiere ver riesgos

La primera pantalla al entrar. Responde «¿cómo estamos?» sin que tengas que buscar nada.

**Qué muestra:**

- **Inventario** — cuántas áreas, procesos, subprocesos y activos hay registrados, y cuántos
  procesos no tienen ningún subproceso declarado. Cada cifra lleva a su catálogo.

- **Criticidad residual** — cuántos riesgos hay en cada nivel, después de considerar los
  controles. Es el número que importa: el riesgo inherente dice cómo estaría la entidad sin
  hacer nada.
- **Valoración frente al apetito** — cuántos riesgos superan lo que el Comité aprobó tolerar.
- **Riesgos por tipo** — la distribución por categoría.
- **Planes de acción** — cuántos hay en curso, vencidos y cerrados.
- **Planes por vencer** — los que vencen pronto, con su código, responsable y cuántos días
  faltan.
- **Indicadores que requieren atención** — los KRI en umbral rojo o sin medición reciente, con
  su valor y tendencia.

**Qué puedes hacer:** el botón **Registrar un riesgo** abre el formulario directamente. Y cada
fila de las tablas es un enlace: pulsar un plan o un indicador te lleva a su ficha.

> Si el tablero muestra cifras que no cuadran con lo que esperas, casi siempre es porque hay
> riesgos sin controles evaluados: sin las nueve variables calificadas, el sistema no puede
> calcular el residual y ese riesgo no entra en el conteo.

---

## 4 · Mis pendientes

`Matriz → Mis pendientes` · **todos lo ven, sin permiso especial**

Tu bandeja personal. Es la única pantalla del sistema que no depende del perfil, porque no hay
nada que autorizar para que veas el trabajo que tienes a tu cargo.

**Lo que tengo asignado** reúne, en una sola tabla:

| Columna | Qué dice |
|---|---|
| **Qué** | Si es un riesgo, un plan, un control o un indicador |
| **Plazo / Vence** | La fecha comprometida |
| **Estado** | En curso, vencido, por vencer |
| **Gestiones** | El botón para actuar sin salir de acá |

Si trabajas en el sistema todos los días, **esta es la pantalla que conviene tener abierta**, no
el tablero.

**Vincular responsables** aparece si el sistema encontró registros donde el responsable está
escrito como texto libre —«Juan Pérez»— en lugar de apuntar a una cuenta. Te propone la cuenta
que corresponde para que confirmes. Mientras eso no se resuelva, esa persona no recibe avisos ni
ve el pendiente en su bandeja.

---

## 5 · Riesgos

`Matriz → Riesgos` · requiere ver riesgos

### La lista

Una tabla con todos los riesgos: código, nombre, proceso, área, criticidad inherente y residual,
responsable y estado. El buscador de arriba filtra por texto.

Los colores de criticidad siguen la metodología aprobada. Pulsar cualquier fila abre la ficha.

### Registrar un riesgo

Botón **Registrar un riesgo**. Requiere permiso de crear.

| Campo | Qué poner |
|---|---|
| **Nombre del riesgo** | Qué puede pasar, en una frase |
| **Tipo de riesgo** | La categoría según la metodología |
| **Proceso** | Dónde vive el riesgo |
| **Subproceso** | El tramo concreto. Se filtran los del proceso elegido. Déjalo en **«No aplica»** si el riesgo es del proceso entero |
| **Responsable** | Elige una cuenta del sistema —así el nombre y el correo se mantienen solos— o escríbelo a mano si esa persona todavía no tiene cuenta |
| **Causa** | Por qué podría ocurrir |
| **Consecuencia** | Qué pasaría si ocurre |
| **Factor de riesgo** | Personas, procesos, tecnología, eventos externos |
| **Activos de información afectados** | Cuáles se ven comprometidos |
| **Dimensión afectada** | Confidencialidad, integridad, disponibilidad |
| **Categoría de evento de pérdida** | La clasificación regulatoria |
| **Responsable del riesgo** | Quién responde por él |
| **Impacto estimado en soles** | La pérdida esperada si se materializa |
| **¿Cómo se llegó a ese monto?** | Opcional. Los supuestos, las fuentes y el cálculo. Sin límite de caracteres |
| **Probabilidad** y **Impacto** | La valoración, de 1 a 5 |

> **Escribe cómo calculaste el monto.** Es opcional, pero seis meses después nadie recuerda de
> dónde salió la cifra —ni quien la puso—, y es lo primero que pregunta una revisión. El campo
> está justo debajo del importe y admite lo que haga falta: «120 operaciones/mes × S/ 850 de
> ticket medio × 3 días de indisponibilidad, según el histórico de 2025».
>
> El texto acompaña al riesgo, aparece en su ficha junto a la cifra y viaja en el reporte de la
> matriz. Al reevaluar, actualízalo con el monto: el anterior explicaría una cifra que ya no
> está.

**Sobre la valoración.** Las escalas no son lineales, a propósito: un impacto muy alto pesa
mucho más que uno medio.

| Nivel | Probabilidad | Criterio |
|---|---|---|
| 1 | Muy baja | Una vez cada 4 años o menos |
| 2 | Baja | Una vez cada 2 a 3 años |
| 3 | Media | Una vez al año |
| 4 | Alta | Entre 2 y 4 veces al año |
| 5 | Muy alta | 5 o más veces al año |

| Nivel | Impacto | Criterio |
|---|---|---|
| 1 | Muy bajo | Insignificante |
| 2 | Bajo | Menor, absorbido por el proceso |
| 3 | Medio | Relevante en el proceso o servicio |
| 4 | Alto | Significativo en resultados o clientes |
| 5 | Muy alto | Severo, con efecto regulatorio o reputacional |

### La ficha de un riesgo

Todo lo que hay que saber de un riesgo, en secciones:

- **Cabecera** — valoración inherente y residual, estado, responsable, próxima revisión.
- **Clasificación** — proceso y **subproceso** (o «Todo el proceso» si el riesgo no es de un
  tramo concreto), responsable y su correo.
- **Controles que mitigan el riesgo** — con su solidez. El residual sale de acá: si los
  controles no están evaluados, no hay residual.
- **Planes de acción** — el tratamiento comprometido, con avance y fecha.
- **Eventos registrados** — si el riesgo ya se materializó alguna vez.
- **Impacto anclado en el activo afectado** — la relación con los activos de información.
- **Revisiones** — el historial de reevaluaciones.
- **Todo lo que se hizo con este riesgo** — la trazabilidad completa: quién lo creó, quién lo
  modificó, qué cambió y cuándo. Es lo que se muestra en una auditoría.

**Botones según tu perfil:**

- **Registrar revisión** — deja constancia de una reevaluación periódica. Se elige el tipo,
  el hallazgo, la conclusión y si requiere acción.
- **Aprobar valoración** — solo el Comité. Da el visto bueno a la valoración.
- **Estrategia de tratamiento** — evitar, mitigar, transferir o aceptar, con su justificación.

---

## 6 · Controles

`Matriz → Controles` · requiere ver controles

### La lista

Código, nombre, riesgo que mitiga, naturaleza, frecuencia, calificación de diseño, de ejecución,
efectividad y próxima evaluación.

### Registrar un control

| Campo | Qué poner |
|---|---|
| **Nombre del control** | Qué se hace para mitigar |
| **Descripción** | Cómo se ejecuta |
| **Riesgo que mitiga** | Cuál de la matriz |
| **Naturaleza** | Preventivo, detectivo o correctivo |
| **Tipo** | Manual, automático o semiautomático |
| **Frecuencia** | Cada cuánto se ejecuta |
| **Responsable** | Quién lo ejecuta |
| **Evidencia esperada** | Qué documento prueba que se ejecutó |

### Evaluar un control — las nueve variables

El botón **Evaluar**. Esta es la pantalla que más se usa y la que más cuesta al principio.

**Seis variables de diseño** — si el control *está bien pensado*:

1. Según su diseño
2. Oportunidad
3. Periodicidad
4. Asignación de responsable
5. Documentación
6. Constancia de ejecución

**Tres variables de ejecución** — si *se ejecuta de verdad*:

7. Materialización del riesgo
8. Diseño y cobertura
9. Evidencia de ejecución

> **Las nueve tienen que estar calificadas.** Si falta una, el sistema no puede determinar la
> solidez y rechaza la evaluación diciendo cuáles faltan. No es un capricho: una solidez
> calculada con datos incompletos se vería igual de confiable que una completa, y no lo es.

La tarjeta **Cómo se califica un control** explica cada variable en la misma pantalla.

Al guardar, el sistema recalcula el riesgo residual del riesgo asociado y fija la fecha de la
próxima evaluación.

---

## 7 · Planes de acción

`Matriz → Planes de acción` · requiere ver planes

El tratamiento comprometido. Cada plan corrige algo: un control débil, un hallazgo, un evento.

### Registrar un plan

| Campo | Qué poner |
|---|---|
| **Acción** | Qué se va a hacer, concreto |
| **Qué corrige el plan** | El control, el riesgo, **o el evento de pérdida** del que nace |
| **Responsable** | Quién responde |
| **Fecha de inicio** y **Fecha de compromiso** | Cuándo empieza y cuándo termina |
| **Prioridad** | Alta, media o baja |
| **Evidencia esperada** | Qué probará que se hizo |

### Reportar avance

Botón **Avance**. Es lo que más vas a usar si tienes planes a tu cargo.

Se registra el porcentaje acumulado, qué se hizo y qué queda pendiente. Se puede adjuntar la
evidencia documental.

> Reportar avance **no modifica el plan**. Cambiar la acción, el responsable o la fecha es otra
> operación, con otro permiso, y deja otro rastro. Es deliberado: si reportar avance permitiera
> mover la fecha, un plan podría estar «al día» indefinidamente.

### Cerrar un plan

Botón **Cerrar**. Requiere permiso de validar, que normalmente tiene **otra área** distinta de
quien ejecutó el plan. Se registra la conclusión y quién validó.

### Reprogramar

Cambiar la fecha de compromiso exige sustento, y el sistema **cuenta las reprogramaciones**.
Aparecen en el reporte del Comité: un plan reprogramado cuatro veces cuenta una historia que un
plan «en curso» no cuenta.

---

## 8 · Eventos de pérdida

`Vigilancia → Eventos de pérdida` · requiere ver eventos

La base de lo que **ya ocurrió**. Un riesgo es lo que puede pasar; un evento es lo que pasó.

### Registrar un evento

| Campo | Qué poner |
|---|---|
| **Fecha de ocurrencia** | Cuándo pasó |
| **Fecha de descubrimiento** | Cuándo se supo |
| **Categoría** | La clasificación regulatoria del evento |
| **Riesgo asociado** | Cuál de la matriz se materializó |
| **Pérdida bruta** | El monto antes de recuperaciones |
| **Pérdida neta** | Lo que finalmente costó |
| **Descripción** | Qué pasó |

Registra el evento **aunque no sepas todavía la pérdida final**. Es preferible un evento con
monto por confirmar que un evento que nadie registró porque faltaba un dato.

> **Del evento sale el plan.** En la fila del evento hay un botón **«Plan de acción»**: ahí
> empieza el flujo real —ocurre algo, se analiza la causa, nace la acción correctiva—. El
> riesgo se deriva del evento y el origen se pone solo.
>
> También se puede desde *Planes de acción → Registrar un plan*, eligiendo el evento en «Qué
> corrige el plan». Y si el evento todavía no tiene causa raíz registrada, el sistema lo
> advierte: un plan sin ella corrige el síntoma, no la causa.

### Cerrar un evento

Botón **Cerrar**, con la **causa raíz**.

> El sistema advierte al cerrar sin causa raíz, y con razón: cerrar un evento sin analizar por
> qué ocurrió es la forma más común de perder el valor de haberlo registrado. Los eventos
> abiertos más de 30 días sin causa generan un aviso automático.

La tarjeta **Pérdidas por categoría de evento** muestra el acumulado del ejercicio, que es lo que
se compara con el apetito aprobado.

---

## 9 · Indicadores (KRI)

`Vigilancia → Indicadores` · requiere ver indicadores

Métricas que avisan **antes** de que un riesgo se materialice.

### La lista

Código, indicador, valor actual, umbrales, tendencia, próxima medición y responsable. El
semáforo es inmediato: verde dentro de lo esperado, ámbar en alerta, rojo fuera de umbral.

### Registrar una medición

Botón **Medir**. Se elige el periodo, se escribe el valor y un comentario. El sistema calcula
el semáforo y la tendencia, y fija la próxima medición según la periodicidad.

**Si un indicador no se mide en su periodicidad**, el sistema emite un aviso. Un KRI que nadie
mide no es un indicador: es una intención.

### La ficha del indicador

- **Serie de mediciones** — el gráfico de la evolución.
- **Mediciones** — la tabla con periodo, valor, semáforo y comentario.

---

## 10 · Agenda

`Panorama → Agenda` · requiere ver seguimientos

Lo que vence y lo que toca revisar, ordenado por fecha: revisiones de riesgos, evaluaciones de
controles, mediciones de indicadores y compromisos de planes.

Sirve para la reunión semanal del área. **Mis pendientes** es lo tuyo; la **Agenda** es lo de
todos.

---

## 11 · Matriz de accesos

`Vigilancia → Matriz de accesos` · requiere ver accesos

Qué perfil corresponde a cada cargo en cada aplicativo de la entidad. Es un control de segregación
de funciones, y suele ser lo primero que pide una revisión de la SBS.

- **Cargos** — las filas.
- **Aplicativos** — las columnas.
- **Perfiles de acceso** — lo que corresponde en cada cruce.
- **Excepciones** — dónde alguien tiene más de lo que su cargo indica, y en qué excede.

**Permisos temporales.** «Conceder un permiso temporal» registra un acceso con fecha de fin.
Cuando vence, el sistema avisa, y hay que **registrar el retiro** para confirmar que se quitó.
Un permiso vencido sin retiro confirmado sigue apareciendo como pendiente: es la diferencia
entre haber dado de baja un acceso y creer que se dio de baja.

**Descargar el reporte** genera el consolidado para la revisión.

---

## 12 · Reportes

`Gobierno → Reportes` · requiere ver reportes

- **Informe para el Comité de Riesgos** — el consolidado con el perfil de riesgo, los planes
  vencidos, los riesgos que superan la tolerancia y las reprogramaciones. **Descargar en Word**.
- **Riesgos que superan la tolerancia** — con score residual y exposición en soles.
- **Planes vencidos** — con responsable, atraso y cuántas veces se reprogramó.
- **Reportes individuales** — descargas en Excel y CSV de cada módulo: matriz de riesgos,
  controles, planes, eventos, indicadores, mediciones, apetito, seguimiento, y los tres
  catálogos: **áreas**, **procesos con sus subprocesos** y **activos de información**.

  El de procesos trae **una fila por subproceso**, con los datos del proceso repetidos a la
  izquierda. Así se puede filtrar por responsable, ordenar por criticidad y contar por área en
  la hoja de cálculo — un reporte con los subprocesos amontonados en una celda se ve bien y no
  se puede usar.

---

## 13 · Tu cuenta

Arriba a la derecha, sobre tu nombre.

- **Cambiar contraseña** — solo si tu cuenta es local. Quien entra con Microsoft cambia su
  contraseña en Microsoft.
- **Verificación en dos pasos** — activarla es la mejora de seguridad individual más grande que
  puedes hacer en cinco minutos. Se escanea un código QR con la aplicación de autenticación del
  teléfono. **Guarda los códigos de respaldo** que el sistema muestra: son la única forma de
  entrar si pierdes el teléfono.
- **Cerrar sesión.**

---

## 14 · Preguntas frecuentes

**Entro y no veo nada, el menú está vacío.**
Falta que te asignen un perfil. Avisa al administrador con tu nombre de usuario.

**No veo una opción que otra persona sí ve.**
Tu perfil no la incluye. Si la necesitas para tu trabajo, pídesela al administrador explicando
para qué.

**Guardé un riesgo y el residual sale vacío.**
Falta evaluar sus controles. Sin las nueve variables calificadas no hay solidez, y sin solidez
no hay residual.

**Hay demasiadas filas y no encuentro lo que busco.**
Todas las pantallas de listado tienen un buscador arriba: riesgos, controles, planes, eventos,
indicadores, matriz de accesos, áreas, procesos, activos y usuarios. Filtra por cualquier dato de la fila —código,
nombre, responsable, correo— y **no hace falta escribir las tildes**: «captacion» encuentra
«Captación».

**Me equivoqué al registrar algo.**
Editar dejará rastro en la pista de auditoría, y está bien: es su función. Si el registro entero
fue un error, un administrador puede eliminarlo, y eso también queda registrado.

**No me llegan los avisos por correo.**
Revisa que tu cuenta tenga correo registrado (arriba a la derecha, sobre tu nombre). Si lo
tiene, avisa al administrador: puede que la regla no te incluya como destinatario.

**El sistema me cerró la sesión solo.**
Por inactividad, a los 30 minutos. Es un control de seguridad y no se puede desactivar por
usuario.

**¿Puedo entrar desde casa?**
Solo si el área de sistemas lo habilitó. Por defecto el sistema es de red interna.
