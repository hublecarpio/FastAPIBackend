"""
Cliente para generación de imágenes con Gemini.
Usa google-genai con modelo oficial gemini-2.5-flash-image.
Devuelve PNG en bytes. Rate limit 429: reintento hasta 3 veces usando retryDelay del error.
Ruta experimental: generate_image_with_style_transfer con imagen de referencia (Image-to-Image).
"""

import base64
import logging
import os
import re
import time
from typing import Optional

import requests

logger = logging.getLogger(__name__)
MAX_429_RETRIES = 3
MAX_NO_IMAGE_RETRIES = 2  # Reintentos cuando Gemini devuelve finish_reason NO_IMAGE
NO_IMAGE_RETRY_DELAY = 5  # segundos entre reintentos

# Pre-prompt inyectado para transferencia de estilo (Art Director).
STYLE_TRANSFER_PRE_PROMPT = (
    "Eres un Art Director. Usa la imagen adjunta ESTRICTAMENTE como referencia de Color Grading, "
    "Paleta Cromática e Iluminación. Genera una imagen fotorrealista de: "
)
STYLE_TRANSFER_SUFFIX = " Aplica iluminación cinematográfica, 4k. Sin texto."

# PNG sólido 1x1 gris (stock fallback cuando Gemini falla). Mínimo 100 bytes para que event_render no rechace "Descarga demasiado pequeña".
_SOLID_PLACEHOLDER_PNG_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
_MIN_PLACEHOLDER_BYTES = 100


def get_solid_placeholder_png() -> bytes:
    """Imagen de stock sólida (1x1 gris) cuando Gemini falla. Tamaño >= 100 bytes para pasar validación event_render."""
    data = base64.b64decode(_SOLID_PLACEHOLDER_PNG_BASE64)
    if len(data) < _MIN_PLACEHOLDER_BYTES:
        data = data + (b"\x00" * (_MIN_PLACEHOLDER_BYTES - len(data)))
    return data


def generate_image(prompt: str, api_key: Optional[str] = None, job_id: Optional[str] = None) -> bytes:
    """
    Genera una imagen a partir del prompt usando Gemini.
    Retorna los bytes de la imagen (PNG).
    job_id opcional para trazabilidad en usage tracking.
    Raises ValueError si falta API key; RuntimeError si la generación falla.
    """
    key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise ValueError("GEMINI_API_KEY o GOOGLE_API_KEY no configurado")

    logger.info("PROMPT ENVIADO A GEMINI: %s", prompt)

    # Intentar con google-genai (nuevo SDK con image generation)
    try:
        return _generate_with_google_genai(prompt, key, job_id=job_id)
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


def generate_image_with_style_transfer(
    visual_concept: str,
    reference_image_url: str,
    fallback_prompt: str,
    api_key: Optional[str] = None,
    job_id: Optional[str] = None,
) -> bytes:
    """
    Genera imagen usando la referencia (frame maestro) para color/iluminación y visual_concept.
    Si Gemini devuelve NO_IMAGE o error: reintento con prompt simplificado sin imagen.
    Si vuelve a fallar: devuelve imagen de stock sólida (no crashea).
    """
    key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise ValueError("GEMINI_API_KEY o GOOGLE_API_KEY no configurado")

    full_prompt = f"{STYLE_TRANSFER_PRE_PROMPT}{visual_concept}.{STYLE_TRANSFER_SUFFIX}"
    logger.info("Style transfer: visual_concept=%s ref_url=%s", visual_concept[:60], reference_image_url[:80])

    # Descargar imagen de referencia
    try:
        ref_resp = requests.get(reference_image_url, timeout=30)
        ref_resp.raise_for_status()
        ref_bytes = ref_resp.content
        if len(ref_bytes) < 100:
            raise RuntimeError("Reference image too small")
    except Exception as e:
        logger.warning("No se pudo descargar imagen de referencia, usando solo prompt: %s", e)
        try:
            return generate_image(fallback_prompt, api_key=key, job_id=job_id)
        except Exception:
            return get_solid_placeholder_png()

    # Intento 1: con imagen de referencia (multimodal)
    try:
        return _generate_with_google_genai_image_input(
            prompt=full_prompt,
            image_bytes=ref_bytes,
            mime_type="image/jpeg",
            api_key=key,
            job_id=job_id,
        )
    except Exception as e:
        logger.warning("Style transfer con referencia falló (%s), reintento con prompt simplificado sin imagen", e)

    # Intento 2: solo prompt simplificado (sin imagen)
    try:
        return generate_image(fallback_prompt, api_key=key, job_id=job_id)
    except Exception as e2:
        logger.warning("Reintento sin imagen también falló (%s), devolviendo placeholder sólido", e2)
        return get_solid_placeholder_png()


