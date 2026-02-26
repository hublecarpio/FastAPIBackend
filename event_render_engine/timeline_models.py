"""
Modelos Pydantic para Event Timeline Rendering
Completamente aislado de los modelos existentes.
"""

from typing import List, Optional, Literal, Union
from pydantic import BaseModel, Field, validator
from pathlib import Path


class TimelineEvent(BaseModel):
    """Evento base en la línea de tiempo"""
    type: str
    start: float = Field(..., ge=0, description="Tiempo de inicio en segundos")
    end: float = Field(..., ge=0, description="Tiempo de fin en segundos")
    
    @validator('end')
    def validate_end_after_start(cls, v, values):
        if 'start' in values and v <= values['start']:
            raise ValueError('end debe ser mayor que start')
        return v


class SubtitleEvent(TimelineEvent):
    """Evento de subtítulo con estilos"""
    type: Literal["subtitle"] = "subtitle"
    text: str = Field(..., description="Texto del subtítulo")
    style: Literal["normal", "highlight", "emphasis"] = "normal"
    x: Union[int, Literal["left", "center", "right"]] = "center"
    y: int = Field(100, ge=0, le=1080, description="Posición Y (0-1080)")
    font_size: int = Field(40, ge=10, le=100)
    font_color: str = Field("#FFFFFF", regex="^#[0-9A-Fa-f]{6}$")
    background_color: Optional[str] = Field(None, regex="^#[0-9A-Fa-f]{6}$")
    background_opacity: float = Field(0.7, ge=0, le=1)


class ImageOverlayEvent(TimelineEvent):
    """Evento de overlay de imagen con animaciones"""
    type: Literal["image_overlay"] = "image_overlay"
    asset_path: str = Field(..., description="Ruta al archivo de imagen")
    x: Union[int, Literal["left", "center", "right"]] = "center"
    y: Union[int, Literal["top", "center", "bottom"]] = "center"
    width: Optional[int] = Field(None, ge=1, description="Ancho en píxeles")
    height: Optional[int] = Field(None, ge=1, description="Alto en píxeles")
    opacity: float = Field(1.0, ge=0, le=1, description="Opacidad (0-1)")
    animation: Optional[Literal["pop", "fade", "slide_in", "none"]] = "none"
    scale_factor: float = Field(1.0, ge=0.1, le=5.0, description="Factor de escala para animaciones")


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
    
    @validator('duration')
    def validate_duration_consistency(cls, v, values):
        if 'events' in values:
            for event in values['events']:
                if event.end > v:
                    raise ValueError(f'Evento termina en {event.end}s pero duración total es {v}s')
        return v


class RenderRequest(BaseModel):
    """Request para el endpoint de renderizado"""
    base_video_path: str = Field(..., description="Ruta al video base")
    audio_path: Optional[str] = Field(None, description="Ruta al audio (opcional, reemplaza audio original)")
    timeline: TimelineRequest = Field(..., description="Timeline con eventos")
    output_name: Optional[str] = Field(None, description="Nombre personalizado del output")
    
    @validator('base_video_path')
    def validate_video_exists(cls, v):
        path = Path(v)
        if not path.exists():
            raise ValueError(f'Video base no encontrado: {v}')
        if not path.is_file():
            raise ValueError(f'Ruta no es un archivo: {v}')
        return v
    
    @validator('audio_path')
    def validate_audio_exists(cls, v):
        if v is None:
            return v
        path = Path(v)
        if not path.exists():
            raise ValueError(f'Audio no encontrado: {v}')
        if not path.is_file():
            raise ValueError(f'Ruta no es un archivo: {v}')
        return v