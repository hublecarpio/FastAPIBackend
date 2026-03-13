"""
Construye timeline y asset_prompts a partir de palabras con timing.
- Subtítulos agrupados cada 3–5 palabras.
- image_overlay con asset_index 0, 1, 2… alineados a keywords.
- Máximo 1 imagen cada 5 s; límite absoluto 20 imágenes por job.
- Estructura compatible con event_render_engine.
"""

import logging
import math
import random
import re
from typing import List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

from .models import KaraokeWord, AssetPrompt, TimelinePart
from .heuristics import get_keyword_positions


# Máximo 3 palabras por pantalla. Agrupación fija (sin random) para orden predecible.
SUBTITLE_GROUP_MIN = 2
SUBTITLE_GROUP_MAX = 3
SUBTITLE_GROUP_SIZE = 3  # Fijo: hasta 3 palabras por evento (alineado con voz, centradas).
MAX_SUBTITLE_CHARS = 15

# Ventana de tiempo por "frase" para assets (10 s → 12 transiciones en 120 s).
PHRASE_WINDOW_SECONDS = 10.0
# Anticipación del overlay respecto a la palabra clave (segundos). 0.4 = imágenes aparecen antes del audio.
ASSET_LEAD_SECONDS = 0.4
MIN_GAP_BETWEEN_OVERLAYS = 0.01
FIRST_ASSET_DELAY_SECONDS = 2.0

# Posición Y por defecto para subtítulos (referencia 1080p; se escala a la resolución del video).
DEFAULT_SUBTITLE_Y = 920

# Posición y tamaño por defecto para image_overlay (mismo tamaño que video HeyGen 720x1280).
DEFAULT_OVERLAY_Y = 800
DEFAULT_OVERLAY_WIDTH = 720
DEFAULT_OVERLAY_HEIGHT = 1280

# Límite de imágenes: 1 cada 5 s, máximo 20 por job.
MAX_IMAGES_INTERVAL_SECONDS = 5
MAX_IMAGES_ABSOLUTE = 20

# Duración mínima de image_overlay (breve aparición del asset).
MIN_OVERLAY_DURATION = 1.0
# Duración máxima en pantalla del asset.
MAX_ASSET_DISPLAY_SECONDS = 1.0
# Ancho de video por defecto para centrar overlay (x = width // 2).
DEFAULT_VIDEO_WIDTH = 720


def _pick_group_size() -> int:
    """Tamaño de grupo fijo para subtítulos (determinista, orden predecible)."""
    return SUBTITLE_GROUP_SIZE


def _visible_subtitle_text(text: str) -> str:
    """Texto visible sin tags ASS (para límite de caracteres y dedup)."""
    return re.sub(r"\\?{\\[^}]*}", "", text).strip()


