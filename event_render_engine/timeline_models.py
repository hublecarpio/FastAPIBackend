"""
Modelos Pydantic para Event Timeline Rendering
Integrado con el pipeline basado en URLs (base_video_url, audio_url, asset_urls).
"""

from typing import List, Optional, Literal, Union
from pydantic import BaseModel, Field, field_validator, model_validator, HttpUrl


class TimelineEvent(BaseModel):
    """Evento base en la línea de tiempo"""
    type: str
    start: float = Field(..., ge=0, description="Tiempo de inicio en segundos")
    end: float = Field(..., ge=0, description="Tiempo de fin en segundos")

    @field_validator("end")
    @classmethod
    def validate_end_after_start(cls, v, info):
        if info.data.get("start") is not None and v <= info.data["start"]:
            raise ValueError("end debe ser mayor que start")
        return v


class SubtitleEvent(TimelineEvent):
    """Evento de subtítulo con estilos"""
    type: Literal["subtitle"] = "subtitle"
    text: str = Field(..., description="Texto del subtítulo (puede incluir tags ASS karaoke {\\kf})")
    style: Literal["normal", "highlight", "emphasis"] = "normal"
    x: Union[int, Literal["left", "center", "right"]] = "center"
    y: int = Field(100, ge=0, le=1080, description="Posición Y (0-1080)")
    font_size: int = Field(40, ge=10, le=100)
    font_color: str = Field("#FFFFFF", pattern="^#[0-9A-Fa-f]{6}$")
    font_family: Optional[str] = Field("Arial", description="Familia de fuente (ej. Arial, Open Sans)")
    background_color: Optional[str] = Field(None, pattern="^#[0-9A-Fa-f]{6}$")
    background_opacity: float = Field(0.7, ge=0, le=1)
    stroke_color: Optional[str] = Field(None, pattern="^#[0-9A-Fa-f]{6}$")
    stroke_width: Optional[int] = Field(None, ge=0, le=20)
    word_styles: Optional[List[dict]] = Field(None, description="Por palabra: [{\"word\": \"...\", \"style\": \"highlight\"|\"impact\"|\"script\"|\"normal\"}]")


class ImageOverlayEvent(TimelineEvent):
    """Evento de overlay de imagen con animaciones. Usar asset_index para URLs (índice en asset_urls) o asset_path para ruta local."""
    type: Literal["image_overlay"] = "image_overlay"
    asset_path: Optional[str] = Field(None, description="Ruta local al archivo de imagen (cuando no se usa asset_index)")
    asset_index: Optional[int] = Field(None, ge=0, description="Índice en asset_urls del request (0-based)")
    x: Union[int, Literal["left", "center", "right"]] = "center"
    y: Union[int, Literal["top", "center", "bottom"]] = "center"
    width: Optional[int] = Field(None, ge=1, description="Ancho en píxeles")
    height: Optional[int] = Field(None, ge=1, description="Alto en píxeles")
    opacity: float = Field(1.0, ge=0, le=1, description="Opacidad (0-1)")
    animation: Optional[Literal["pop", "fade", "slide_in", "none"]] = "none"
    scale_factor: float = Field(1.0, ge=0.1, le=5.0, description="Factor de escala para animaciones")

    @model_validator(mode="after")
    def asset_path_or_index(self):
        path, idx = self.asset_path, self.asset_index
        if (path is None or path == "") and idx is None:
            raise ValueError("Debe especificar asset_path o asset_index")
        if path and idx is not None:
            raise ValueError("Especifique solo asset_path o asset_index, no ambos")
        return self


class BlurEffectEvent(TimelineEvent):
    """Evento de efecto blur temporal"""
    type: Literal["blur_effect"] = "blur_effect"
    intensity: float = Field(5.0, ge=0.1, le=20.0, description="Intensidad del blur (0.1-20)")
    region: Optional[Literal["full", "top", "bottom", "left", "right"]] = "full"
    x: Optional[int] = Field(None, description="Posición X del centro del blur")
    y: Optional[int] = Field(None, description="Posición Y del centro del blur")
    radius: Optional[int] = Field(None, ge=1, description="Radio del blur en píxeles")


class ColorFilterEvent(TimelineEvent):
    """Evento de filtro de color"""
    type: Literal["color_filter"] = "color_filter"
    filter_type: Literal["sepia", "grayscale", "vintage", "invert"] = "sepia"
    intensity: float = Field(1.0, ge=0, le=1, description="Intensidad del filtro")


class TimelineRequest(BaseModel):
    """Request completo para timeline rendering"""
    duration: float = Field(..., gt=0, description="Duración total del video en segundos")
    events: List[Union[SubtitleEvent, ImageOverlayEvent, BlurEffectEvent, ColorFilterEvent]] = Field(
        default_factory=list,
        description="Lista de eventos en la línea de tiempo"
    )
    
    @field_validator("duration")
    @classmethod
    def validate_duration_consistency(cls, v, info):
        events = info.data.get("events") or []
        for event in events:
            if event.end > v:
                raise ValueError(f"Evento termina en {event.end}s pero duración total es {v}s")
        return v


class RenderRequest(BaseModel):
    """Request para el endpoint de renderizado. Usa URLs; los archivos se descargan a temporal automáticamente."""
    base_video_url: HttpUrl = Field(..., description="URL del video base")
    audio_url: Optional[HttpUrl] = Field(None, description="URL del audio (opcional, reemplaza audio del video)")
    asset_urls: Optional[List[HttpUrl]] = Field(None, description="URLs de imágenes para image_overlay (se referencian por asset_index en eventos)")
    timeline: TimelineRequest = Field(..., description="Timeline con eventos")
    output_name: Optional[str] = Field(None, description="Nombre personalizado del output (sin extensión)")
    job_id: Optional[str] = Field(None, description="ID del job para subir resultado a MinIO final/{job_id}/video.mp4")
    background_music_url: Optional[HttpUrl] = Field(None, description="URL de música de fondo (opcional, se mezcla al 7% con la voz)")