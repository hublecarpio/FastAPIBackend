"""
Cliente para Suno API: generar música instrumental de fondo y obtener URL por polling.
Ver https://docs.sunoapi.org/
"""

import logging
import time
from typing import Optional

import requests

logger = logging.getLogger(__name__)

SUNO_API_BASE = "https://api.sunoapi.org"
SUNO_GENERATE_URL = f"{SUNO_API_BASE}/api/v1/generate"
SUNO_RECORD_INFO_URL = f"{SUNO_API_BASE}/api/v1/generate/record-info"
# Suno requiere callBackUrl; usamos polling, se puede pasar URL dummy
SUNO_CALLBACK_DUMMY = "https://example.com/suno-callback"
SUNO_POLL_INTERVAL = 15
SUNO_POLL_MAX_WAIT = 300  # 5 min max esperando la pista


def start_background_music(api_key: str, duration_hint_sec: Optional[float] = None) -> Optional[str]:
    """
    Lanza generación de una pista instrumental de fondo.
    Retorna task_id o None si falla. duration_hint_sec no se envía a Suno (la API no lo soporta).
    """
    if not (api_key or "").strip():
        return None
    headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}
    # Modo simple: customMode false, instrumental true, solo prompt (max 500 chars)
    body = {
        "customMode": False,
        "instrumental": True,
        "prompt": "Calm instrumental background music for a video, soft and neutral, no vocals.",
        "model": "V4_5",
        "callBackUrl": SUNO_CALLBACK_DUMMY,
    }
    try:
        r = requests.post(SUNO_GENERATE_URL, json=body, headers=headers, timeout=30)
        if r.status_code != 200:
            logger.warning("Suno generate status %s: %s", r.status_code, r.text[:200])
            return None
        data = r.json()
        if data.get("code") != 200:
            logger.warning("Suno generate code %s: %s", data.get("code"), data.get("msg"))
            return None
        task_id = (data.get("data") or {}).get("taskId")
        if task_id:
            logger.info("Suno task started: %s", task_id)
        return task_id
    except Exception as e:
        logger.warning("Suno start_background_music failed: %s", e)
        return None


def poll_background_music_url(api_key: str, task_id: str, timeout_sec: int = SUNO_POLL_MAX_WAIT) -> Optional[str]:
    """
    Hace polling a Get Music Generation Details hasta SUCCESS.
    Retorna la URL del primer audio (audioUrl) o None.
    """
    if not (api_key or "").strip() or not task_id:
        return None
    headers = {"Authorization": f"Bearer {api_key.strip()}"}
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            r = requests.get(
                SUNO_RECORD_INFO_URL,
                params={"taskId": task_id},
                headers=headers,
                timeout=30,
            )
            if r.status_code != 200:
                time.sleep(SUNO_POLL_INTERVAL)
                continue
            data = r.json()
            if data.get("code") != 200:
                time.sleep(SUNO_POLL_INTERVAL)
                continue
            inner = data.get("data") or {}
            status = (inner.get("response") or {}).get("status")
            if status == "SUCCESS":
                suno_data = (inner.get("response") or {}).get("sunoData") or []
                if suno_data and len(suno_data) > 0:
                    url = suno_data[0].get("audioUrl") or suno_data[0].get("audio_url")
                    if url:
                        return url
                return None
            if status in ("GENERATE_AUDIO_FAILED", "CREATE_TASK_FAILED", "SENSITIVE_WORD_ERROR", "CALLBACK_EXCEPTION"):
                logger.warning("Suno task failed: %s", status)
                return None
        except Exception as e:
            logger.warning("Suno poll error: %s", e)
        time.sleep(SUNO_POLL_INTERVAL)
    logger.warning("Suno poll timeout for task %s", task_id)
    return None
