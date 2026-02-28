"""
Conexión SQLAlchemy compartida para la aplicación.
Usar esta misma conexión/Base en módulos que necesiten persistencia (ej. orchestrator_engine).
"""

import os
from typing import Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

DATABASE_URL: Optional[str] = os.environ.get("DATABASE_URL", "").strip() or None

Base = declarative_base()

engine = create_engine(DATABASE_URL) if DATABASE_URL else None
SessionLocal: Optional[sessionmaker] = sessionmaker(autocommit=False, autoflush=False, bind=engine) if engine else None


def get_db_session() -> Optional[Session]:
    """Devuelve una sesión de DB; None si no hay conexión configurada."""
    if SessionLocal is None:
        return None
    return SessionLocal()