def build_subtitle_events(
    words: List[KaraokeWord],
    group_min: int = SUBTITLE_GROUP_MIN,
    group_max: int = SUBTITLE_GROUP_MAX,
    y: int = DEFAULT_SUBTITLE_Y,
    font_family: Optional[str] = "Arial",
    font_size: int = 52,
    font_color: str = "#FFFFFF",
    stroke_color: Optional[str] = None,
    stroke_width: Optional[int] = None,
    background_color: Optional[str] = "#000000",
    background_opacity: float = 0.85,
    styled_words: Optional[List[dict]] = None,
) -> List[dict]:
    """
    Agrupación: hasta 3 palabras por pantalla (SUBTITLE_GROUP_SIZE), centradas.
    start_event = primera palabra del grupo para que los \\kf coincidan con la voz.
    Matemática estricta del karaoke: por cada palabra, duracion_cs = round((word.end - word.start) * 100).
    String ASS estricto: {\\kf[duracion_cs]}[palabra] . End = última palabra end.
    Si el texto se corta por límite de caracteres, se fuerza nuevo evento (no encimar).
    """
    events = []
    i = 0
    used_visible = set()
    while i < len(words):
        # Agrupación fija (sin random): orden y tamaño predecibles por código
        size = min(SUBTITLE_GROUP_MAX, SUBTITLE_GROUP_SIZE)
        chunk = words[i : i + size]
        if not chunk:
            break
        first, last = chunk[0], chunk[-1]
        text_parts = []
        total_cs = 0
        for w in chunk:
            if len(text_parts) >= SUBTITLE_GROUP_MAX:
                break
            next_word = (w.word or "").strip()
            if not next_word:
                continue
            if next_word in [p[1] for p in text_parts]:
                continue
            visible_so_far = " ".join(p[1] for p in text_parts)
            candidate = (visible_so_far + " " + next_word).strip() if visible_so_far else next_word
            if len(candidate) > MAX_SUBTITLE_CHARS:
                break
            # Duración exacta por palabra: resaltado en sync con audio (word.start .. word.end)
            duracion_cs = max(1, int(round((w.end - w.start) * 100)))
            text_parts.append((duracion_cs, next_word))
            total_cs += duracion_cs
        if not text_parts:
            duracion_cs = max(1, int(round((first.end - first.start) * 100)))
            text_parts = [(duracion_cs, first.word)]
            total_cs = duracion_cs
        # ASS: {\kf duracion_cs} = centésimas de segundo que esa palabra permanece resaltada (exacto con cada palabra)
        text = " ".join("{\\kf%d}%s" % (dcs, word) for dcs, word in text_parts)
        visible = " ".join(p[1] for p in text_parts)
        # Start al inicio real de la primera palabra para que \kf coincida con la voz (sync exacto).
        start_event = round(first.start, 2)
        if events:
            prev_end_karaoke = events[-1]["start"] + events[-1]["total_cs"] / 100.0
            start_event = max(start_event, round(prev_end_karaoke, 2))
        end_event = round(last.end, 2)
        # End no puede cortar la sumatoria de {\kf}: End >= Start + total_cs/100
        min_end_by_karaoke = start_event + total_cs / 100.0
        if end_event < min_end_by_karaoke:
            end_event = round(min_end_by_karaoke, 2)
        if visible in used_visible and events:
            prev = events[-1]
            prev["end"] = max(prev["end"], end_event)
            i += len(chunk)
            continue
        used_visible.add(visible)
        ev = {
            "type": "subtitle",
            "start": start_event,
            "end": end_event,
            "text": text,
            "total_cs": total_cs,
            "style": "normal",
            "x": "center",
            "y": y,
            "font_size": font_size,
            "font_color": font_color,
            "font_family": font_family or "Arial",
            "background_color": background_color,
            "background_opacity": background_opacity,
        }
        if stroke_color is not None:
            ev["stroke_color"] = stroke_color
        if stroke_width is not None:
            ev["stroke_width"] = stroke_width
        # word_styles: una entrada por palabra del evento (mismo orden); match por texto en styled_words (primera coincidencia).
        event_words = [p[1] for p in text_parts]
        word_styles_list = []
        for w in event_words:
            style = "normal"
            if styled_words:
                w_norm = (w or "").strip().lower()
                for sw in styled_words:
                    if (sw.get("word") or "").strip().lower() == w_norm:
                        style = sw.get("style") or "normal"
                        break
            word_styles_list.append({"word": w, "style": style})
        ev["word_styles"] = word_styles_list
        events.append(ev)
        i += len(chunk)
    return events


