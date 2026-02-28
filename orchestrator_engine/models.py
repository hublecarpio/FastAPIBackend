"""
Modelos Pydantic para el Orchestrator API.
"""

from typing import Optional

from pydantic import BaseModel, Field


class OrchestrateRenderRequest(BaseModel):
    """Request para POST /orchestrate/render."""

    script: str = Field(..., min_length=1, description="Texto del guion para TTS y karaoke")
    avatar_id: str = Field(..., min_length=1, description="Id del avatar HeyGen")
    style: Optional[str] = Field(None, description="Estilo opcional (ej. corporativo)")


class OrchestrateRenderResponse(BaseModel):
    """Response de POST /orchestrate/render."""

    job_id: str = Field(..., description="Id del job creado")
    status: str = Field(..., description="Estado inicial (RUNNING)")


class JobStatusResponse(BaseModel):
    """Response de GET /orchestrate/status/{job_id}."""

    job_id: str = Field(..., description="Id del job")
    status: str = Field(..., description="PENDING | RUNNING | FAILED | COMPLETED")
    current_step: Optional[str] = Field(None, description="Paso actual del pipeline")
    progress: Optional[int] = Field(None, description="Progreso 0-100")
    result_url: Optional[str] = Field(None, description="URL publica del video final (si COMPLETED)")
    error: Optional[str] = Field(None, description="Mensaje de error (si FAILED)")
