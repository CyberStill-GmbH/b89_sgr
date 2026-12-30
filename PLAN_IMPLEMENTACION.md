# Plan de implementación del SGR
### Sistema de Gestión de Riesgos · B89 Payments S.A.C.

**Versión del documento:** 1.0 · 7 de agosto de 2026
**Inicio previsto:** lunes 10 de agosto de 2026
**Salida a producción prevista:** jueves 3 de septiembre de 2026

---

## 1 · Qué se está implementando

Un sistema de gestión de riesgo operacional sobre metodología ISO 31000:2018, que cubre matriz
de riesgos, controles, planes de acción, eventos de pérdida, indicadores (KRI), apetito de
riesgo, matriz de accesos y pista de auditoría completa.

**Estado actual:** desarrollo terminado y verificado. 1 145 verificaciones automáticas, que
incluyen 93 pruebas de intrusión. La integración con Microsoft Entra ID está operativa contra
el inquilino de pruebas.

**Lo que este plan cubre:** llevarlo de un equipo de pruebas a producción, con datos reales,
usuarios reales y respaldos reales.

---

## 2 · Advertencia sobre el cronograma

**Cuatro semanas hasta producción es agresivo.** Es alcanzable porque el desarrollo está
terminado, pero asume tres cosas que conviene confirmar antes de comprometer la fecha ante el
Comité:

1. Que el área de sistemas pueda dedicar **a una persona, medio tiempo**, durante las semanas 1
   y 4.
2. Que la matriz de riesgos actual esté en un formato que se pueda cargar (hoja de cálculo con
   estructura consistente) y no haya que reconstruirla.
3. Que el **apetito de riesgo** ya esté aprobado por el Comité, o que su aprobación esté
   agendada antes del 28 de agosto.

Si alguna de las tres falla, lo que se mueve es la fecha, no el alcance. Salir con un sistema a
medio parametrizar en una entidad supervisada cuesta más que salir tres semanas después.

---

## 3 · Decisiones que hay que tomar ANTES del lunes

Estas cinco bloquean el arranque. Ninguna es técnica: son decisiones de la entidad.

| # | Decisión | Quién decide | Por qué bloquea |
|---|---|---|---|
| D1 | ¿Qué dirección tendrá? (`sgr.b89.io` o similar) | Sistemas | Se necesita para el certificado y para la URI de retorno en Azure |
| D2 | ¿Qué buzón envía los avisos? | Riesgos + Sistemas | Puede requerir tramitar una licencia de Exchange Online |
| D3 | ¿Quién administra el sistema el día a día, y quién lo suple? | CISO | Esa persona tendrá la cuenta local con acceso total |
| D4 | ¿La base de SQL Server de producción es la misma del piloto? | Sistemas | Define si el cambio de esquema se aplica una o dos veces |
| D5 | ¿Quiénes forman el grupo del piloto? | Riesgos | Se necesita para poblar el grupo de Entra ID |

> **La base de datos ya no es una decisión.** El sistema corre sobre **SQL Server**, migrado el
> 5 de agosto con `scripts/migrar_base.py`, y la conexión quedó operativa. Lo que queda de eso
> no es decidir el motor sino aplicarle el cambio de esquema de esta semana — está en el
> cronograma como actividad del lunes 10.

---

## 4 · Requerimientos técnicos

### 4.1 · Servidor

| Recurso | Mínimo | Recomendado |
|---|---|---|
| Sistema operativo | Windows Server 2019 / Ubuntu 22.04 | Ubuntu 22.04 LTS |
| Procesador | 2 núcleos | 4 núcleos |
| Memoria | 4 GB | 8 GB |
| Disco | 20 GB | 50 GB (crece con las evidencias adjuntas) |
| Python | 3.11 | 3.12 |

El consumo real del sistema es modesto. El disco es lo que crece: cada evidencia adjunta ocupa
hasta 20 MB y no se borran nunca, porque son el respaldo documental de la gestión ante la SBS.

### 4.2 · Red

- **Salida HTTPS** hacia `login.microsoftonline.com` y `graph.microsoft.com` (Entra ID).
- **Salida SMTP** hacia el servidor de correo, en el puerto que corresponda (587 o 25).
- **Entrada HTTPS** desde la red interna. **No debe publicarse a Internet** salvo decisión
  expresa con revisión de seguridad aparte.
- **IP fija** en el servidor.

### 4.3 · Restricción importante: un solo proceso

