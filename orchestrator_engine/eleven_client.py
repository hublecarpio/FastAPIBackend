"""
Cliente ElevenLabs para TTS. Usa ELEVEN_API_KEY desde config.
"""

import os
from typing import Optional

import requests

from .config import get_config, OrchestratorConfigError

BASE_URL = "https://api.elevenlabs.io/v1/text-to-speech"
DEFAULT_TIMEOUT = 60


def generate_tts(
    text: str,
    voice_id: Optional[str] = None,
    timeout: Optional[int] = None,
) -> bytes:
    """
    Genera audio desde texto con ElevenLabs.
    Retorna bytes del audio (mp3 por defecto).

    - voice_id: desde parámetro o ENV ELEVEN_VOICE_ID. Si falta, lanza error.
    - timeout: segundos (default 60).
    """
    if not (text or "").strip():
        raise ValueError("generate_tts: text no puede estar vacío")

    vid = (voice_id or "").strip() or (os.environ.get("ELEVEN_VOICE_ID") or "").strip()
    if not vid:
        raise OrchestratorConfigError(
            "Para TTS con ElevenLabs se requiere voice_id (parámetro o variable ELEVEN_VOICE_ID)."
        )

    config = get_config()
    url = f"{BASE_URL}/{vid}"
    headers = {
        "xi-api-key": config.eleven_api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {"text": text.strip(), "output_format": "mp3"}

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout or DEFAULT_TIMEOUT)
    except requests.exceptions.Timeout as e:
        raise RuntimeError(f"ElevenLabs TTS timeout ({timeout or DEFAULT_TIMEOUT}s): {e}") from e
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"ElevenLabs TTS request failed: {e}") from e

    if resp.status_code != 200:
        msg = resp.text or resp.reason or f"HTTP {resp.status_code}"
        try:
            data = resp.json()
            msg = data.get("detail", data.get("message", msg))
        except Exception:
            pass
        raise RuntimeError(f"ElevenLabs TTS error (HTTP {resp.status_code}): {msg}")

    data = resp.content
    if not data or len(data) < 100:
        raise RuntimeError("ElevenLabs TTS devolvió respuesta vacía o inválida")

    return data
