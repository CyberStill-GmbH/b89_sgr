# Pasar a PostgreSQL

El sistema funciona con SQLite sin configurar nada, y con PostgreSQL en cuanto `DATABASE_URL`
apunte a uno. **No hay que cambiar ningún modelo ni ninguna consulta**: las 44 tablas se
generan igual en los dos motores, y lo único específico de SQLite —los `PRAGMA` del arranque y
un par de pasos de migración— ya se ramifica por dialecto.

## Por qué conviene, y por qué no es sólo por los tipos

La razón que suele darse es que SQLite aceptó el texto `"Primera"` en una columna `INTEGER`.
Es cierto —SQLite tiene *afinidad* de tipos, no tipos— pero es la razón más débil: el sistema
ya normaliza eso al arrancar y la salida lo tolera.

Las dos que pesan de verdad en una entidad supervisada:

**SQLite serializa las escrituras.** Sólo un proceso escribe a la vez. Con varias personas
trabajando la matriz, aprobando riesgos y reportando avances simultáneamente, aparecen
bloqueos, y no hay ajuste que lo evite: es cómo está hecho.

**No tiene recuperación a un punto en el tiempo.** Cuando una revisión pregunte por la política
de respaldo de un sistema que sostiene la gestión de riesgos de la entidad, «copiamos el
archivo cada noche» es una respuesta incómoda. Postgres permite restaurar al minuto anterior
al incidente.

Con una sola persona usando el sistema, SQLite es perfectamente razonable y tiene la ventaja
de no depender de nadie. Con un equipo, no.

## Antes de empezar

- Una base vacía creada en el servidor, una **por entidad**: la separación entre B89 Payments
  y B89 S.A. la sigue dando el motor, igual que con dos archivos.
- Un usuario con permiso para crear tablas en esa base.
- El sistema **detenido**.
- Un respaldo del archivo SQLite. El traspaso no lo toca, pero es la red de la que se tira si
  algo sale distinto de lo previsto.

## El traspaso

```bash
pip install -r requirements.txt        # trae el driver de Postgres

# 1. Ver qué se copiaría, sin conectarse todavía a nada
PYTHONPATH=. python scripts/migrar_a_postgres.py \
    --origen sqlite:///./datos/sgr_payments.db \
    --destino postgresql+psycopg://usuario:clave@servidor:5432/sgr_payments \
    --ensayo

# 2. Hacerlo
PYTHONPATH=. python scripts/migrar_a_postgres.py \
    --origen sqlite:///./datos/sgr_payments.db \
    --destino postgresql+psycopg://usuario:clave@servidor:5432/sgr_payments
```

El guion crea el esquema, copia las filas en el orden de sus dependencias y **ajusta las
secuencias de identificadores**. Ese último paso es el que casi siempre se olvida al migrar a
Postgres: el contador de cada columna autoincremental no avanza al insertar filas con su
identificador explícito, y el primer registro que alguien cree después choca con uno que ya
existe. El error aparece al estrenar el sistema, que es el peor momento.

Después, en el `.env` de esa instalación:

```
DATABASE_URL=postgresql+psycopg://usuario:clave@servidor:5432/sgr_payments
```

## Al arrancar

Comprueba una pantalla de cada módulo —riesgos, controles, planes, proyectos, tareas, accesos,
reportes— antes de retirar el archivo SQLite. El original queda intacto, así que volver atrás
es devolver `DATABASE_URL` a donde estaba.

## Lo que este sistema NO ha probado

El esquema se verificó compilando las 44 tablas contra el dialecto de PostgreSQL, y el guion de
traspaso se probó en seco sobre una base real de SQLite. Pero **no se ha ejecutado contra un
servidor PostgreSQL vivo**, porque el entorno donde se desarrolló no tiene uno.

En la práctica eso significa: haz el traspaso primero en un entorno de prueba, recorre las
pantallas, y sólo entonces en producción. Es lo que habría que hacer igualmente con un cambio
de motor de base de datos, pero conviene decirlo en lugar de dar por supuesto que funcionará a
la primera.
