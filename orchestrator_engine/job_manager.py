"""
Gestor de jobs del Orchestrator: persistencia en PostgreSQL con fallback en memoria.
Estados: PENDING, RUNNING, FAILED, COMPLETED.
Usa la misma conexión de app.core.database.
"""

import threading
import time
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

class JobStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# Fallback en memoria si la DB falla
_store: dict[str, dict] = {}
_lock = threading.Lock()


def _job_to_dict(job_id: str, status: str, current_step: Optional[str], progress: Optional[int],
                 result_url: Optional[str], error: Optional[str], payload: dict,
                 created_at: Optional[str], updated_at: Optional[str]) -> dict:
    return {
        "job_id": job_id,
        "status": status,
        "current_step": current_step,
        "progress": progress,
        "result_url": result_url,
        "error": error,
        "payload": payload or {},
        "created_at": created_at or _now_iso(),
        "updated_at": updated_at or _now_iso(),
    }


def create_job(payload: Optional[dict] = None) -> str:
    """Crea un job en estado PENDING y devuelve job_id. Inserta en DB o en memoria si falla."""
    job_id = str(uuid.uuid4())
    try:
        from app.core.database import SessionLocal, engine
        from app.core.database import Base
        from .db_models import OrchestratorJob

        if engine is not None and SessionLocal is not None:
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
    except Exception:
        pass
    with _lock:
        _store[job_id] = _job_to_dict(
            job_id, JobStatus.PENDING.value, None, 0, None, None, payload or {},
            _now_iso(), _now_iso(),
        )
    return job_id


def get_job(job_id: str) -> Optional[dict]:
    """Devuelve el estado del job o None si no existe. Lee desde DB o memoria."""
    try:
        from app.core.database import SessionLocal
        from .db_models import OrchestratorJob

        if SessionLocal is not None:
            session = SessionLocal()
            try:
                from sqlalchemy import select
                job = session.execute(select(OrchestratorJob).where(OrchestratorJob.id == uuid.UUID(job_id))).scalar_one_or_none()
                if job is not None:
                    return job.to_dict()
            finally:
                session.close()
    except Exception:
        pass
    with _lock:
        return _store.get(job_id)


def update_job(
    job_id: str,
    *,
    status: Optional[JobStatus] = None,
    current_step: Optional[str] = None,
    progress: Optional[int] = None,
    result_url: Optional[str] = None,
    error: Optional[str] = None,
    **extra: Any,
) -> None:
    """Actualiza campos del job. Solo se modifican los argumentos no None. DB o memoria."""
    try:
        from app.core.database import SessionLocal
        from .db_models import OrchestratorJob

        if SessionLocal is not None:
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
                if error is not None:
                    job.error = error
                for k, v in extra.items():
                    if v is not None and hasattr(job, k):
                        setattr(job, k, v)
                job.updated_at = datetime.now(timezone.utc)
                session.commit()
                return
            finally:
                session.close()
    except Exception:
        pass
    with _lock:
        if job_id not in _store:
            return
        job = _store[job_id]
        if status is not None:
            job["status"] = status.value
        if current_step is not None:
            job["current_step"] = current_step
        if progress is not None:
            job["progress"] = progress
        if result_url is not None:
            job["result_url"] = result_url
        if error is not None:
            job["error"] = error
        for k, v in extra.items():
            if v is not None:
                job[k] = v
        job["updated_at"] = _now_iso()
