"""
Configuración centralizada del Orchestrator.
Carga ENV, valida credenciales obligatorias y expone Config (dataclass).
"""

import os
from dataclasses import dataclass
from typing import Optional


class OrchestratorConfigError(Exception):
    """Se lanza cuando falta alguna variable de entorno obligatoria."""


_REQUIRED = (
    "MINIO_ENDPOINT",
    "MINIO_ACCESS_KEY",
    "MINIO_SECRET_KEY",
    "MINIO_BUCKET",
    "MINIO_PUBLIC_BASE_URL",
    "ELEVEN_API_KEY",
    "HEYGEN_API_KEY",
)


@dataclass(frozen=True)
class Config:
    """Configuración del orchestrator desde variables de entorno."""

    minio_endpoint: str
    minio_access_key: str
    minio_secret_key: str
    minio_bucket: str
    minio_public_base_url: str
    minio_public_include_bucket: bool

    eleven_api_key: str
    heygen_api_key: str

    api_base_url: Optional[str] = None

    @staticmethod
    def validate() -> "Config":
        """
        Carga config desde ENV y valida que no falte ninguna variable obligatoria.
        Si falta alguna, lanza OrchestratorConfigError indicando EXACTAMENTE cuál.
        """
        env = os.environ
        missing = [name for name in _REQUIRED if not (env.get(name) or "").strip()]
        if missing:
            raise OrchestratorConfigError(
                f"Faltan variables de entorno obligatorias para el Orchestrator: {', '.join(sorted(missing))}. "
                "Configure las variables e intente de nuevo."
            )
        include_bucket = (env.get("MINIO_PUBLIC_INCLUDE_BUCKET") or "true").strip().lower() in ("1", "true", "yes")
        api_base = (env.get("API_BASE_URL") or "").strip() or None
        return Config(
            minio_endpoint=env["MINIO_ENDPOINT"].strip(),
            minio_access_key=env["MINIO_ACCESS_KEY"].strip(),
            minio_secret_key=env["MINIO_SECRET_KEY"].strip(),
            minio_bucket=env["MINIO_BUCKET"].strip(),
            minio_public_base_url=env["MINIO_PUBLIC_BASE_URL"].strip(),
            minio_public_include_bucket=include_bucket,
            eleven_api_key=env["ELEVEN_API_KEY"].strip(),
            heygen_api_key=env["HEYGEN_API_KEY"].strip(),
            api_base_url=api_base,
        )


def get_config() -> Config:
    """Devuelve la config validada; lanza OrchestratorConfigError si falta algo."""
    return Config.validate()