El sistema guarda en memoria los ingresos a medio completar: el segundo factor pendiente y el
retorno de Microsoft. **Debe correr con un solo trabajador (worker).** Con varios, un ingreso
iniciado en uno y devuelto a otro fallaría de forma intermitente y difícil de diagnosticar.

Para la escala prevista un proceso sobra. Si algún día hiciera falta escalar horizontalmente,
hay que mover ese estado a un almacén compartido: es un cambio acotado, pero es un cambio.

### 4.4 · Software adicional

```
pip install -r requirements.txt
pip install pyodbc
```

`pyodbc` no viene en `requirements.txt` porque necesita el **ODBC Driver 18 for SQL Server**
instalado en el sistema operativo, y anclarlo haría fallar la instalación en cualquier equipo
que no lo tenga.

Para confirmar contra qué base está conectado el sistema antes de arrancar:

```
python scripts/revisar_conexion.py
```

Distingue las cinco causas posibles de una conexión que no funciona, y oculta la contraseña en
su salida para que el resultado se pueda pegar en un tiquete.

### 4.5 · Base de datos — cambio de esquema pendiente

Los cambios de esta semana agregan **dieciocho columnas, cuatro índices, dos rellenos de datos y dos ampliaciones de columna** a cuatro tablas. La
base de producción lleva meses trabajando y no los tiene.

El sistema los aplica **solo al arrancar**, de forma automática e idempotente. Pero no hace
falta esperar a eso ni al arranque del lunes: hay un guion que los muestra y los aplica cuando
se quiera.

```
PYTHONPATH=. python scripts/aplicar_esquema.py          # solo mira y reporta
PYTHONPATH=. python scripts/aplicar_esquema.py --sql    # imprime el SQL, no ejecuta
PYTHONPATH=. python scripts/aplicar_esquema.py --aplicar # ejecuta
```

**Sin argumentos no toca nada.** El modo que se escribe por costumbre es el que no puede romper
nada. Con `--sql`, el DBA obtiene las sentencias exactas y las ejecuta él, sin necesidad de dar
permiso `ALTER` al usuario del sistema.

> **Sobre los índices.** SQL Server no deja alterar una columna que tiene un índice encima:
> responde *«The index is dependent on column»*. El guion lo resuelve retirando el índice,
> alterando la columna y volviéndolo a crear tal como estaba —incluida su unicidad—, todo
> dentro de una sola transacción: si el `ALTER` falla, la tabla no puede quedarse sin su
> índice.
>
> Si algún índice tiene columnas incluidas o un filtro, el guion **no lo toca** y lo dice:
> recrear un índice distinto del que había, sin que nadie lo note, es peor que dejar la
> columna corta.

Estas son las sentencias, para referencia:

```sql
ALTER TABLE usuario ADD origen VARCHAR(20) NOT NULL DEFAULT 'local';
ALTER TABLE usuario ADD entra_oid VARCHAR(64);
ALTER TABLE usuario ADD entra_upn VARCHAR(160);
ALTER TABLE usuario ADD sincronizado_en DATETIME2;

ALTER TABLE riesgo      ADD sustento_impacto NVARCHAR(MAX);
ALTER TABLE riesgo      ADD responsable_id INT;
ALTER TABLE control     ADD responsable_id INT;
ALTER TABLE plan_accion ADD responsable_id INT;
ALTER TABLE proceso ADD criticidad VARCHAR(10) NOT NULL DEFAULT 'Bajo';
ALTER TABLE proceso ADD correo_responsable VARCHAR(160);
ALTER TABLE proceso ADD responsable_id INT;

ALTER TABLE subproceso ADD criticidad VARCHAR(10) NOT NULL DEFAULT 'Bajo';
ALTER TABLE subproceso ADD descripcion NVARCHAR(MAX);

-- Ampliación de columnas de texto. NO hay lista fija: el sistema compara cada columna con
-- el modelo y amplía la que se quedó corta, así que este bloque es ilustrativo.
-- Los nombres reales de la entidad rondan los 350 caracteres.
ALTER TABLE proceso    ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE subproceso ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE riesgo     ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE control    ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE evento_riesgo ALTER COLUMN titulo VARCHAR(500) NOT NULL;
ALTER TABLE kri        ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE area       ALTER COLUMN nombre VARCHAR(500) NOT NULL;
ALTER TABLE activo_informacion ALTER COLUMN nombre VARCHAR(500) NOT NULL;
-- …y una cuarentena más de campos de nombres de persona y unidad, de 160 a 300.
ALTER TABLE subproceso ADD responsable VARCHAR(160);
ALTER TABLE subproceso ADD correo_responsable VARCHAR(160);
ALTER TABLE subproceso ADD responsable_id INT;

CREATE INDEX ix_usuario_origen ON usuario (origen);
CREATE INDEX ix_usuario_entra_oid ON usuario (entra_oid);
CREATE INDEX ix_proceso_responsable_id ON proceso (responsable_id);
CREATE INDEX ix_subproceso_responsable_id ON subproceso (responsable_id);
```

