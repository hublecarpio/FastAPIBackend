"""
Gestor de jobs del Orchestrator: persistencia exclusiva en PostgreSQL.
Estados: PENDING, RUNNING, FAILED, COMPLETED.
Usa la misma conexión de app.core.database.
Sin fallback a memoria: si la DB falla, se lanza excepción.
"""

import logging
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

logger = logging.getLogger(__name__)


class JobStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"


def create_job(payload: Optional[dict] = None) -> str:
    """Crea un job en estado PENDING y devuelve job_id. Inserta en Postgres. Falla si la DB no está disponible."""
    try:
        from app.core.database import SessionLocal, engine
        from app.core.database import Base
        from .db_models import OrchestratorJob

        if engine is None or SessionLocal is None:
            raise RuntimeError("Base de datos no configurada (DATABASE_URL). No se puede crear job en memoria.")
        job_id = str(uuid.uuid4())
        Base.metadata.create_all(bind=engine)
        session = SessionLocal()
        try:
            job = OrchestratorJob(
                id=uuid.UUID(job_id),
                status=JobStatus.PENDING.value,
                current_step=None,
                progress=0,
                result_url=None,
                error=None,
                payload_json=payload or {},
            )
            session.add(job)
            session.commit()
            return job_id
        finally:
            session.close()
    except Exception as e:
        logger.exception("Error usando base de datos en job_manager")
        raise


def get_job(job_id: str) -> Optional[dict]:
    """Devuelve el estado del job o None si no existe. Lee desde Postgres. Falla si la DB no está disponible."""
    try:
        from app.core.database import SessionLocal
        from .db_models import OrchestratorJob

        if SessionLocal is None:
            raise RuntimeError("Base de datos no configurada (DATABASE_URL). No se puede leer job.")
        session = SessionLocal()
        try:
            from sqlalchemy import select
            job = session.execute(select(OrchestratorJob).where(OrchestratorJob.id == uuid.UUID(job_id))).scalar_one_or_none()
            if job is not None:
                return job.to_dict()
            return None
        finally:
            session.close()
    except Exception as e:
        logger.exception("Error usando base de datos en job_manager")
        raise


def update_job(
    job_id: str,
    *,
    status: Optional[JobStatus] = None,
    current_step: Optional[str] = None,
    progress: Optional[int] = None,
    result_url: Optional[str] = None,
    error: Optional[str] = None,
    clear_result_url: bool = False,
    clear_error: bool = False,
    **extra: Any,
) -> None:
    """Actualiza campos del job. Solo se modifican los argumentos no None. clear_*=True fuerza el campo a None."""
    try:
        from app.core.database import SessionLocal
        from .db_models import OrchestratorJob

        if SessionLocal is None:
            raise RuntimeError("Base de datos no configurada (DATABASE_URL). No se puede actualizar job.")
        session = SessionLocal()
        try:
            from sqlalchemy import select
            job = session.execute(select(OrchestratorJob).where(OrchestratorJob.id == uuid.UUID(job_id))).scalar_one_or_none()
            if job is None:
                return
            if status is not None:
                job.status = status.value
            if current_step is not None:
                job.current_step = current_step
            if progress is not None:
                job.progress = progress
            if result_url is not None:
                job.result_url = result_url
            elif clear_result_url:
                job.result_url = None
            if error is not None:
                job.error = error
            elif clear_error:
                job.error = None
            for k, v in extra.items():
                if v is not None and hasattr(job, k):
                    setattr(job, k, v)
            job.updated_at = datetime.now(timezone.utc)
            session.commit()
        finally:
            session.close()
    except Exception as e:
        logger.exception("Error usando base de datos en job_manager")
        raise
