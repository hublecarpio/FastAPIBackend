"""
Motor del pipeline de orquestacion. Ejecuta run_workflow en background y actualiza job_manager.
"""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Optional

import requests

from .config import get_config
from .job_manager import JobStatus, update_job
from .models import OrchestrateRenderRequest
from .storage import upload_bytes
from .eleven_client import generate_tts
from .heygen_client import generate_video_from_audio

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
HTTP_TIMEOUT = 120
POLL_INTERVAL = 5
POLL_TIMEOUT = 600


def run_workflow(job_id: str, request: OrchestrateRenderRequest) -> None:
    """
    Ejecuta el pipeline completo en background. Actualiza job_manager en cada paso.
    Marca job FAILED si algo falla tras reintentos.
    """
    try:
        config = get_config()
        base_url = (config.api_base_url or "").rstrip("/")
        if not base_url:
            raise RuntimeError("API_BASE_URL no configurado para llamadas internas")

        def _step(name: str, progress: int, fn, *args, **kwargs):
            update_job(job_id, status=JobStatus.RUNNING, current_step=name, progress=progress)
            for attempt in range(1, MAX_RETRIES + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as e:
                    logger.warning("Step %s attempt %s failed: %s", name, attempt, e)
                    if attempt == MAX_RETRIES:
                        raise
            return None

        # STEP 1 — TTS
        audio_bytes = _step("generating_audio", 5, generate_tts, request.script)
        if not audio_bytes or len(audio_bytes) < 100:
            raise RuntimeError("TTS devolvio audio vacio")

        # STEP 2 — MinIO audio
        audio_url = _step(
            "uploading_audio",
            10,
            upload_bytes,
            audio_bytes,
            f"audio/{job_id}/tts.mp3",
            "audio/mpeg",
        )

        # STEP 3 — Karaoke
        karaoke_resp = _step(
            "generating_karaoke",
            20,
            _post_json,
            f"{base_url}/generate_karaoke_subtitles/",
            {"audio_url": audio_url, "script": request.script, "mode": "highlight"},
        )
        overlays = karaoke_resp.get("overlays") or []
        if not overlays:
            raise RuntimeError("Karaoke no devolvio overlays")

        # STEP 4 — Split audio
        split_resp = _step(
            "splitting_audio",
            30,
            _post_json,
            f"{base_url}/split_audio/",
            {"audio_url": audio_url, "parts": 6},
        )
        segments_list = split_resp.get("segments") or []
        segment_audio_urls = [s["download_url"] for s in segments_list if s.get("download_url")]
        if not segment_audio_urls:
            raise RuntimeError("Split audio no devolvio segmentos con download_url")

        # STEP 5 — HeyGen por segmento (concurrente). Rotación determinística de avatares por índice.
        update_job(job_id, current_step="generating_heygen_videos", progress=35)
        avatar_ids = request.avatar_ids
        with ThreadPoolExecutor(max_workers=min(6, len(segment_audio_urls))) as ex:
            futures = {
                ex.submit(
                    generate_video_from_audio,
                    url,
                    avatar_ids[i % len(avatar_ids)],
                    720,
                    1280,
                    600,
                ): i
                for i, url in enumerate(segment_audio_urls)
            }
            results_by_index = [None] * len(segment_audio_urls)
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    results_by_index[idx] = fut.result()
                except Exception as e:
                    logger.exception("HeyGen segment failed: %s", e)
                    raise RuntimeError(f"HeyGen fallo: {e}") from e
        video_urls = list(results_by_index)
        if len(video_urls) != len(segment_audio_urls) or any(u is None for u in video_urls):
            raise RuntimeError("No todos los segmentos HeyGen se generaron")
        update_job(job_id, progress=50)

        # STEP 6 — Concat videos
        concat_resp = _step(
            "concatenating_videos",
            55,
            _post_json,
            f"{base_url}/concat_videos/",
            {"video_urls": video_urls, "audio_url": audio_url},
        )
        concat_job_id = concat_resp.get("job_id")
        if not concat_job_id:
            raise RuntimeError("concat_videos no devolvio job_id")
        base_video_url = _poll_job_until_done(base_url, f"/jobs/{concat_job_id}", "download_url", "concat")
        update_job(job_id, progress=60)

        # STEP 7 — Planner timeline
        planner_resp = _step(
            "generating_timeline",
            65,
            _post_json,
            f"{base_url}/planner/generate_timeline",
            {"overlays": overlays},
        )
        timeline = planner_resp.get("timeline")
        asset_prompts = planner_resp.get("asset_prompts") or []
        if not timeline:
            raise RuntimeError("Planner no devolvio timeline")
        # Serializar timeline/asset_prompts para event_render (timeline es dict; asset_prompts list of dict)
        if hasattr(timeline, "model_dump"):
            timeline = timeline.model_dump()
        if asset_prompts and hasattr(asset_prompts[0], "model_dump"):
            asset_prompts = [p.model_dump() for p in asset_prompts]
        update_job(job_id, progress=70)

        # STEP 8 — Assets
        asset_resp = _step(
            "generating_assets",
            75,
            _post_json,
            f"{base_url}/asset/generate",
            {"asset_prompts": asset_prompts},
        )
        raw_asset_urls = asset_resp.get("asset_urls") or []
        asset_urls = [base_url + u if u.startswith("/") else u for u in raw_asset_urls if u]
        update_job(job_id, progress=80)

        # STEP 9 — Event render
        render_body = {
            "base_video_url": base_video_url,
            "audio_url": audio_url,
            "asset_urls": asset_urls,
            "timeline": timeline,
        }
        render_resp = _step(
            "rendering_final",
            85,
            _post_json,
            f"{base_url}/event_render/render_event_video/",
            render_body,
        )
        render_job_id = render_resp.get("job_id")
        if not render_job_id:
            raise RuntimeError("event_render no devolvio job_id")
        render_result = _poll_job_until_done(
            base_url,
            f"/event_render/jobs/{render_job_id}",
            "result",
            "event_render",
            result_key="result",
        )
        # Descargar desde /videos/{filename}
        res = render_result or {}
        filename = res.get("filename") or (res.get("path") or "").split("/")[-1]
        if not filename:
            raise RuntimeError("event_render result sin filename")
        update_job(job_id, progress=90)

        # STEP 10 — Descargar video y subir a MinIO
        video_resp = requests.get(f"{base_url}/videos/{filename}", timeout=HTTP_TIMEOUT)
        video_resp.raise_for_status()
        video_bytes = video_resp.content
        if len(video_bytes) < 1000:
            raise RuntimeError("Video final descargado vacio o invalido")
        final_url = upload_bytes(video_bytes, f"final/{job_id}/video.mp4", "video/mp4")
        update_job(
            job_id,
            status=JobStatus.COMPLETED,
            current_step="completed",
            progress=100,
            result_url=final_url,
        )
        logger.info("Orchestrator job %s completed: %s", job_id, final_url)

    except Exception as e:
        logger.exception("Orchestrator workflow failed for job %s: %s", job_id, e)
        update_job(
            job_id,
            status=JobStatus.FAILED,
            error=str(e),
        )


def _post_json(url: str, body: dict, timeout: int = HTTP_TIMEOUT) -> dict:
    resp = requests.post(url, json=body, timeout=timeout, headers={"Content-Type": "application/json"})
    resp.raise_for_status()
    return resp.json()


def _poll_job_until_done(
    base_url: str,
    path: str,
    url_key: str,
    label: str,
    result_key: Optional[str] = None,
) -> Any:
    """Poll GET base_url+path hasta status completed; devuelve job[url_key] o job[result_key]."""
    url = base_url.rstrip("/") + path
    deadline = time.monotonic() + POLL_TIMEOUT
    while time.monotonic() < deadline:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        status = (data.get("status") or "").lower()
        if status == "completed":
            if result_key and result_key in data:
                return data[result_key]
            return data.get(url_key)
        if status == "failed":
            err = data.get("error", "Unknown error")
            raise RuntimeError(f"{label} job failed: {err}")
        time.sleep(POLL_INTERVAL)
    raise TimeoutError(f"{label} job no completo en {POLL_TIMEOUT}s")