Al crear `proceso.criticidad`, el sistema ejecuta **una vez** este relleno para traducir el
antiguo sí/no:

```sql
UPDATE proceso SET criticidad = CASE WHEN critico = 1 THEN 'Alto' ELSE 'Bajo' END;

-- Y la criticidad baja del proceso a cada uno de sus subprocesos, que es donde vive ahora
UPDATE subproceso SET criticidad = (SELECT p.criticidad FROM proceso p
                                    WHERE p.id = subproceso.proceso_id);
```

Todo es aditivo: no borra ni modifica columnas. La columna `critico` se conserva —la usan
reportes ya entregados— y el sistema la mantiene al día sola a partir del nivel. Las cuentas que ya existen quedan marcadas como
`origen = 'local'`, que es lo correcto — siguen entrando con su contraseña y la sincronización
del directorio nunca las toca.

**Requisito:** el usuario de la cadena `DATABASE_URL` necesita permiso `ALTER` sobre la tabla
`usuario` **la primera vez que arranque**. Si la política de la entidad no lo permite, el DBA
puede ejecutar el bloque de arriba a mano y el sistema detectará que ya está hecho.

**Antes de aplicarlo: respaldo de la base.** Es aditivo y reversible, pero un cambio de esquema
sin respaldo previo no se hace en una entidad supervisada.

### 4.6 · Certificado TLS

Certificado interno de la entidad para `sgr.b89.io`, servido por un proxy inverso
(nginx, IIS o Apache) delante del sistema. Con HTTPS en su sitio hay que poner en el `.env`:

```
COOKIE_SECURE=true
PROXY_CONFIABLE=true
```

Sin `COOKIE_SECURE=true` la cookie de sesión viajaría sin exigir cifrado. Sin
`PROXY_CONFIABLE=true` el sistema registraría la IP del proxy en la pista de auditoría en lugar
de la de cada persona, y la trazabilidad de accesos quedaría inservible.

---

## 5 · Cronograma

### Semana 0 — Cierre de pendientes (viernes 7 y fin de semana)

| Cuándo | Qué | Quién |
|---|---|---|
| Hoy | **Rotar el secreto de Entra ID** que se compartió durante el desarrollo | Sistemas |
| Hoy | Confirmar las decisiones D1 a D5 | CISO |
| Hoy | Solicitar el servidor y el certificado | Sistemas |

> El secreto `Jis8Q~…` viajó por un canal no controlado. Aunque sea del inquilino de pruebas,
> ese inquilino vive en el mismo Entra ID que el resto. Portal → Registros de aplicaciones →
> Certificados y secretos → eliminar y crear otro.

---

### Semana 1 — Infraestructura y endurecimiento
**10 al 14 de agosto**

| Día | Actividad | Responsable | Resultado esperado |
|---|---|---|---|
| **Lun 10** | Aprovisionar servidor. Instalar Python, dependencias y `pyodbc`. Desplegar el código. | Sistemas | El sistema arranca en el servidor definitivo |
| **Lun 10** | `python scripts/revisar_conexion.py` — confirmar que apunta a SQL Server | Sistemas | La conexión responde y nombra el motor correcto |
| **Lun 10** | **Respaldo de la base ANTES del cambio de esquema** | Sistemas | Respaldo verificado |
| **Lun 10** | Aplicar el cambio de esquema (4 columnas + 2 índices) al arrancar | Sistemas + DBA | La tabla `usuario` tiene las columnas del directorio |
| **Lun 10** | Ejecutar `python scripts/verificar.py` | Sistemas | Las 1 145 verificaciones pasan en el entorno real |
| **Mar 11** | Generar `SECRET_KEY` definitiva. Redactar el `.env` de producción. | Sistemas + CISO | Configuración de producción cerrada |
| **Mié 12** | Proxy inverso, certificado TLS, `COOKIE_SECURE` y `PROXY_CONFIABLE` | Sistemas | Se entra por `https://sgr.b89.io` |
| **Mié 12** | Reglas de cortafuegos (salida a Microsoft y correo) | Sistemas | Conectividad verificada |
| **Jue 13** | **Entra ID contra el inquilino real**: registro de aplicación, permisos, consentimiento, grupo | Sistemas | `Probar conexión` responde con el grupo correcto |
| **Jue 13** | Crear el grupo `SGR · Acceso` e incorporar al equipo del piloto | Sistemas + Riesgos | Grupo poblado |
| **Vie 14** | Configurar el correo y enviar prueba | Sistemas | Correo de prueba recibido |
| **Vie 14** | **Respaldos automáticos y prueba de restauración** | Sistemas | Restauración verificada en otro equipo |

