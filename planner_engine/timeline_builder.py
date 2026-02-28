"""
Construye timeline y asset_prompts a partir de palabras con timing.
- Subtítulos agrupados cada 3–5 palabras.
- image_overlay con asset_index 0, 1, 2… alineados a keywords.
- Estructura compatible con event_render_engine.
"""

import random
from typing import List, Tuple, Union

from .models import KaraokeWord, AssetPrompt, TimelinePart
from .heuristics import get_keyword_positions


# Rango de palabras por grupo de subtítulo (inclusive).
SUBTITLE_GROUP_MIN = 3
SUBTITLE_GROUP_MAX = 5

# Posición Y por defecto para subtítulos (alineado con karaoke típico).
DEFAULT_SUBTITLE_Y = 900

# Posición y tamaño por defecto para image_overlay.
DEFAULT_OVERLAY_Y = 800
DEFAULT_OVERLAY_WIDTH = 280
DEFAULT_OVERLAY_HEIGHT = 280


def _pick_group_size() -> int:
    """Elige un tamaño de grupo entre MIN y MAX para variar."""
    return random.randint(SUBTITLE_GROUP_MIN, SUBTITLE_GROUP_MAX)


def build_subtitle_events(
    words: List[KaraokeWord],
    group_min: int = SUBTITLE_GROUP_MIN,
    group_max: int = SUBTITLE_GROUP_MAX,
    y: int = DEFAULT_SUBTITLE_Y,
) -> List[dict]:
    """
    Agrupa palabras en bloques de 3–5 y genera un evento 'subtitle' por bloque.
    Cada evento tiene start/end del primer y último palabra del grupo.
    """
    events = []
    i = 0
    while i < len(words):
        size = random.randint(group_min, group_max)
        chunk = words[i : i + size]
        if not chunk:
            break
        first, last = chunk[0], chunk[-1]
        text = " ".join(w.word for w in chunk)
        events.append({
            "type": "subtitle",
            "start": round(first.start, 2),
            "end": round(last.end, 2),
            "text": text,
            "style": "normal",
            "x": "center",
            "y": y,
            "font_size": 48,
            "font_color": "#FFFFFF",
            "background_color": "#000000",
            "background_opacity": 0.7,
        })
        i += len(chunk)
    return events


def word_to_prompt(word: str) -> str:
    """Convierte una palabra clave en un prompt para generación de imagen/B-roll."""
    w = word.strip().lower()
    # Sugerencia genérica cinematográfica
    return f"{w} animation cinematic professional"


def build_asset_prompts(
    keyword_positions: List[Tuple[int, KaraokeWord]],
) -> List[AssetPrompt]:
    """
    Genera un AssetPrompt por palabra clave (mismo orden que asset_index).
    No llama a ningún modelo; solo usa word_to_prompt.
    """
    return [
        AssetPrompt(
            prompt=word_to_prompt(w.word),
            start=round(w.start, 2),
            end=round(w.end, 2),
        )
        for _, w in keyword_positions
    ]


def build_image_overlay_events(
    keyword_positions: List[Tuple[int, KaraokeWord]],
    asset_index_start: int = 0,
    y: Union[int, str] = DEFAULT_OVERLAY_Y,
    width: int = DEFAULT_OVERLAY_WIDTH,
    height: int = DEFAULT_OVERLAY_HEIGHT,
) -> List[dict]:
    """
    Genera eventos image_overlay con asset_index 0, 1, 2…
    Tiempos alineados al start/end de cada palabra clave.
    """
    events = []
    for idx, (_, w) in enumerate(keyword_positions):
        events.append({
            "type": "image_overlay",
            "asset_index": asset_index_start + idx,
            "start": round(w.start, 2),
            "end": round(w.end, 2),
            "x": "center",
            "y": y,
            "width": width,
            "height": height,
            "opacity": 1.0,
            "animation": "pop",
            "scale_factor": 1.2,
        })
    return events


def build_timeline(
    words: List[KaraokeWord],
    duration: float,
    subtitle_y: int = DEFAULT_SUBTITLE_Y,
    overlay_y: int = DEFAULT_OVERLAY_Y,
) -> Tuple[List[AssetPrompt], TimelinePart]:
    """
    Construye asset_prompts y timeline (duration + events) a partir de la lista
    de palabras con timing. Incluye subtítulos agrupados e image_overlay con
    asset_index placeholder. No genera imágenes ni llama a IA.
    """
    if not words:
        return [], TimelinePart(duration=duration, events=[])

    keyword_positions = get_keyword_positions(words)
    asset_prompts = build_asset_prompts(keyword_positions)
    subtitle_events = build_subtitle_events(words, y=subtitle_y)
    image_events = build_image_overlay_events(keyword_positions, y=overlay_y)

    all_events = subtitle_events + image_events
    all_events.sort(key=lambda e: (e["start"], e.get("type", "")))

    timeline = TimelinePart(duration=duration, events=all_events)
    return asset_prompts, timeline
