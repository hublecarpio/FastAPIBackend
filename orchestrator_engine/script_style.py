"""
Parser de guion marcado: extrae texto plano y lista de palabras con estilo
desde etiquetas [highlight]...[/highlight], [impact]...[/impact], [script]...[/script].
"""

import re
from typing import Dict, List, Tuple

VALID_STYLES = frozenset({"highlight", "impact", "script"})
TAG_PATTERN = re.compile(
    r"\[(highlight|impact|script)\](.*?)\[/\1\]",
    re.IGNORECASE | re.DOTALL,
)


def parse_marked_script(script_marked: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Parsea un guion con etiquetas de estilo y devuelve texto plano y lista de palabras estilizadas.

    - Busca bloques [highlight]...[/highlight], [impact]...[/impact], [script]...[/script].
    - plain_script: texto sin etiquetas (solo el contenido concatenado).
    - styled_words: lista de {"word": str, "style": "highlight"|"impact"|"script"} por orden
      de aparición; si una etiqueta contiene varias palabras, un ítem por palabra.

    Si no hay etiquetas válidas, devuelve el texto limpio (etiquetas mal formadas se dejan como texto)
    y lista vacía.
    """
    if not script_marked or not script_marked.strip():
        return (script_marked or "", [])

    styled_words: List[Dict[str, str]] = []
    parts: List[str] = []
    last_end = 0

    for m in TAG_PATTERN.finditer(script_marked):
        style = m.group(1).lower()
        if style not in VALID_STYLES:
            continue
        inner = m.group(2)
        # Texto antes de esta etiqueta (sin estilo)
        before = script_marked[last_end : m.start()]
        parts.append(before)
        parts.append(inner)
        # Una entrada por palabra dentro del bloque
        for word in inner.split():
            if word.strip():
                styled_words.append({"word": word.strip(), "style": style})
        last_end = m.end()

    # Resto después de la última etiqueta
    parts.append(script_marked[last_end:])
    plain_script = "".join(parts)
    # Normalizar espacios múltiples/newlines a uno o dos
    plain_script = re.sub(r"[ \t]+", " ", plain_script)
    plain_script = re.sub(r"\n\s*\n", "\n\n", plain_script)
    plain_script = plain_script.strip()

    return (plain_script, styled_words)
