"""
Planner API: POST /planner/generate_timeline
Genera timeline + asset_prompts a partir de la respuesta del karaoke.
Con PLANNER_USE_LLM=1 usa un modelo económico para mejorar los prompts de imagen.
"""

import os

from fastapi import APIRouter, HTTPException

from .models import GenerateTimelineRequest, GenerateTimelineResponse
from .timeline_builder import build_timeline, DEFAULT_SUBTITLE_Y
from .planner_llm import build_timeline_with_llm


router = APIRouter(prefix="/planner", tags=["Planner API"])


def _use_planner_llm() -> bool:
    return os.environ.get("PLANNER_USE_LLM", "").strip().lower() in ("1", "true", "yes")


@router.post("/generate_timeline", response_model=GenerateTimelineResponse)
def generate_timeline(request: GenerateTimelineRequest):
    """
    Recibe la respuesta del karaoke (lista de palabras con start/end) y devuelve:

    - **asset_prompts**: lista de prompts sugeridos para generar imágenes/B-roll (orden = asset_index).
    - **timeline**: duration + events compatibles con event_render_engine.

    Si PLANNER_USE_LLM está configurado (1/true/yes), usa gpt-4o-mini para mejorar los prompts.
    """
    try:
        words = request.words
        if not words:
            raise HTTPException(status_code=400, detail="Se requiere al menos una palabra con timing.")

        duration = max(w.end for w in words) if words else 0.0
        if duration <= 0:
            raise HTTPException(status_code=400, detail="La duración derivada debe ser mayor que 0.")

        font = getattr(request, "subtitle_font_family", None) or "Arial"
        use_style_transfer = getattr(request, "use_style_transfer", None) or False
        st = getattr(request, "subtitle_style", None) or {}
        subtitle_y = st.get("y") if st.get("y") is not None else DEFAULT_SUBTITLE_Y
        subtitle_font_size = st.get("font_size")
        subtitle_font_color = st.get("font_color")
        subtitle_stroke_color = st.get("stroke_color")
        subtitle_stroke_width = st.get("stroke_width")
        subtitle_bg_color = st.get("background_color")
        subtitle_bg_opacity = st.get("background_opacity")
        styled_words = getattr(request, "styled_words", None)
        timeline_kw = dict(
            subtitle_y=subtitle_y,
            subtitle_font_family=font,
            subtitle_font_size=subtitle_font_size,
            subtitle_font_color=subtitle_font_color,
            subtitle_stroke_color=subtitle_stroke_color,
            subtitle_stroke_width=subtitle_stroke_width,
            subtitle_background_color=subtitle_bg_color,
            subtitle_background_opacity=subtitle_bg_opacity,
            styled_words=styled_words,
        )
        if _use_planner_llm():
            asset_prompts, timeline = build_timeline_with_llm(
                words,
                duration=duration,
                job_id=None,
                subtitle_font_family=font,
                use_style_transfer=use_style_transfer,
                subtitle_y=subtitle_y,
                subtitle_font_size=subtitle_font_size,
                subtitle_font_color=subtitle_font_color,
                subtitle_stroke_color=subtitle_stroke_color,
                subtitle_stroke_width=subtitle_stroke_width,
                subtitle_background_color=subtitle_bg_color,
                subtitle_background_opacity=subtitle_bg_opacity,
                styled_words=styled_words,
            )
        else:
            asset_prompts, timeline = build_timeline(words, duration=duration, **timeline_kw)
        return GenerateTimelineResponse(asset_prompts=asset_prompts, timeline=timeline)

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generando timeline: {e}")