> **Sobre el respaldo — leer con atención.** El respaldo debe incluir **tres cosas**: la base de
> datos, la carpeta `datos/evidencias`, **y el archivo `.env`**. Las contraseñas de las cuentas
> locales y la del buzón de correo están cifradas con `SECRET_KEY`, que vive en el `.env`. Un
> respaldo que solo lleve la base **no se puede restaurar en otro servidor**: nadie podría
> entrar. El `.env` debe guardarse cifrado y separado, no junto al volcado de la base.
>
> La prueba de restauración del viernes 14 no es opcional. Un respaldo que nunca se restauró no
> es un respaldo, es una carpeta.

**Criterio de cierre de la semana 1:** una persona del área de Riesgos entra desde su equipo por
HTTPS con su cuenta corporativa, y recibe un correo de prueba.

---

### Semana 2 — Parametrización y carga de datos
**17 al 21 de agosto**

| Día | Actividad | Responsable |
|---|---|---|
| **Lun 17** | Cargar catálogos: áreas, procesos, **subprocesos con su criticidad** y activos | Riesgos |
| **Lun 17** | Asignar responsable a cada proceso y subproceso | Riesgos |
| **Lun 17** | Definir los perfiles de acceso y qué ve cada uno | CISO + Riesgos |
| **Mar 18** | Cargar la matriz de riesgos existente | Riesgos |
| **Mié 19** | Cargar controles y asociarlos a los riesgos | Riesgos |
| **Jue 20** | Cargar planes de acción vigentes con sus responsables y fechas | Riesgos |
| **Jue 20** | Definir los KRI y sus umbrales | Riesgos |
| **Vie 21** | Registrar el apetito de riesgo aprobado | Riesgos + Comité |
| **Vie 21** | Ajustar las reglas de vigilancia y sus destinatarios | CISO |

> **No hace falta esperar a que la gente entre.** Crea las cuentas a mano con el correo
> corporativo de cada persona y asígnale trabajo desde el primer día: cuando entre con
> Microsoft, el sistema reconoce que es la misma persona por el correo y adopta su cuenta,
> conservando perfiles, asignaciones e historial.
>
> **Cuello de botella conocido: la asignación de perfiles.** Las cuentas que llegan de Entra ID
> nacen **sin perfil**, por decisión de diseño: estar en un grupo de Azure prueba que la persona
> trabaja en la entidad, no dice qué puede hacer en la matriz de riesgos. Alguien tiene que
> asignarlo, cuenta por cuenta, en Administración → Directorio corporativo.
>
> Para el piloto (6-8 personas) son diez minutos. Si en la semana 4 se incorporan cuarenta
> personas de golpe, hay que reservar tiempo — o pedir que se habilite la asignación en lote,
> que es un desarrollo pequeño y se puede tener listo antes.

**Criterio de cierre de la semana 2:** la matriz de riesgos del sistema refleja la matriz
vigente de la entidad, y un riesgo tomado al azar muestra los mismos valores en los dos sitios.

---

### Semana 3 — Piloto controlado
**24 al 28 de agosto**

Grupo reducido: **6 a 8 personas de dos áreas**, trabajando con el sistema en su operación
normal, en paralelo con lo que usan hoy. El paralelo es incómodo y es el punto: es lo que
permite volver atrás sin haber perdido nada.

| Día | Actividad | Responsable |
|---|---|---|
| **Lun 24** | Sesión de arranque del piloto (1 h) | Riesgos |
| **Lun 24 – Jue 27** | Uso real: registrar eventos, actualizar planes, medir indicadores | Piloto |
| **Mar 25** | Primera revisión de incidencias | CISO + Sistemas |
| **Jue 27** | Segunda revisión y ajustes | CISO + Sistemas |
| **Jue 27** | Verificar la pista de auditoría con el área de Auditoría Interna | Auditoría |
| **Vie 28** | **Decisión de continuar o postergar** | CISO |

