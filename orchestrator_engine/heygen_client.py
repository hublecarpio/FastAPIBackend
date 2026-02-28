"""
Cliente HeyGen: modo audio-driven avatar.
El avatar se anima con un audio pre-generado accesible por URL pública.
"""

import logging
import time
import requests

from .config import get_config

logger = logging.getLogger(__name__)

BASE_URL = "https://api.heygen.com"
CREATE_PATH = "/v2/video/generate"
STATUS_PATH = "/v1/video_status.get"
DEFAULT_TIMEOUT_SEC = 600
POLL_INTERVAL_SEC = 3


def generate_video_from_audio(
    audio_url: str,
    avatar_id: str,
    width: int = 720,
    height: int = 1280,
    timeout_sec: int = 600,
) -> str:
    """
    Genera video en HeyGen en modo audio-driven: el avatar se anima con el
    audio indicado (URL pública de un mp3 u otro audio).

    - audio_url: URL pública del audio (ej. MinIO o CDN).
    - avatar_id: id del avatar HeyGen.
    - width, height: dimensiones del video (default 720x1280).
    - timeout_sec: tiempo máximo de espera en segundos (default 600).

    Retorna la URL de descarga (download_url si existe, si no video_url).
    """
    if not (audio_url or "").strip():
        raise ValueError("generate_video_from_audio: audio_url no puede estar vacío")
    if not (avatar_id or "").strip():
        raise ValueError("generate_video_from_audio: avatar_id no puede estar vacío")

    config = get_config()
    headers = {"x-api-key": config.heygen_api_key, "Content-Type": "application/json"}

    body = {
        "video_inputs": [
            {
                "character": {
                    "type": "avatar",
                    "avatar_id": avatar_id.strip(),
                },
                "voice": {
                    "type": "audio",
                    "audio_url": audio_url.strip(),
                },
            }
        ],
        "dimension": {
            "width": width,
            "height": height,
        },
    }

    logger.info(
        "HeyGen: creating audio-driven video (avatar_id=%s, audio_url=%s)",
        avatar_id,
        audio_url[:80] + "..." if len(audio_url) > 80 else audio_url,
    )
    try:
        resp = requests.post(
            f"{BASE_URL}{CREATE_PATH}",
            json=body,
            headers=headers,
            timeout=30,
        )
    except requests.exceptions.RequestException as e:
        logger.exception("HeyGen: create request failed")
        raise RuntimeError(f"HeyGen create video request failed: {e}") from e

    if resp.status_code != 200:
        msg = _extract_error_message(resp, "HeyGen create video")
        logger.error("HeyGen: create failed HTTP %s - %s", resp.status_code, msg)
        raise RuntimeError(msg)

    try:
        data = resp.json()
    except Exception as e:
        raise RuntimeError(f"HeyGen create: invalid JSON response: {e}") from e

    video_id = (data.get("data") or {}).get("video_id")
    if not video_id:
        raise RuntimeError("HeyGen create: response missing data.video_id")

    logger.info("HeyGen: video_id=%s, polling until completed (timeout=%ss)", video_id, timeout_sec)

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            status_resp = requests.get(
                f"{BASE_URL}{STATUS_PATH}",
                params={"video_id": video_id},
                headers=headers,
                timeout=15,
            )
        except requests.exceptions.RequestException as e:
            logger.warning("HeyGen: status request failed: %s", e)
            time.sleep(POLL_INTERVAL_SEC)
            continue

        if status_resp.status_code != 200:
            logger.warning("HeyGen: status HTTP %s", status_resp.status_code)
            time.sleep(POLL_INTERVAL_SEC)
            continue

        try:
            status_data = status_resp.json()
        except Exception:
            time.sleep(POLL_INTERVAL_SEC)
            continue

        inner = status_data.get("data") or {}
        status = (inner.get("status") or "").lower()
        error_info = inner.get("error")

        if status == "completed":
            download_url = inner.get("download_url")
            video_url = inner.get("video_url")
            result = download_url or video_url
            if not result:
                raise RuntimeError("HeyGen: status completed but download_url and video_url missing")
            logger.info("HeyGen: video_id=%s completed", video_id)
            return result

        if status == "failed":
            msg = "HeyGen video generation failed"
            if error_info is not None:
                if isinstance(error_info, dict):
                    msg = error_info.get("detail") or error_info.get("message") or msg
                else:
                    msg = str(error_info)
            logger.error("HeyGen: video_id=%s failed - %s", video_id, msg)
            raise RuntimeError(msg)

        logger.debug("HeyGen: video_id=%s status=%s", video_id, status)
        time.sleep(POLL_INTERVAL_SEC)

    raise TimeoutError(f"HeyGen: timeout ({timeout_sec}s) waiting for video_id={video_id}")


def _extract_error_message(resp: requests.Response, prefix: str) -> str:
    try:
        j = resp.json()
        msg = j.get("message") or j.get("detail") or j.get("error") or resp.text or resp.reason
    except Exception:
        msg = resp.text or resp.reason or f"HTTP {resp.status_code}"
    return f"{prefix}: {msg}"
