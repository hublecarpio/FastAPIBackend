"""
Modelos Pydantic v2 para el Planner API.
Input: palabras con start/end (respuesta tipo karaoke).
Output: asset_prompts + timeline compatible con event_render_engine.
"""

from typing import List, Any, Literal, Union, Optional
from pydantic import BaseModel, Field, model_validator


# --- Input (respuesta del karaoke) ---


class KaraokeWord(BaseModel):
    """Una palabra con timing (como las que devuelve generate_karaoke_subtitles)."""
    word: str = Field(..., min_length=1, description="Texto de la palabra")
    start: float = Field(..., ge=0, description="Inicio en segundos")
    end: float = Field(..., ge=0, description="Fin en segundos")

    @staticmethod
    def from_overlay(overlay: dict) -> "KaraokeWord":
        """Construye desde un overlay típico del karaoke (text, start, end)."""
        return KaraokeWord(
            word=overlay.get("text", overlay.get("word", "")).strip(),
            start=float(overlay["start"]),
            end=float(overlay["end"]),
        )


class GenerateTimelineRequest(BaseModel):
    """
    Entrada: lista de palabras con start/end (como la respuesta del karaoke).
    Si se envía 'overlays' (respuesta cruda del karaoke), se convierte a 'words' internamente.
    use_style_transfer: experimental, planner devuelve solo visual_concept para Image-to-Image.
    subtitle_style: opcional; dict con y, font_size, font_color, stroke_color, stroke_width, background_color, background_opacity (pipeline render).
    styled_words: opcional; lista de {"word": str, "style": "highlight"|"impact"|"script"} para estilos por palabra en ASS.
    """
    words: List[KaraokeWord] = Field(..., min_length=1, description="Palabras con timing")
    subtitle_font_family: Optional[str] = Field("Arial", description="Fuente para subtítulos (ej. Arial, Open Sans)")
    use_style_transfer: Optional[bool] = Field(False, description="Experimental: solo visual_concept para transferencia de estilo")
    subtitle_style: Optional[dict] = Field(None, description="Estilo de subtítulos: y, font_size, font_color, stroke_color, stroke_width, background_color, background_opacity")
    styled_words: Optional[List[dict]] = Field(None, description="Palabras con estilo: [{\"word\": \"...\", \"style\": \"highlight\"|\"impact\"|\"script\"}]")

    @model_validator(mode="before")
    @classmethod
    def words_from_overlays(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        words = data.get("words")
        overlays = data.get("overlays")
        if not words and overlays:
            data = {
                **data,
                "words": [KaraokeWord.from_overlay(o).model_dump() for o in overlays],
            }
        return data


# --- Output: asset_prompts + timeline ---


class AssetPrompt(BaseModel):
    """Prompt sugerido para generar un asset (imagen/B-roll) en un intervalo."""
    prompt: str = Field(..., description="Texto del prompt para generación de imagen (fallback si style transfer falla)")
    start: float = Field(..., ge=0, description="Inicio en segundos")
    end: float = Field(..., ge=0, description="Fin en segundos")
    visual_concept: Optional[str] = Field(None, description="Objeto físico/concepto visual solo (ruta experimental style transfer)")


class TimelinePart(BaseModel):
    """Timeline compatible con event_render_engine (duration + events)."""
    duration: float = Field(..., gt=0, description="Duración total en segundos")
    events: List[dict] = Field(default_factory=list, description="Eventos (subtitle, image_overlay, etc.)")


class GenerateTimelineResponse(BaseModel):
    """
    Salida del planner: prompts por índice y timeline listo para event_render.
    Los image_overlay usan asset_index 0, 1, 2... en el mismo orden que asset_prompts.
    """
    asset_prompts: List[AssetPrompt] = Field(
        default_factory=list,
        description="Prompts sugeridos para cada asset (orden = asset_index)",
    )
    timeline: TimelinePart = Field(..., description="Timeline con subtítulos e image_overlay con asset_index")