def word_to_prompt(word: str) -> str:
    """
    Convierte un concepto (palabra o frase) a un prompt hiperrealista para generación de imagen.
    Salida determinista (sin IA). La imagen debe cuadrar con la palabra (ej. detonación→explosión, caos→papeles/escritorio).
    """
    s = (word or "").strip()
    if not s:
        s = "a realistic startup office moment"

    s_l = s.lower()
    # Detonación / explosión → toma de explosión o impacto dramático (sin persona en plano)
    if any(k in s_l for k in ("detonación", "detonacion", "explosión", "explosion", "blast", "burst", "estallido", "impacto fuerte")):
        return _hyperreal_asset_prompt(
            concept="dramatic explosion or powerful impact moment, cinematic action",
            human_action="",
            emotion="",
            objects_environment="explosion burst or shockwave, debris, dramatic smoke and light, no people in frame, cinematic disaster or action moment",
            lighting="high contrast, fire and smoke light, dramatic cinematic lighting",
            scene_only=True,
        )
    # Caos empresarial / caos → papeles, escritorio desordenado
    elif any(k in s_l for k in ("caos", "overload", "sobrecarga", "estrés", "estres", "ansiedad", "overwhelmed", "desorden")):
        concept = "business chaos and overload in a startup office"
        human_action = "trying to organize papers, laptop tasks, and phone notifications at a messy desk"
        emotion = "overwhelmed and mentally exhausted"
        objects_environment = "a cluttered desk with scattered documents, papers, open laptops, sticky notes, coffee cups, and a buzzing smartphone"
        lighting = "dramatic cinematic lighting with warm desk lamp mixed with cool monitor light"
    # Datos / dashboard / métricas
    elif any(k in s_l for k in ("datos", "data", "dashboard", "crm", "ventas", "metrics", "kpi", "analytics")):
        concept = "a realistic data-driven decision moment in a modern startup"
        human_action = "reviewing performance dashboards and making notes before taking action"
        emotion = "focused and confident"
        objects_environment = "a clean desk with a laptop showing charts (no readable text), a notebook, and a phone with abstract notification icons"
        lighting = "soft cinematic lighting with natural window light and warm practical lights"
    # Crisis / colapso / fallo
    elif any(k in s_l for k in ("crisis", "colapso", "fallo", "failure", "error", "quiebra", "derrumbe")):
        concept = "business crisis or collapse moment, tension and uncertainty"
        human_action = "person with head in hands or staring at screen in disbelief"
        emotion = "stressed, worried, defeated"
        objects_environment = "messy desk, red charts on screen, scattered papers, dim office"
        lighting = "cold monitor light, minimal warm light, tense atmosphere"
    # Crecimiento / éxito / logro
    elif any(k in s_l for k in ("crecimiento", "growth", "éxito", "exito", "success", "logro", "triunfo", "victoria")):
        concept = "success and growth moment in a modern business"
        human_action = "celebrating or confidently presenting results"
        emotion = "confident, satisfied, triumphant"
        objects_environment = "clean office, upward charts on screen, team high-five or confident pose"
        lighting = "warm natural light, positive and bright atmosphere"
    else:
        concept = s
        human_action = "speaking to camera while working, gesturing naturally as they explain a real business situation"
        emotion = "engaged and persuasive"
        objects_environment = "a realistic startup workspace with subtle storytelling props (laptop, notebook, coffee cup), leaving negative space for captions"
        lighting = "soft cinematic lighting with natural window light mixed with warm practical lights"

    return _hyperreal_asset_prompt(
        concept=concept,
        human_action=human_action,
        emotion=emotion,
        objects_environment=objects_environment,
        lighting=lighting,
        scene_only=False,
    )


def _hyperreal_asset_prompt(
    *,
    concept: str,
    human_action: str,
    emotion: str,
    objects_environment: str,
    lighting: str,
    scene_only: bool = False,
) -> str:
    """Template maestro (9:16, hiperrealista). scene_only=True para escenas sin persona (ej. explosión)."""
    if scene_only:
        return (
            "Vertical cinematic photography, 9:16 aspect ratio, ultra realistic professional photography.\n\n"
            "SCENE:\n"
            f"A realistic scene representing: {concept}.\n\n"
            "ENVIRONMENT:\n"
            f"The scene shows {objects_environment}.\n\n"
            "STYLE:\n"
            "Cinematic action or disaster photography, no people in frame, photorealistic.\n\n"
            "CAMERA:\n"
            "Shot on Sony A7R IV, 85mm lens, shallow depth of field, f/1.8.\n\n"
            "LIGHTING:\n"
            f"{lighting}.\n\n"
            "REALISM:\n"
            "Photorealistic, film-quality, dramatic detail.\n\n"
            "COLOR:\n"
            "High dynamic range, cinematic color grading.\n\n"
            "COMPOSITION:\n"
            "Vertical composition, clean negative space for captions.\n\n"
            "Extremely detailed, photorealistic. This image must look like a real photograph, not AI generated."
        )
    return (
        "Vertical cinematic photography, 9:16 aspect ratio, ultra realistic professional photography.\n\n"
        "SCENE:\n"
        f"A realistic scene representing: {concept}.\n\n"
        "ACTION:\n"
        f"A real human actor is {human_action}, interacting naturally with the environment.\n\n"
        "EMOTION:\n"
        f"The person expresses {emotion}, visible in facial expression and body language.\n\n"
        "ENVIRONMENT:\n"
        f"The environment includes {objects_environment}.\n\n"
        "STYLE:\n"
        "Professional editorial photography, documentary realism, startup lifestyle photography.\n\n"
        "CAMERA:\n"
        "Shot on Sony A7R IV, 85mm lens, shallow depth of field, f/1.8.\n\n"
        "LIGHTING:\n"
        f"{lighting}.\n\n"
        "REALISM:\n"
        "Visible skin texture, natural imperfections, realistic hair strands, fabric texture, subtle film grain.\n\n"
        "COLOR:\n"
        "Warm cinematic tones, natural skin colors, high dynamic range.\n\n"
        "COMPOSITION:\n"
        "Vertical composition, subject centered, clean negative space for captions, environmental storytelling elements around them.\n\n"
        "Extremely detailed, photorealistic, magazine-level photography. "
        "This image must look like a real photograph taken by a professional photographer with real actors, not AI generated."
    )


