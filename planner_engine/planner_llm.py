"""
Planner con LLM: genera asset_prompts mejorados con un modelo económico.
Mantiene el mismo contrato que build_timeline; timeline se construye con heuristics.
"""

import json
import logging
import math
import re
from typing import List, Optional, Tuple

from .models import KaraokeWord, AssetPrompt, TimelinePart
from .prompts import (
    PLANNER_SYSTEM,
    PLANNER_USER_TEMPLATE,
    PLANNER_PHRASES_SYSTEM,
    PLANNER_PHRASES_USER_TEMPLATE,
    PLANNER_STYLE_TRANSFER_SYSTEM,
    PLANNER_STYLE_TRANSFER_USER_TEMPLATE,
)
from .heuristics import get_keyword_positions
from .timeline_builder import (
    get_phrase_windows,
    build_image_overlay_events_from_phrases,
    build_subtitle_events,
    build_image_overlay_events,
    DEFAULT_SUBTITLE_Y,
    DEFAULT_OVERLAY_Y,
    MAX_IMAGES_ABSOLUTE,
    MAX_IMAGES_INTERVAL_SECONDS,
)

logger = logging.getLogger(__name__)


def _sanitize_image_prompt(raw: str) -> str:
    """
    Purifica el prompt para el motor de imagen: solo descripción visual.
    Elimina signos de interrogación, exclamación y conectores lógicos del guion
    que pueden provocar NO_IMAGE (respuesta de texto en lugar de imagen).
    """
    if not raw or not isinstance(raw, str):
        return ""
    s = raw.strip()
    s = s.replace("?", " ").replace("!", " ")
    s = re.sub(r"\s+", " ", s)
    for connector in ("porque", "entonces", " pero ", " si ", " aunque ", " cuando ", " qué ", " cómo ", " solo ", "¿", "¡"):
        s = re.sub(re.escape(connector), " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s

# Modelo económico con buen contexto
PLANNER_LLM_MODEL = "gpt-4o-mini"


# Fallback largo y consistente para reducir NO_IMAGE (mínimo ~50 palabras).
_RICH_FALLBACK_SUFFIX = (
    " Cinematic lighting, soft shadows, professional color grading, 4k resolution, high detail, "
    "sharp focus, shallow depth of field, film quality. No text, no letters, no words, cinematic visual only."
)


def _visual_concept_to_fallback_prompt(visual_concept: str) -> str:
    """Convierte visual_concept en prompt inglés largo para fallback cuando Gemini NO_IMAGE."""
    c = (visual_concept or "").strip()
    if not c:
        return (
            "Wide shot of a professional scene with clear subject and composition, dramatic backlight, "
            "cinematic style, 4k high detail sharp focus, professional quality."
            + _RICH_FALLBACK_SUFFIX
        )
    return (
        f"Wide shot featuring {c}, clear subject and composition, soft professional lighting, "
        f"cinematic style, 4k high detail sharp focus."
        + _RICH_FALLBACK_SUFFIX
    )


def build_timeline_with_llm(
    words: List[KaraokeWord],
    duration: float,
    job_id: Optional[str] = None,
    subtitle_y: int = DEFAULT_SUBTITLE_Y,
    overlay_y: int = DEFAULT_OVERLAY_Y,
    subtitle_font_family: Optional[str] = "Arial",
    use_style_transfer: bool = False,
    subtitle_font_size: Optional[int] = None,
    subtitle_font_color: Optional[str] = None,
    subtitle_stroke_color: Optional[str] = None,
    subtitle_stroke_width: Optional[int] = None,
    subtitle_background_color: Optional[str] = None,
    subtitle_background_opacity: Optional[float] = None,
) -> Tuple[List[AssetPrompt], TimelinePart]:
    """
    Construye asset_prompts con LLM (prompts mejorados) y timeline con heurísticas.
    Si use_style_transfer=True, el LLM solo devuelve visual_concept (para Image-to-Image).
    Si el LLM falla o devuelve JSON inválido, se usa build_asset_prompts heurístico.
    """
    from .timeline_builder import build_timeline

    if not words:
        return [], TimelinePart(duration=duration, events=[])

    _timeline_fallback_kw = dict(
        subtitle_y=subtitle_y,
        overlay_y=overlay_y,
        subtitle_font_family=subtitle_font_family,
        subtitle_font_size=subtitle_font_size,
        subtitle_font_color=subtitle_font_color,
        subtitle_stroke_color=subtitle_stroke_color,
        subtitle_stroke_width=subtitle_stroke_width,
        subtitle_background_color=subtitle_background_color,
        subtitle_background_opacity=subtitle_background_opacity,
    )

    # Prioridad: frases completas (contexto por segmento ~7s). Fallback: keywords.
    phrase_windows = get_phrase_windows(words, duration)
    use_phrases = bool(phrase_windows)

    if use_phrases:
        phrases_json = [
            {"phrase": phrase_text, "start": round(start_p, 2), "end": round(end_p, 2)}
            for phrase_text, start_p, end_p in phrase_windows
        ]
        logger.info("Planner using %s phrases for duration %ss (contexto completo por frase)", len(phrase_windows), duration)
        if use_style_transfer:
            system_content = PLANNER_STYLE_TRANSFER_SYSTEM
            user_content = PLANNER_STYLE_TRANSFER_USER_TEMPLATE.format(
                words_json=json.dumps(phrases_json, ensure_ascii=False),
                duration=duration,
            )
        else:
            system_content = PLANNER_PHRASES_SYSTEM
            user_content = PLANNER_PHRASES_USER_TEMPLATE.format(
                phrases_json=json.dumps(phrases_json, ensure_ascii=False),
                duration=duration,
            )
    else:
        keyword_positions = get_keyword_positions(words)
        if not keyword_positions:
            return build_timeline(words, duration, **_timeline_fallback_kw)
        max_images = min(math.ceil(duration / MAX_IMAGES_INTERVAL_SECONDS), MAX_IMAGES_ABSOLUTE)
        if len(keyword_positions) > max_images:
            step = len(keyword_positions) / max_images
            indices = [int(i * step) for i in range(max_images)]
            keyword_positions = [keyword_positions[i] for i in indices]
        logger.info("Planner fallback: %s keywords for duration %ss", len(keyword_positions), duration)
        words_json = [
            {"word": w.word, "start": round(w.start, 2), "end": round(w.end, 2)}
            for _, w in keyword_positions
        ]
        if use_style_transfer:
            system_content = PLANNER_STYLE_TRANSFER_SYSTEM
            user_content = PLANNER_STYLE_TRANSFER_USER_TEMPLATE.format(
                words_json=json.dumps(words_json, ensure_ascii=False),
                duration=duration,
            )
        else:
            system_content = PLANNER_SYSTEM
            user_content = PLANNER_USER_TEMPLATE.format(
                words_json=json.dumps(words_json, ensure_ascii=False),
                duration=duration,
            )

    api_key = __import__("os").environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        logger.warning("OPENAI_API_KEY no configurado, usando heurísticas para planner")
        return build_timeline(words, duration, **_timeline_fallback_kw)

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=PLANNER_LLM_MODEL,
            messages=[
                {"role": "system", "content": system_content},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
        )
        text = response.choices[0].message.content
        data = json.loads(text)
        raw_prompts = data.get("asset_prompts") or []

        try:
            from usage_tracking import record_usage
            u = getattr(response, "usage", None)
            if u:
                record_usage(
                    "openai", PLANNER_LLM_MODEL,
                    job_id=job_id,
                    prompt_tokens=getattr(u, "prompt_tokens", None),
                    completion_tokens=getattr(u, "completion_tokens", None),
                    total_tokens=getattr(u, "total_tokens", None),
                )
        except Exception:
            pass

        expected_count = len(phrase_windows) if use_phrases else len(keyword_positions)
        if len(raw_prompts) != expected_count:
            logger.warning("LLM devolvió %s prompts, se esperaban %s; usando heurísticas", len(raw_prompts), expected_count)
            return build_timeline(words, duration, **_timeline_fallback_kw)

        asset_prompts = []
        if use_phrases:
            for i, (phrase_text, start_val, end_val) in enumerate(phrase_windows):
                start_val = round(start_val, 2)
                end_val = round(end_val, 2)
                item = raw_prompts[i] if i < len(raw_prompts) else {}
                if use_style_transfer:
                    visual_concept = (item.get("visual_concept") or "").strip() or phrase_text[:50]
                    fallback = _visual_concept_to_fallback_prompt(visual_concept)
                    asset_prompts.append(AssetPrompt(prompt=fallback, start=start_val, end=end_val, visual_concept=visual_concept))
                else:
                    raw_prompt = (item.get("prompt") or "").strip()
                    prompt_text = _sanitize_image_prompt(raw_prompt)
                    if not prompt_text:
                        prompt_text = _visual_concept_to_fallback_prompt(phrase_text[:80])
                    if "no text" not in prompt_text.lower():
                        prompt_text = (prompt_text.rstrip(".") + "." + _RICH_FALLBACK_SUFFIX).strip()
                    asset_prompts.append(AssetPrompt(prompt=prompt_text, start=start_val, end=end_val))
        else:
            for i, (_, w) in enumerate(keyword_positions):
                item = raw_prompts[i] if i < len(raw_prompts) else {}
                start_val = round(w.start, 2)
                end_val = round(w.end, 2)
                if use_style_transfer:
                    visual_concept = (item.get("visual_concept") or "").strip() or w.word
                    fallback = _visual_concept_to_fallback_prompt(visual_concept)
                    asset_prompts.append(AssetPrompt(prompt=fallback, start=start_val, end=end_val, visual_concept=visual_concept))
                else:
                    raw_prompt = (item.get("prompt") or "").strip()
                    prompt_text = _sanitize_image_prompt(raw_prompt)
                    if not prompt_text:
                        prompt_text = "Wide shot of a powerful visual metaphor, dramatic backlight, soft shadows, cinematic style, 4k high detail sharp focus, professional quality." + _RICH_FALLBACK_SUFFIX
                    if "no text" not in prompt_text.lower():
                        prompt_text = (prompt_text.rstrip(".") + "." + _RICH_FALLBACK_SUFFIX).strip()
                    asset_prompts.append(AssetPrompt(prompt=prompt_text, start=start_val, end=end_val))
    except Exception as e:
        logger.warning("Planner LLM falló (%s), usando heurísticas", e)
        return build_timeline(words, duration, **_timeline_fallback_kw)

    _subtitle_kw = {"y": subtitle_y, "font_family": subtitle_font_family}
    if subtitle_font_size is not None:
        _subtitle_kw["font_size"] = subtitle_font_size
    if subtitle_font_color is not None:
        _subtitle_kw["font_color"] = subtitle_font_color
    if subtitle_stroke_color is not None:
        _subtitle_kw["stroke_color"] = subtitle_stroke_color
    if subtitle_stroke_width is not None:
        _subtitle_kw["stroke_width"] = subtitle_stroke_width
    if subtitle_background_color is not None:
        _subtitle_kw["background_color"] = subtitle_background_color
    if subtitle_background_opacity is not None:
        _subtitle_kw["background_opacity"] = subtitle_background_opacity
    subtitle_events = build_subtitle_events(words, **_subtitle_kw)
    image_events = build_image_overlay_events_from_phrases(phrase_windows, y=overlay_y) if use_phrases else build_image_overlay_events(keyword_positions, y=overlay_y)
    all_events = subtitle_events + image_events
    all_events.sort(key=lambda e: (e["start"], e.get("type", "")))
    timeline = TimelinePart(duration=duration, events=all_events)
    logger.info("ASSET PROMPTS GENERADOS: %s", asset_prompts)
    return asset_prompts, timeline