**Qué se observa durante el piloto:**

- ¿Entra la gente sin ayuda? ¿Alguien se quedó sin perfil y no supo qué hacer?
- ¿Llegan los avisos por correo? ¿A quién corresponde?
- ¿La pista de auditoría registra lo que Auditoría Interna necesita ver?
- ¿Cuánto tarda una persona en registrar un evento de pérdida?
- ¿Aparece algún error que las 1 062 pruebas no cubrían?

---

### Semana 4 — Capacitación y salida a producción
**31 de agosto al 4 de septiembre**

| Día | Actividad | Responsable | Duración |
|---|---|---|---|
| **Lun 31** | Capacitación · perfil Consulta (jefaturas, Comité) | Riesgos | 1 h |
| **Lun 31** | Capacitación · perfil Operativo (registro de eventos, planes) | Riesgos | 2 h |
| **Mar 1 sep** | Capacitación · perfil Riesgos (matriz, controles, KRI) | Riesgos | 3 h |
| **Mar 1 sep** | Capacitación · Administración (CISO y suplente) | Sistemas | 2 h |
| **Mié 2 sep** | Carga final de datos y congelamiento | Riesgos | — |
| **Mié 2 sep** | Incorporar al resto del personal al grupo de Entra y asignar perfiles | Sistemas + CISO | — |
| **Mié 2 sep** | Respaldo completo previo a la salida | Sistemas | — |
| **Jue 3 sep** | **Salida a producción** | Todos | — |
| **Jue 3 sep** | Acompañamiento presencial durante la jornada | Sistemas + Riesgos | — |
| **Vie 4 sep** | Acompañamiento y cierre de la primera semana | Riesgos | — |

**Criterios de salida (todos deben cumplirse):**

- [ ] Las 1 145 verificaciones pasan en el servidor de producción
- [ ] El cambio de esquema está aplicado y la base respaldada antes y después
- [ ] Se entra por HTTPS con certificado válido
- [ ] `COOKIE_SECURE=true` y `PROXY_CONFIABLE=true`
- [ ] `SECRET_KEY` es propia, larga y aleatoria — no la de ejemplo
- [ ] `DOCS_HABILITADAS=false` en producción
- [ ] Respaldo automático **probado con una restauración real**
- [ ] El `.env` está respaldado, cifrado y separado de la base
- [ ] Entra ID apunta al inquilino real, con el grupo correcto
- [ ] La cuenta administradora local entra con contraseña propia (no la de ejemplo)
- [ ] Todo el personal previsto tiene cuenta **y perfil asignado**
- [ ] Los avisos por correo llegan
- [ ] Auditoría Interna validó la pista de auditoría
- [ ] El apetito de riesgo está aprobado y registrado

---

### Semanas 5 y 6 — Estabilización
**7 al 18 de septiembre**

| Cuándo | Actividad |
|---|---|
| Semana del 7 | Revisión diaria de incidencias. Ajustes menores. |
| Vie 11 sep | Primera revisión de la pista de auditoría en operación real |
| Semana del 14 | Revisión semanal. Cierre de observaciones del piloto. |
| Vie 18 sep | **Acta de cierre del proyecto** y traspaso a operación |

---

## 6 · Responsabilidades

| Rol | Quién | Responsabilidad |
|---|---|---|
| **Patrocinador** | Gerencia General / Comité de Riesgos | Aprueba el apetito. Respalda el uso obligatorio. |
| **Líder técnico** | CISO | Decide configuración, perfiles y criterios de salida |
| **Infraestructura** | Sistemas / TI | Servidor, red, certificado, Entra ID, correo, respaldos |
| **Contenido** | Jefatura de Riesgos | Matriz, controles, planes, KRI, capacitación |
| **Validación** | Auditoría Interna | Verifica la pista de auditoría y la trazabilidad |
| **Piloto** | 6-8 personas de dos áreas | Uso real durante la semana 3 |

---

## 7 · Riesgos del proyecto