def get_phrase_windows(
    words: List[KaraokeWord],
    duration: float,
) -> List[Tuple[str, float, float]]:
    """
    Agrupa palabras en frases por ventana de tiempo (~7 s, alineado con segmentos HeyGen).
    Devuelve lista de (texto_frase, start, end). Una frase = contexto completo para un asset.
    Sin heurísticas de palabras clave; la idea principal viene de la frase completa.
    """
    if not words or duration <= 0:
        return []
    num_windows = min(max(1, math.ceil(duration / PHRASE_WINDOW_SECONDS)), MAX_IMAGES_ABSOLUTE)
    window_duration = duration / num_windows
    result = []
    for i in range(num_windows):
        t0 = i * window_duration
        t1 = (i + 1) * window_duration if i < num_windows - 1 else duration + 0.01
        in_window = [w for w in words if w.start < t1 and w.end > t0]
        if not in_window:
            continue
        phrase_text = " ".join((w.word or "").strip() for w in in_window).strip()
        if not phrase_text:
            continue
        start_phrase = round(min(w.start for w in in_window), 2)
        end_phrase = round(max(w.end for w in in_window), 2)
        result.append((phrase_text, start_phrase, end_phrase))
    return result


def build_asset_prompts_from_phrases(
    phrase_windows: List[Tuple[str, float, float]],
) -> List[AssetPrompt]:
    """Un AssetPrompt por frase; el prompt se genera desde la frase completa (contexto rico)."""
    return [
        AssetPrompt(
            prompt=word_to_prompt(phrase_text),
            start=start_phrase,
            end=end_phrase,
        )
        for phrase_text, start_phrase, end_phrase in phrase_windows
    ]


