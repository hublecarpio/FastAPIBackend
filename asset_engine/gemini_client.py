"""
Cliente para generación de imágenes con Gemini.
Usa google-genai (Gemini 2.0 Flash image generation) o google-generativeai como fallback.
Devuelve PNG en bytes.
"""

import os
from typing import Optional


def generate_image(prompt: str, api_key: Optional[str] = None) -> bytes:
    """
    Genera una imagen a partir del prompt usando Gemini.
    Retorna los bytes de la imagen (PNG).
    Raises ValueError si falta API key; RuntimeError si la generación falla.
    """
    key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise ValueError("GEMINI_API_KEY o GOOGLE_API_KEY no configurado")

    # Intentar con google-genai (nuevo SDK con image generation)
    try:
        return _generate_with_google_genai(prompt, key)
    except ImportError:
        pass

    # Fallback: google-generativeai (GenerativeModel, si el modelo soporta imagen)
    try:
        return _generate_with_generativeai(prompt, key)
    except ImportError:
        raise RuntimeError(
            "Instala un cliente Gemini: pip install google-genai (recomendado para imagen) "
            "o pip install google-generativeai"
        )


def _generate_with_google_genai(prompt: str, api_key: str) -> bytes:
    """Usa google.genai con model image-generation."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    # Modelo con soporte de generación de imagen
    model_id = "gemini-2.0-flash-exp-image-generation"
    response = client.models.generate_content(
        model=model_id,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["TEXT", "IMAGE"],
        ),
    )

    if not response.candidates or not response.candidates[0].content.parts:
        raise RuntimeError("Gemini no devolvió contenido de imagen")

    for part in response.candidates[0].content.parts:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return bytes(part.inline_data.data)

    raise RuntimeError("Gemini no incluyó imagen en la respuesta")


def _generate_with_generativeai(prompt: str, api_key: str) -> bytes:
    """Fallback con google-generativeai (GenerativeModel)."""
    import google.generativeai as genai

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.0-flash-exp")

    # Algunos modelos permiten response_mime_type para imagen
    config = getattr(genai, "GenerationConfig", None)
    kwargs = {}
    if config:
        try:
            kwargs["generation_config"] = config(response_mime_type="image/png")
        except Exception:
            pass

    response = model.generate_content([prompt], **kwargs)

    if not response.candidates or not response.candidates[0].content.parts:
        raise RuntimeError("Gemini no devolvió imagen (modelo puede no soportar generación de imagen)")

    for part in response.candidates[0].content.parts:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return bytes(part.inline_data.data)

    raise RuntimeError("Respuesta sin imagen; usa modelo con image generation (ej. google-genai + gemini-2.0-flash-exp-image-generation)")
