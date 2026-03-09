"""
Modelos Pydantic para el Orchestrator API.
"""

from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


class SubtitleStyleRequest(BaseModel):
    """
    Personalización opcional de subtítulos para el pipeline.
    Todos los campos son opcionales; solo se envían al karaoke los no nulos.
    Si se omite subtitle_style en el render, se usan los defaults del servicio de karaoke.
    """
    y: Optional[int] = Field(None, description="Posición vertical del subtítulo (ej. 900)")
    font_size: Optional[int] = Field(None, description="Tamaño de fuente (ej. 48)")
    font_color: Optional[str] = Field(None, description="Color del texto en hex (ej. #FFFFFF)")
    highlight_color: Optional[str] = Field(None, description="Color de la palabra resaltada en modo highlight")
    inactive_color: Optional[str] = Field(None, description="Color del texto no resaltado en modo highlight")
    stroke_color: Optional[str] = Field(None, description="Color del borde (ej. #000000)")
    stroke_width: Optional[int] = Field(None, description="Grosor del borde (ej. 2)")
    background_color: Optional[str] = Field(None, description="Color de fondo en hex")
    background_opacity: Optional[float] = Field(None, ge=0, le=1, description="Opacidad del fondo 0-1")
    padding: Optional[int] = Field(None, description="Relleno alrededor del texto")
    align: Optional[str] = Field(None, description="Alineación: center, left, right")
    style_prompt: Optional[str] = Field(None, description="Descripción para que la IA genere estilo (ej. estilo TikTok neón)")


class OrchestrateRenderRequest(BaseModel):
    """Request para POST /orchestrate/render."""

    script: str = Field(..., min_length=1, description="Texto del guion para TTS y karaoke")
    avatar_id: Optional[str] = Field(None, min_length=1, description="(Compat) Un solo avatar. Se convierte a avatar_ids.")
    avatar_ids: Optional[List[str]] = Field(
        None,
        min_length=1,
        description="avatar_ids permite usar múltiples ángulos del avatar. El sistema rotará automáticamente entre ellos por segmento.",
    )
    style: Optional[str] = Field(None, description="Estilo opcional (ej. corporativo)")
    subtitle_style: Optional[SubtitleStyleRequest] = Field(
        None,
        description="Personalización opcional de subtítulos. Si se omite o vacío, se usan los valores por defecto del karaoke.",
    )

    @model_validator(mode="after")
    def ensure_avatar_ids(self) -> "OrchestrateRenderRequest":
        if self.avatar_ids and len(self.avatar_ids) > 0:
            return self
        if self.avatar_id:
            return self.model_copy(update={"avatar_ids": [self.avatar_id]})
        raise ValueError("avatar_ids debe contener al menos un elemento, o proporcionar avatar_id")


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
    payload_json: Optional[dict] = Field(None, description="Payload completo: script, avatar_ids, audio_url, asset_urls, base_video_url, etc.")