def build_asset_prompts(
    keyword_positions: List[Tuple[int, KaraokeWord]],
) -> List[AssetPrompt]:
    """
    Genera un AssetPrompt por palabra clave (fallback cuando no se usan frases).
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
    max_asset_count: Optional[int] = None,
) -> List[dict]:
    """
    Genera eventos image_overlay con asset_index 0, 1, 2…
    Tiempos alineados al start/end de cada palabra clave.
    Garantiza end > start y duración mínima para evitar 422 en event_render.
    Si max_asset_count está definido, no se crean eventos con asset_index >= max_asset_count.
    """
    events = []
    center_x = DEFAULT_VIDEO_WIDTH // 2
    for idx, (_, w) in enumerate(keyword_positions):
        asset_index = asset_index_start + idx
        if max_asset_count is not None and asset_index >= max_asset_count:
            logger.warning("Saltando overlay index %s: no existe asset_url", asset_index)
            continue
        # Sincronización: asset adelantado ASSET_LEAD_SECONDS para que no aparezca tarde respecto al audio
        start = max(0.0, round(w.start - ASSET_LEAD_SECONDS, 2))
        if idx == 0:
            start = max(FIRST_ASSET_DELAY_SECONDS, start)
        end = round(w.end, 2)
        if end <= start:
            end = start + MIN_OVERLAY_DURATION
            logger.debug("Overlay ajustado por duración mínima: start=%s end=%s (end era <= start)", start, end)
        if end - start < MIN_OVERLAY_DURATION:
            end = start + MIN_OVERLAY_DURATION
            logger.debug("Overlay ajustado por duración mínima: start=%s end=%s (duración < %.1fs)", start, end, MIN_OVERLAY_DURATION)
        events.append({
            "type": "image_overlay",
            "asset_index": asset_index,
            "start": start,
            "end": end,
            "x": center_x,
            "y": y,
            "width": width,
            "height": height,
            "opacity": 1.0,
            "animation": "pop",
            "scale_factor": 1.2,
        })
    # Prevención de solapamientos (CRÍTICO para FFmpeg): si end de A invade start de B, recortar end de A
    events.sort(key=lambda e: e["start"])
    for i in range(len(events) - 1):
        next_start = events[i + 1]["start"]
        if events[i]["end"] > next_start - 0.01:
            new_end = round(next_start - 0.01, 2)
            if new_end > events[i]["start"] and (new_end - events[i]["start"]) >= 0.5:
                events[i]["end"] = new_end
                logger.debug("Overlay %s end recortado a %s para no solapar con siguiente", i, new_end)
    return events


def build_image_overlay_events_from_phrases(
    phrase_windows: List[Tuple[str, float, float]],
    asset_index_start: int = 0,
    y: Union[int, str] = DEFAULT_OVERLAY_Y,
    width: int = DEFAULT_OVERLAY_WIDTH,
    height: int = DEFAULT_OVERLAY_HEIGHT,
    max_asset_count: Optional[int] = None,
) -> List[dict]:
    """
    Genera eventos image_overlay alineados a cada frase (ventana de tiempo).
    Un overlay por frase; start/end de la frase con anticipación ASSET_LEAD_SECONDS.
    """
    events = []
    center_x = DEFAULT_VIDEO_WIDTH // 2
    for idx, (_, start_phrase, end_phrase) in enumerate(phrase_windows):
        asset_index = asset_index_start + idx
        if max_asset_count is not None and asset_index >= max_asset_count:
            continue
        start = max(0.0, round(start_phrase - ASSET_LEAD_SECONDS, 2))
        if idx == 0:
            start = max(FIRST_ASSET_DELAY_SECONDS, start)
        end = min(round(end_phrase, 2), start + MAX_ASSET_DISPLAY_SECONDS)
        if end <= start:
            end = start + MIN_OVERLAY_DURATION
        if end - start < MIN_OVERLAY_DURATION:
            end = start + MIN_OVERLAY_DURATION
        events.append({
            "type": "image_overlay",
            "asset_index": asset_index,
            "start": start,
            "end": end,
            "x": center_x,
            "y": y,
            "width": width,
            "height": height,
            "opacity": 1.0,
            "animation": "pop",
            "scale_factor": 1.2,
        })
    events.sort(key=lambda e: e["start"])
    for i in range(len(events) - 1):
        next_start = events[i + 1]["start"]
        if events[i]["end"] > next_start - 0.01:
            new_end = round(next_start - 0.01, 2)
            if new_end > events[i]["start"] and (new_end - events[i]["start"]) >= 0.5:
                events[i]["end"] = new_end
    return events


def filter_timeline_to_asset_count(
    timeline: Union[TimelinePart, dict],
    asset_urls_count: int,
) -> Union[TimelinePart, dict]:
    """
    Filtra eventos image_overlay con asset_index >= asset_urls_count.
    Omite esos overlays y loguea warning. Devuelve el mismo tipo que la entrada (dict o TimelinePart).
    """
    is_dict = isinstance(timeline, dict)
    if is_dict:
        events = list(timeline.get("events", []))
        duration = timeline.get("duration", 0.0)
    else:
        events = list(timeline.events)
        duration = timeline.duration

    filtered = []
    for event in events:
        ev = event if isinstance(event, dict) else (getattr(event, "model_dump", lambda: event.dict())() if hasattr(event, "model_dump") else dict(event))
        if ev.get("type") == "image_overlay" and ev.get("asset_index") is not None:
            if ev["asset_index"] >= asset_urls_count:
                logger.warning("Saltando overlay index %s: no existe asset_url", ev["asset_index"])
                continue
        filtered.append(event)

    if is_dict:
        return {"duration": duration, "events": filtered}
    return TimelinePart(duration=duration, events=filtered)


def build_timeline(
    words: List[KaraokeWord],
    duration: float,
    subtitle_y: int = DEFAULT_SUBTITLE_Y,
    overlay_y: int = DEFAULT_OVERLAY_Y,
    subtitle_font_family: Optional[str] = "Arial",
    subtitle_font_size: Optional[int] = None,
    subtitle_font_color: Optional[str] = None,
    subtitle_stroke_color: Optional[str] = None,
    subtitle_stroke_width: Optional[int] = None,
    subtitle_background_color: Optional[str] = None,
    subtitle_background_opacity: Optional[float] = None,
    styled_words: Optional[List[dict]] = None,
) -> Tuple[List[AssetPrompt], TimelinePart]:
    """
    Construye asset_prompts y timeline (duration + events) a partir de la lista
    de palabras con timing. Incluye subtítulos agrupados (con karaoke {\\kf}) e image_overlay con
    asset_index placeholder. No genera imágenes ni llama a IA.
    """
    if not words:
        return [], TimelinePart(duration=duration, events=[])

    # Prioridad: keywords para que la imagen salga cuando se dice la palabra clave. Fallback: ventanas de frase.
    keyword_positions = get_keyword_positions(words)
    max_images = min(math.ceil(duration / MAX_IMAGES_INTERVAL_SECONDS), MAX_IMAGES_ABSOLUTE)
    if keyword_positions:
        if len(keyword_positions) > max_images:
            step = len(keyword_positions) / max_images
            indices = [int(i * step) for i in range(max_images)]
            keyword_positions = [keyword_positions[i] for i in indices]
        logger.info("Planner using %s keywords for duration %ss (imagen al decir la palabra)", len(keyword_positions), duration)
        asset_prompts = build_asset_prompts(keyword_positions)
        image_events = build_image_overlay_events(keyword_positions, y=overlay_y)
    else:
        phrase_windows = get_phrase_windows(words, duration)
        if phrase_windows:
            logger.info("Planner fallback: %s phrase windows for duration %ss", len(phrase_windows), duration)
            asset_prompts = build_asset_prompts_from_phrases(phrase_windows)
            image_events = build_image_overlay_events_from_phrases(phrase_windows, y=overlay_y)
        else:
            asset_prompts = []
            image_events = []

    subtitle_kw = {"y": subtitle_y, "font_family": subtitle_font_family}
    if subtitle_font_size is not None:
        subtitle_kw["font_size"] = subtitle_font_size
    if subtitle_font_color is not None:
        subtitle_kw["font_color"] = subtitle_font_color
    if subtitle_stroke_color is not None:
        subtitle_kw["stroke_color"] = subtitle_stroke_color
    if subtitle_stroke_width is not None:
        subtitle_kw["stroke_width"] = subtitle_stroke_width
    if subtitle_background_color is not None:
        subtitle_kw["background_color"] = subtitle_background_color
    if subtitle_background_opacity is not None:
        subtitle_kw["background_opacity"] = subtitle_background_opacity
    if styled_words is not None:
        subtitle_kw["styled_words"] = styled_words
    subtitle_events = build_subtitle_events(words, **subtitle_kw)

    # Orden para que en FFmpeg los overlays se dibujen primero y los subtítulos encima (siempre visibles).
    image_sorted = sorted(image_events, key=lambda e: e["start"])
    subtitle_sorted = sorted(subtitle_events, key=lambda e: e["start"])
    all_events = image_sorted + subtitle_sorted

    timeline = TimelinePart(duration=duration, events=all_events)
    logger.info("ASSET PROMPTS GENERADOS: %s", asset_prompts)
    return asset_prompts, timeline
