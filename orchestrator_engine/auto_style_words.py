"""
Detección automática de palabras a estilizar (fallback cuando el cliente no envía styled_words ni script_marked).
Usa LLM si hay OPENAI_API_KEY; si no, heurística por longitud y posición.
"""

import json
import logging
import re
from typing import List

logger = logging.getLogger(__name__)

AUTO_STYLE_LLM_MODEL = "gpt-4o-mini"
MAX_WORDS_AUTO = 8
VALID_STYLES = frozenset({"highlight", "impact", "script"})

SYSTEM_PROMPT = """Eres un asistente que marca palabras clave de un guion para subtítulos de video.
Devuelves ÚNICAMENTE un JSON válido con esta forma exacta:
{"styled_words": [{"word": "palabra1", "style": "highlight"}, {"word": "palabra2", "style": "impact"}, ...]}

Reglas:
- style solo puede ser: "highlight" (palabra clave del mensaje), "impact" (emocional/fuerte), "script" (aspiracional/estética).
- Elige entre 2 y 8 palabras del guion que merezcan resaltado. No marques todas.
- Cada "word" debe ser exactamente como aparece en el texto (una sola palabra, sin espacios).
- No inventes palabras que no estén en el guion."""


def _detect_with_llm(script: str) -> List[dict]:
    api_key = __import__("os").environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return []
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=AUTO_STYLE_LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Guion:\n\n{script[:3000]}"},
            ],
            response_format={"type": "json_object"},
        )
        text = response.choices[0].message.content
        data = json.loads(text)
        raw = data.get("styled_words") or []
        out = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            w = (item.get("word") or "").strip()
            s = (item.get("style") or "highlight").strip().lower()
            if not w or s not in VALID_STYLES:
                continue
            if w.lower() in seen:
                continue
            seen.add(w.lower())
            out.append({"word": w, "style": s})
            if len(out) >= MAX_WORDS_AUTO:
                break
        try:
            from usage_tracking import record_usage
            u = getattr(response, "usage", None)
            if u:
                record_usage(
                    "openai", AUTO_STYLE_LLM_MODEL,
                    prompt_tokens=getattr(u, "prompt_tokens", None),
                    completion_tokens=getattr(u, "completion_tokens", None),
                    total_tokens=getattr(u, "total_tokens", None),
                )
        except Exception:
            pass
        return out
    except Exception as e:
        logger.warning("Auto styled_words LLM falló, usando heurística: %s", e)
        return []


def _detect_heuristic(script: str) -> List[dict]:
    """Fallback: palabras de 4+ caracteres, repartidas en highlight / impact / script."""
    if not (script or "").strip():
        return []
    words = re.findall(r"\b\w+\b", script)
    candidates = []
    seen = set()
    for w in words:
        if len(w) < 4:
            continue
        key = w.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(w)
    if not candidates:
        return []
    out = []
    n = min(len(candidates), MAX_WORDS_AUTO)
    for i in range(n):
        w = candidates[i]
        style = "highlight" if i % 3 == 0 else ("impact" if i % 3 == 1 else "script")
        out.append({"word": w, "style": style})
    return out


def detect_styled_words(script: str) -> List[dict]:
    """
    Detecta palabras a estilizar: intenta LLM primero; si falla o no hay API key, heurística.
    Devuelve lista de {"word": str, "style": "highlight"|"impact"|"script"}.
    """
    if not (script or "").strip():
        return []
    result = _detect_with_llm(script)
    if not result:
        result = _detect_heuristic(script)
    if result:
        logger.info("Auto styled_words: %s palabras", len(result))
    return result