| Riesgo | Probabilidad | Impacto | Cómo se atiende |
|---|---|---|---|
| La matriz actual no está en formato cargable | Media | Alto | Revisar el formato **esta semana**, antes del lunes |
| El apetito no está aprobado a tiempo | Media | Alto | Agendar el Comité antes del 28 de agosto |
| Sistemas no puede dedicar tiempo en la semana 1 | Media | Alto | Confirmar disponibilidad antes de comprometer la fecha |
| El certificado TLS demora | Media | Medio | Solicitarlo hoy; se puede salir con certificado interno |
| Nadie recibe los correos y no se nota | Media | Medio | Prueba de envío el viernes 14 y verificación en el piloto |
| Cuellos de botella en la asignación de perfiles | Alta | Bajo | Reservar tiempo el 2 de septiembre, o pedir asignación en lote |
| Se restaura la base sin el `.env` y nadie puede entrar | Baja | **Crítico** | Prueba de restauración el viernes 14, con el `.env` incluido |
| El usuario de base no tiene permiso `ALTER` y el sistema no arranca | Media | Alto | Confirmarlo con el DBA antes del lunes; si no, ejecutar el DDL a mano |

---

## 8 · Hitos posteriores a la salida

Dos fechas que no dependen de la entidad y conviene tener agendadas:

| Fecha | Qué pasa | Qué hay que hacer |
|---|---|---|
| **Vencimiento del secreto de Entra** (según lo que se fije al crearlo) | La sincronización y el ingreso con Microsoft dejan de funcionar | Renovarlo en el portal y actualizar `ENTRA_CLIENT_SECRET` |
| **Fin de diciembre de 2026** | Microsoft desactiva por defecto la autenticación básica para SMTP AUTH | Migrar a envío por Microsoft Graph, o a un relé SMTP interno |

**Recomendación:** poner los dos como recordatorio en la agenda del área ahora, no después. El
primero se manifiesta como un error 401 de un día para otro; el segundo, como avisos que dejan
de llegar sin que nadie lo note.

---

## 9 · Manuales disponibles

| Documento | Para quién | Contenido |
|---|---|---|
| `MANUAL_INSTALACION.md` | Sistemas | Instalación paso a paso |
| `MANUAL_AZURE.md` | Sistemas | Conexión con Entra ID: registro, permisos, grupo, diagnóstico |
| `MANUAL_CORREO.md` | Sistemas | Servidor de correo, buzón compartido, reglas de vigilancia |
| `MANUAL_MAC.md` | Sistemas | Instalación en macOS |
| `README.md` | Sistemas | Documentación técnica completa |
| `REPORTE_funcionalidad_DAAS.md` | Riesgos / Auditoría | Qué hace el sistema, funcionalidad por funcionalidad |
| `MANUAL_USUARIO.md` | Todo el personal | Pantalla por pantalla: entrar, riesgos, controles, planes, eventos, KRI, reportes |
| `MANUAL_ADMINISTRADOR.md` | CISO y suplente | Las 17 pestañas de Administración, parámetros, metodología, auditoría y tareas periódicas |
| `SGR_Guia_Visual.html` / `.pdf` | Todo el personal | **Guía paso a paso ilustrada**: diez tareas con las pantallas dibujadas y cada paso señalado sobre la imagen. Es el material de la capacitación. |

Los dos manuales de usuario son el material de la capacitación de la semana 4. **Conviene
revisarlos después del piloto**, con las dudas reales que aparezcan y no con las que uno imagina:
la sección de preguntas frecuentes se escribe sola durante esa semana.

---

## 10 · Herramientas de verificación

| Comando | Para qué |
|---|---|
| `python scripts/verificar.py` | Verificación completa: 1 145 comprobaciones |
| `python scripts/revisar_conexion.py` | A qué base está conectado, y por qué no si falla
| `python scripts/migrar_base.py --revisar` | Comprueba un destino antes de copiar datos
| `python scripts/diagnostico_entra.py` | Qué ve el sistema de Azure: permisos, grupo, miembros |
| `python scripts/diagnostico_entra.py correo@b89.io` | Por qué una persona concreta entra o no entra |

Desde la interfaz:

- **Administración → Directorio corporativo → Probar conexión**
- **Administración → Directorio corporativo → ¿Por qué esta persona no puede entrar?**
- **Administración → Vigilancia → Enviar prueba** (correo)
- **Administración → Vigilancia → Revisar ahora** (fuerza una evaluación de las reglas)

---

*Documento preparado el 7 de agosto de 2026. Las fechas son tentativas y dependen de la
confirmación de las decisiones D1 a D5.*
