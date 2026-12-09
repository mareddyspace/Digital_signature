from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import timing
from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    # Neon (free plan) suspends the database after 5 idle minutes, which closes pooled connections:
    # test each connection before use and replace it if it was closed.
    return create_engine(url, pool_pre_ping=True)


engine = make_engine(settings.database_url)
timing.install(engine)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
