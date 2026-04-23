"""
Registro de uso de tokens (Gemini, OpenAI) para cuantificación de coste.
Un solo punto de entrada: record_usage(). Persistencia en PostgreSQL con fallback a archivo.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

_USAGE_LOG_DIR = Path(os.environ.get("USAGE_LOG_DIR", "output")).resolve()
_USAGE_LOG_FILE = _USAGE_LOG_DIR / "api_usage.jsonl"


def record_usage(
    provider: str,
    model: str,
    job_id: Optional[str] = None,
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """
    Registra una llamada a API para historial de tokens/coste.
    No lanza excepciones; fallos de persistencia solo se loguean.
    """
    row = {
        "provider": provider,
        "model": model,
        "job_id": job_id,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "metadata": metadata,
        "created_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    try:
        _record_to_postgres(row)
    except Exception as e:
        logger.warning("record_usage: Postgres falló (%s), usando fallback", e)
        try:
            _record_to_file(row)
        except Exception as e2:
            logger.warning("record_usage: fallback a archivo falló: %s", e2)


def _record_to_postgres(row: dict) -> None:
    """Inserta en tabla api_usage si hay conexión."""
    try:
        from app.core.database import SessionLocal, engine
        from app.core.database import Base
        from orchestrator_engine.db_models import ApiUsage
    except ImportError:
        raise RuntimeError("DB not available")

    if engine is None or SessionLocal is None:
        raise RuntimeError("No database configured")

    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        usage = ApiUsage(
            provider=row["provider"],
            model=row["model"],
            job_id=row.get("job_id"),
            prompt_tokens=row.get("prompt_tokens"),
            completion_tokens=row.get("completion_tokens"),
            total_tokens=row.get("total_tokens"),
            extra_metadata=row.get("metadata"),
        )
        session.add(usage)
        session.commit()
    finally:
        session.close()


def _record_to_file(row: dict) -> None:
    """Append one JSON line a api_usage.jsonl."""
    _USAGE_LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_USAGE_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
