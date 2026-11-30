import os
from collections.abc import Generator

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./teamsync.db")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)


# Columnas agregadas después de la primera versión. create_all no modifica tablas que ya
# existen, así que se agregan aquí para no tener que borrar la base de datos al actualizar.
COLUMNAS_NUEVAS = {
    "actividad": {
        "fecha_limite": "DATE",
        "propuesta_visible": "BOOLEAN NOT NULL DEFAULT 1",
    },
}


def asegurar_columnas() -> None:
    inspector = inspect(engine)
    tablas = set(inspector.get_table_names())
    with engine.begin() as conexion:
        for tabla, columnas in COLUMNAS_NUEVAS.items():
            if tabla not in tablas:
                continue
            existentes = {c["name"] for c in inspector.get_columns(tabla)}
            for nombre, tipo in columnas.items():
                if nombre not in existentes:
                    if engine.dialect.name == "postgresql":
                        tipo = tipo.replace("DEFAULT 1", "DEFAULT TRUE")
                    conexion.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}"))


def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(engine)
    asegurar_columnas()


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