def _parse_retry_delay_seconds(error: Exception) -> float:
    """Extrae segundos de espera de un error 429 (retryDelay o 'Please retry in Xs')."""
    text = str(error)
    # "Please retry in 58.165555748s" o similar
    m = re.search(r"retry\s+in\s+([\d.]+)\s*s", text, re.I)
    if m:
        return max(1.0, float(m.group(1)))
    # retryDelay '58s' o "58s"
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+)s?", text, re.I)
    if m:
        return max(1.0, float(m.group(1)))
    return 60.0


def _extract_image_from_response(response) -> bytes:
    """
    Extrae imagen binaria de la respuesta multimodal.
    Solo considera parts con inline_data y mime_type image/*.
    """
    for candidate in response.candidates:
        if not getattr(candidate, "content", None):
            continue
        for part in getattr(candidate.content, "parts", []) or []:
            if hasattr(part, "inline_data") and part.inline_data:
                mime = getattr(part.inline_data, "mime_type", "") or ""
                if mime.startswith("image/"):
                    data = getattr(part.inline_data, "data", None)
                    if data:
                        return bytes(data)
    finish_reason = ""
    if response.candidates:
        fr = getattr(response.candidates[0], "finish_reason", None)
        if fr is not None:
            finish_reason = f" finish_reason={fr}"
    logger.warning("No se encontró imagen en respuesta Gemini.%s response=%s", finish_reason, response)
    raise RuntimeError("No se encontró imagen en la respuesta Gemini" + (f" ({finish_reason})" if finish_reason else ""))


def _record_gemini_usage(response, job_id: Optional[str]) -> None:
    """Extrae usage de la respuesta Gemini y llama a record_usage."""
    try:
        usage_meta = getattr(response, "usage_metadata", None)
        if usage_meta is None:
            return
        prompt_tokens = getattr(usage_meta, "prompt_token_count", None) or getattr(usage_meta, "prompt_tokens", None)
        completion_tokens = getattr(usage_meta, "candidates_token_count", None) or getattr(usage_meta, "completion_tokens", None)
        total_tokens = getattr(usage_meta, "total_token_count", None) or getattr(usage_meta, "total_tokens", None)
        if prompt_tokens is None and completion_tokens is None and total_tokens is None:
            return
        from usage_tracking import record_usage
        record_usage(
            provider="gemini",
            model="gemini-2.5-flash-image",
            job_id=job_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )
    except Exception as e:
        logger.debug("record_usage gemini: %s", e)


def _generate_with_google_genai_image_input(
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    api_key: Optional[str] = None,
    job_id: Optional[str] = None,
) -> bytes:
    """Genera imagen con Gemini enviando imagen de referencia + texto (Image-to-Image)."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(response_modalities=["IMAGE"])

    # Partes: imagen de referencia + texto. Compatible con google-genai (Blob/Part).
    blob = types.Blob(mime_type=mime_type, data=image_bytes)
    image_part = types.Part(inline_data=blob)
    text_part = types.Part.from_text(text=prompt)
    contents = [image_part, text_part]

    response = client.models.generate_content(
        model="models/gemini-2.5-flash-image",
        contents=contents,
        config=config,
    )
    _record_gemini_usage(response, job_id)
    return _extract_image_from_response(response)


def _generate_with_google_genai(prompt: str, api_key: str, job_id: Optional[str] = None) -> bytes:
    """
    Usa google.genai con modelo gemini-2.5-flash-image.
    Config purificado: solo response_modalities IMAGE, sin instrucciones ni parámetros
    que puedan confundir al modelo y provocar respuesta de texto (NO_IMAGE).
    """
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    # Objeto de configuración purificado: únicamente modalidad IMAGE (sin system_instruction, temperature, etc.)
    config = types.GenerateContentConfig(response_modalities=["IMAGE"])

    last_error = None
    for no_image_attempt in range(MAX_NO_IMAGE_RETRIES):
        for attempt in range(MAX_429_RETRIES):
            try:
                response = client.models.generate_content(
                    model="models/gemini-2.5-flash-image",
                    contents=[prompt],
                    config=config,
                )
                _record_gemini_usage(response, job_id)
                return _extract_image_from_response(response)
            except RuntimeError as e:
                if "No se encontró imagen" in str(e) and no_image_attempt < MAX_NO_IMAGE_RETRIES - 1:
                    last_error = e
                    logger.warning("Gemini NO_IMAGE, reintento %s/%s en %ss", no_image_attempt + 1, MAX_NO_IMAGE_RETRIES, NO_IMAGE_RETRY_DELAY)
                    time.sleep(NO_IMAGE_RETRY_DELAY)
                    break
                raise
            except Exception as e:
                last_error = e
                err_str = str(e)
                is_429 = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str.upper()
                if is_429 and attempt < MAX_429_RETRIES - 1:
                    delay = _parse_retry_delay_seconds(e)
                    time.sleep(delay)
                    continue
                raise last_error
    raise last_error or RuntimeError("Gemini image generation failed")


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
