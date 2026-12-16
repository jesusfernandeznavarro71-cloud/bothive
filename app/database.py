from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import DB_PATH
from .models import Base

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def _ensure_schema() -> None:
    """Apply tiny additive migrations for existing SQLite databases."""
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(servers)")}
        if "extra_packages" not in cols:
            conn.exec_driver_sql(
                "ALTER TABLE servers ADD COLUMN extra_packages VARCHAR(255) NOT NULL DEFAULT ''"
            )


def init_db() -> None:
    Base.metadata.create_all(engine)
    _ensure_schema()


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
