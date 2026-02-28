"""
Planner API: POST /planner/generate_timeline
Genera timeline + asset_prompts a partir de la respuesta del karaoke.
"""

from fastapi import APIRouter, HTTPException

from .models import GenerateTimelineRequest, GenerateTimelineResponse
from .timeline_builder import build_timeline


router = APIRouter(prefix="/planner", tags=["Planner API"])


@router.post("/generate_timeline", response_model=GenerateTimelineResponse)
def generate_timeline(request: GenerateTimelineRequest):
    """
    Recibe la respuesta del karaoke (lista de palabras con start/end) y devuelve:

    - **asset_prompts**: lista de prompts sugeridos para generar imágenes/B-roll (orden = asset_index).
    - **timeline**: duration + events compatibles con event_render_engine (subtítulos agrupados 3–5 palabras
      e image_overlay con asset_index 0, 1, 2…).

    No genera imágenes ni llama a IA; solo heurísticas (palabras clave por lista visual, sustantivos, longitud).
    """
    try:
        words = request.words
        if not words:
            raise HTTPException(status_code=400, detail="Se requiere al menos una palabra con timing.")

        duration = max(w.end for w in words) if words else 0.0
        if duration <= 0:
            raise HTTPException(status_code=400, detail="La duración derivada debe ser mayor que 0.")

        asset_prompts, timeline = build_timeline(words, duration=duration)
        return GenerateTimelineResponse(asset_prompts=asset_prompts, timeline=timeline)

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generando timeline: {e}")
