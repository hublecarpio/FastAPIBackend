"""
Modelos Pydantic v2 para el Asset Engine.
Request: asset_prompts (compatible con salida del Planner).
Response: asset_urls (paths relativos /videos/{filename}).
"""

from typing import List
from pydantic import BaseModel, Field


class AssetPromptItem(BaseModel):
    """Un prompt para generar un asset (imagen). Compatible con Planner API."""
    prompt: str = Field(..., min_length=1, description="Prompt para generacion de imagen")
    start: float = Field(..., ge=0, description="Inicio en segundos")
    end: float = Field(..., ge=0, description="Fin en segundos")


class GenerateAssetsRequest(BaseModel):
    """Entrada: lista de asset_prompts (como POST /planner/generate_timeline)."""
    asset_prompts: List[AssetPromptItem] = Field(
        ...,
        min_length=1,
        description="Lista de prompts a generar como imagenes",
    )


class GenerateAssetsResponse(BaseModel):
    """Salida: URLs relativos para event_render; errors opcional por imagen fallida."""
    asset_urls: List[str] = Field(
        ...,
        description="Paths /videos/asset_xxx.png (mismo orden; vacio si fallo esa imagen)",
    )
    errors: List[dict] = Field(
        default_factory=list,
        description="Detalle de fallos por indice (index, prompt, error)",
    )
