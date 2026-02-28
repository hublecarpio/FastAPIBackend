"""
Heurísticas simples para detectar palabras clave (visuales / sustantivos / largas).
Sin IA; solo listas y reglas.
"""

from typing import List, Tuple
from .models import KaraokeWord


# Palabras que suelen tener representación visual fuerte (B-roll, iconos).
VISUAL_WORDS = frozenset({
    "dinero", "mundo", "crecer", "éxito", "velocidad", "futuro", "tiempo",
    "vida", "familia", "trabajo", "negocio", "crecimiento", "objetivo",
    "meta", "logro", "sueño", "sueños", "cambio", "oportunidad", "crecimiento",
    "inversión", "ahorro", "riqueza", "felicidad", "amor", "salud",
    "libertad", "viaje", "aventura", "innovación", "tecnología", "equipo",
    "liderazgo", "estrategia", "resultado", "resultados", "éxitos",
    "triunfo", "victoria", "superación", "desarrollo", "progreso",
    "cash", "money", "growth", "success", "speed", "world",
})

# Sustantivos comunes en español (muestra; se puede ampliar).
COMMON_NOUNS = frozenset({
    "persona", "tiempo", "año", "día", "vida", "hombre", "mujer", "cosa",
    "manera", "mundo", "casa", "país", "parte", "caso", "vez", "lugar",
    "trabajo", "forma", "grupo", "número", "problema", "sistema", "estado",
    "momento", "nombre", "punto", "idea", "empresa", "servicio", "producto",
    "mercado", "cliente", "proyecto", "equipo", "negocio", "solución",
    "oportunidad", "resultado", "objetivo", "meta", "estrategia", "cambio",
    "desarrollo", "crecimiento", "futuro", "presente", "pasado",
})

# Mínimo de caracteres para considerar "palabra larga" como candidata.
MIN_LENGTH_FOR_LONG_WORD = 7


def normalize_word(word: str) -> str:
    """Normaliza para comparación (minúsculas, sin acentos opcional)."""
    w = word.strip().lower()
    # Normalización básica de acentos (opcional)
    replacements = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u"}
    for a, b in replacements.items():
        w = w.replace(a, b)
    return w


def is_visual_word(word: str) -> bool:
    """True si la palabra está en la lista visual."""
    return normalize_word(word) in VISUAL_WORDS


def is_common_noun(word: str) -> bool:
    """True si está en la lista de sustantivos comunes."""
    return normalize_word(word) in COMMON_NOUNS


def is_long_word(word: str, min_length: int = MIN_LENGTH_FOR_LONG_WORD) -> bool:
    """True si la palabra tiene más de min_length caracteres (alfanuméricos)."""
    clean = "".join(c for c in word if c.isalnum())
    return len(clean) >= min_length


def is_keyword(word: str) -> bool:
    """
    True si la palabra se considera clave por heurísticas:
    - Está en VISUAL_WORDS, o
    - Es sustantivo común, o
    - Tiene más de 6 caracteres.
    """
    if not word or not word.strip():
        return False
    n = normalize_word(word)
    return (
        n in VISUAL_WORDS
        or n in COMMON_NOUNS
        or is_long_word(word, MIN_LENGTH_FOR_LONG_WORD)
    )


def get_keyword_positions(words: List[KaraokeWord]) -> List[Tuple[int, KaraokeWord]]:
    """
    Devuelve (índice, palabra) de las palabras que pasan is_keyword.
    Orden conserva el orden original de aparición.
    """
    return [(i, w) for i, w in enumerate(words) if is_keyword(w.word)]
