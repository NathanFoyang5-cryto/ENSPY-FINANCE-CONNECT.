"""Connexion à la base (SQLite en local, PostgreSQL en déploiement)."""
from __future__ import annotations

import os

from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)
_engine = None


def init_engine(url: str):
    global _engine
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
        path = url.replace("sqlite:///", "", 1)
        if path and path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if url.startswith("postgres://"):  # format fourni par certains hébergeurs
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    _engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    SessionLocal.configure(bind=_engine)
    return _engine


def create_schema(environment: str) -> None:
    """Crée les tables et vérifie que la base appartient bien à l'environnement courant."""
    from backend.models import AppMeta  # import local pour éviter les cycles

    Base.metadata.create_all(_engine)
    _add_missing_columns()
    with SessionLocal() as db:
        meta = db.get(AppMeta, "environment")
        if meta is None:
            db.add(AppMeta(key="environment", value=environment))
            db.commit()
        elif meta.value != environment:
            raise RuntimeError(
                f"Cette base appartient à l'environnement '{meta.value}' et ne peut pas "
                f"être utilisée en '{environment}'. Configurez une DATABASE_URL distincte."
            )


def _add_missing_columns() -> None:
    """Ajoute les colonnes apparues après la création d'une base existante (sans outil de migration)."""
    from sqlalchemy import inspect, text

    from backend.models import User

    existing = {c["name"] for c in inspect(_engine).get_columns(User.__tablename__)}
    with _engine.begin() as conn:
        for col in User.__table__.columns:
            if col.name not in existing:
                ddl = col.type.compile(dialect=_engine.dialect)
                default = " DEFAULT 0" if col.name == "payment_pin_failures" else ""
                conn.execute(text(f'ALTER TABLE {User.__tablename__} ADD COLUMN {col.name} {ddl}{default}'))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


__all__ = ["Base", "SessionLocal", "init_engine", "create_schema", "get_db", "select"]
