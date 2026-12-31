"""Motor de base de datos, sesiones y base declarativa."""
from __future__ import annotations

import logging

from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import settings

# Se importa por su efecto: registra los ajustes de tipos para SQL Server. Debe ocurrir antes de
# que se compile cualquier definición de tabla, así que va acá y no donde se usa.
from app.core import dialecto_mssql  # noqa: F401

es_sqlite = settings.DATABASE_URL.startswith("sqlite")

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.SQL_ECHO,
    future=True,
    # Comprueba la conexión antes de usarla: un reinicio o mantenimiento del servidor de base
    # deja muertas las del pool, y sin esto la primera petición posterior fallaría.
    pool_pre_ping=not es_sqlite,
    connect_args={"check_same_thread": False} if es_sqlite else {},
)

if es_sqlite:

    @event.listens_for(engine, "connect")
    def _pragmas(conexion, _registro):
        cur = conexion.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        # Sin esto, una escritura que encuentra la base ocupada falla en el acto con
        # «database is locked». Con el tiempo de espera, aguarda su turno: es la diferencia
        # entre que dos personas puedan trabajar a la vez y que una pierda su registro.
        # No convierte SQLite en multiusuario —para eso está PostgreSQL— pero sostiene a un
        # equipo pequeño sin errores espurios.
        cur.execute(f"PRAGMA busy_timeout={settings.SQLITE_ESPERA_MS}")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def ahora() -> datetime:
    """
    Marca de tiempo actual en UTC, sin zona horaria y sin microsegundos.

    Las columnas DateTime se almacenan sin zona (SQLite las devuelve así), de modo que
    todo el sistema opera con instantes UTC «desnudos» y las comparaciones entre lo que
    se acaba de calcular y lo que se leyó de la base siempre son homogéneas.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


class Base(DeclarativeBase):
    """Base declarativa común a todo el modelo de datos."""


class Registro(Base):
    """Mixin de auditoría técnica: identificador y fechas de creación / modificación."""

    __abstract__ = True

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime, default=ahora, onupdate=ahora, nullable=False
    )


def obtener_sesion() -> Iterator[Session]:
    """Dependencia FastAPI: entrega una sesión y la cierra al terminar la petición."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


registro = logging.getLogger("sgr")


def init_db() -> None:
    """Crea el esquema si no existe y pone al día el de una instalación anterior."""
    from app.core.migraciones import migrar
    from app.domain import models  # noqa: F401  (registra los modelos en el metadata)

    # Las tablas que faltan por completo.
    Base.metadata.create_all(bind=engine)

    # Y lo que create_all NO hace: las columnas e índices que le faltan a una tabla que YA
    # existía. Sin esto, una versión que añade una columna deja la base anterior a medias y el
    # sistema falla en la primera consulta que la mencione, con un «no such column» que no
    # dice qué hacer. Es idempotente, así que correrlo en cada arranque no cuesta nada.
    hecho = migrar(engine)
    if any(hecho.values()):
        registro.info(
            "Esquema puesto al día: %d columna(s), %d ampliada(s), %d relleno(s), "
            "%d índice(s).",
            len(hecho["columnas"]), len(hecho["ampliadas"]),
            len(hecho["rellenos"]), len(hecho["indices"]),
        )
    if hecho.get("normalizados"):
        registro.warning(
            "Se normalizaron %d valor(es) que estaban guardados con el tipo equivocado: %s",
            len(hecho["normalizados"]), ", ".join(hecho["normalizados"][:6]),
        )
