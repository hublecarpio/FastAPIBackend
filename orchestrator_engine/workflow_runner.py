"""
Motor del pipeline de orquestacion. Ejecuta run_workflow en background y actualiza job_manager.
"""

import logging
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests

from .config import get_config
from .suno_client import poll_background_music_url, start_background_music
from .job_manager import JobStatus, get_job, update_job
from .models import OrchestrateRenderRequest
from .auto_style_words import detect_styled_words
from .script_style import parse_marked_script
from .storage import upload_bytes, upload_file
from .eleven_client import generate_tts
from .heygen_client import generate_video_from_audio

try:
    from planner_engine.timeline_builder import filter_timeline_to_asset_count
except ImportError:
    filter_timeline_to_asset_count = None

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
HTTP_TIMEOUT = 120
POLL_INTERVAL = 5
POLL_TIMEOUT = 600
# Event render (FFmpeg con muchos overlays) puede tardar mucho; no fallar por tiempo.
EVENT_RENDER_POLL_TIMEOUT = 7200

# Reintentos para segmentos HeyGen cuando el backend falla con errores transitorios (CUDA, 5xx, timeout).
HEYGEN_SEGMENT_RETRIES = 3
HEYGEN_RETRY_DELAY_SEC = 25


def _is_heygen_error_transient(error: Exception) -> bool:
    """True si el error de HeyGen parece transitorio (backend CUDA/5xx/timeout)."""
    msg = (str(error) or "").lower()
    return any(
        x in msg
        for x in (
            "cuda",
            "timeout",
            "internal",
            "500",
            "502",
            "503",
            "resource",
            "temporarily",
            "overload",
        )
    )


def _generate_heygen_segment_with_retries(
    audio_url: str,
    avatar_id: str,
    width: int = 720,
    height: int = 1280,
    timeout_sec: int = 600,
) -> str:
    """Llama a HeyGen con reintentos ante fallos transitorios (CUDA, 5xx, timeout)."""
    last_error = None
    for attempt in range(1, HEYGEN_SEGMENT_RETRIES + 1):
        try:
            return generate_video_from_audio(
                audio_url, avatar_id, width=width, height=height, timeout_sec=timeout_sec
            )
        except Exception as e:
            last_error = e
            if not _is_heygen_error_transient(e) or attempt >= HEYGEN_SEGMENT_RETRIES:
                raise
            logger.warning(
                "HeyGen segment transient error (attempt %s/%s), retrying in %ss: %s",
                attempt, HEYGEN_SEGMENT_RETRIES, HEYGEN_RETRY_DELAY_SEC, e,
            )
            time.sleep(HEYGEN_RETRY_DELAY_SEC)
    raise last_error or RuntimeError("HeyGen segment failed")


def _merge_payload(job_id: str, payload: dict, **kwargs: Any) -> None:
    """Actualiza payload: solo agrega o actualiza campos, nunca borra. Persiste en DB."""
    p = dict(payload)
    p.update(kwargs)
    update_job(job_id, payload_json=p)
    payload.clear()
    payload.update(p)


def _run_heygen_segments_only(
    job_id: str,
    payload: dict,
    segment_audio_urls: list,
    avatar_ids: list,
    config: Any,
    _step: Any,
) -> list:
    """
    Ejecuta solo HeyGen por segmento; actualiza payload con heygen_video_urls y devuelve video_urls.
    """
    if payload.get("heygen_video_urls"):
        return payload["heygen_video_urls"]
    update_job(job_id, current_step="generating_heygen_videos", progress=35)
    with ThreadPoolExecutor(max_workers=min(6, len(segment_audio_urls))) as ex:
        futures = {
            ex.submit(
                _generate_heygen_segment_with_retries,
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
                heygen_url = fut.result()
                download_resp = requests.get(
                    heygen_url,
                    headers={"X-Api-Key": config.heygen_api_key},
                    timeout=HTTP_TIMEOUT,
                )
                if download_resp.status_code != 200:
                    err_body = download_resp.text or (download_resp.content.decode(errors="replace") if download_resp.content else str(download_resp.status_code))
                    raise RuntimeError(err_body)
                video_bytes = download_resp.content
                minio_url = upload_bytes(
                    data=video_bytes,
                    key=f"heygen/{job_id}/segment_{idx}.mp4",
                    content_type="video/mp4",
                )
                results_by_index[idx] = minio_url
            except Exception as e:
                logger.exception("HeyGen segment failed: %s", e)
                raise RuntimeError(f"HeyGen fallo: {e}") from e
        video_urls = list(results_by_index)
    if len(video_urls) != len(segment_audio_urls) or any(u is None for u in video_urls):
        raise RuntimeError("No todos los segmentos HeyGen se generaron")
    update_job(job_id, progress=50)
    _merge_payload(job_id, payload, heygen_video_urls=video_urls)
    return video_urls


def _run_concat_only(
    job_id: str,
    payload: dict,
    video_urls: list,
    audio_url: str,
    base_url: str,
    _step: Any,
) -> str:
    """
    Ejecuta solo Concat dado video_urls; actualiza payload con base_video_url y devuelve base_video_url.
    """
    if payload.get("base_video_url"):
        return payload["base_video_url"]
    concat_resp = _step(
        "concatenating_videos",
        55,
        _post_json,
        f"{base_url}/concat_videos/",
        {"video_urls": video_urls, "audio_url": audio_url, "job_id": job_id},
    )
    concat_job_id = concat_resp.get("job_id")
    if not concat_job_id:
        raise RuntimeError("concat_videos no devolvio job_id")
    base_video_url = _poll_job_until_done(base_url, f"/jobs/{concat_job_id}", "download_url", "concat")
    update_job(job_id, progress=60)
    _merge_payload(job_id, payload, base_video_url=base_video_url)
    return base_video_url


def _run_heygen_and_concat(
    job_id: str,
    payload: dict,
    segment_audio_urls: list,
    audio_url: str,
    base_url: str,
    avatar_ids: list,
    config: Any,
    _step: Any,
) -> str:
    """
    Ejecuta HeyGen por segmento y Concat; actualiza payload y devuelve base_video_url.
    Usado para poder lanzar esta rama en paralelo con la generación de assets.
    """
    video_urls = _run_heygen_segments_only(
        job_id, payload, segment_audio_urls, avatar_ids, config, _step
    )
    return _run_concat_only(job_id, payload, video_urls, audio_url, base_url, _step)


def run_workflow(job_id: str, request: OrchestrateRenderRequest, resume: bool = False, use_style_transfer: bool = False) -> None:
    """
    Ejecuta el pipeline completo en background. Actualiza job_manager en cada paso.
    Si resume=True, carga payload del job y salta pasos ya completados.
    Si use_style_transfer=True (ruta experimental), planner devuelve visual_concept y se extrae frame maestro para assets.
    """
    try:
        config = get_config()
        base_url = (config.api_base_url or "").rstrip("/")
        if not base_url:
            raise RuntimeError("API_BASE_URL no configurado para llamadas internas")

        job_data = get_job(job_id) or {}
        payload = dict((job_data.get("payload_json") or job_data.get("payload") or {}))

        # Si viene script_marked, parsear y rellenar script + styled_words en payload antes de TTS/karaoke.
        script_marked = getattr(request, "script_marked", None)
        if script_marked:
            plain_script, parsed_styled_words = parse_marked_script(script_marked)
            _merge_payload(job_id, payload, script=plain_script, styled_words=parsed_styled_words)

        script_for_pipeline = payload.get("script", request.script)
        # Fallback: si no hay styled_words ni script_marked, detectar automáticamente palabras a estilizar.
        if not payload.get("styled_words") and not getattr(request, "styled_words", None) and (script_for_pipeline or "").strip():
            auto_styled = detect_styled_words(script_for_pipeline or "")
            if auto_styled:
                _merge_payload(job_id, payload, styled_words=auto_styled)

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

        # Rerender: con resume=True, si ya existen base_video_url y asset_urls, saltar al Step 9 (sin Audio/HeyGen/Concat).
        if resume and payload.get("base_video_url") and payload.get("asset_urls") and payload.get("timeline") and payload.get("audio_url"):
            logger.info("Rerender: base_video_url y asset_urls en payload, saltando a Step 9 (Render Final)")
            base_video_url = payload["base_video_url"]
            asset_urls = payload["asset_urls"]
            timeline = payload["timeline"]
            audio_url = payload["audio_url"]
        else:
            # STEP 1 — TTS (+ upload audio). Idempotente: si ya hay audio_url, skip.
            if payload.get("audio_url"):
                audio_url = payload["audio_url"]
                update_job(job_id, current_step="uploading_audio", progress=10)
                logger.info("Skip generating_audio/uploading_audio (audio_url ya en payload)")
            else:
                audio_bytes = _step("generating_audio", 5, generate_tts, script_for_pipeline)
                if not audio_bytes or len(audio_bytes) < 100:
                    raise RuntimeError("TTS devolvio audio vacio")
                audio_url = _step(
                    "uploading_audio",
                    10,
                    upload_bytes,
                    audio_bytes,
                    f"audio/{job_id}/tts.mp3",
                    "audio/mpeg",
                )
                _merge_payload(job_id, payload, audio_url=audio_url)

            # STEP 3 — Karaoke. Idempotente: si ya hay overlays, skip.
            if payload.get("overlays") is not None:
                overlays = payload["overlays"]
                update_job(job_id, current_step="generating_karaoke", progress=20)
                logger.info("Skip generating_karaoke (overlays ya en payload)")
            else:
                karaoke_body = {"audio_url": audio_url, "script": script_for_pipeline, "mode": "highlight"}
                if getattr(request, "subtitle_style", None):
                    for k, v in request.subtitle_style.model_dump().items():
                        if v is not None:
                            karaoke_body[k] = v
                karaoke_resp = _step(
                    "generating_karaoke",
                    20,
                    _post_json,
                    f"{base_url}/generate_karaoke_subtitles/",
                    karaoke_body,
                )
                overlays = karaoke_resp.get("overlays") or []
                if not overlays:
                    raise RuntimeError("Karaoke no devolvio overlays")
                _merge_payload(job_id, payload, overlays=overlays)

            # STEP 3.5 — Suno música de fondo (opcional): lanzar generación para tener URL antes del render.
            suno_key = os.environ.get("SUNO_API_KEY", "").strip()
            if suno_key and not payload.get("suno_task_id"):
                duration_sec = max((o.get("end") or 0) for o in overlays) if overlays else 0
                if duration_sec > 0:
                    task_id = start_background_music(suno_key, duration_sec)
                    if task_id:
                        _merge_payload(job_id, payload, suno_task_id=task_id)

            # STEP 4 — Split audio. Idempotente: si ya hay segment_urls, skip.
            if payload.get("segment_urls"):
                segment_audio_urls = payload["segment_urls"]
                update_job(job_id, current_step="splitting_audio", progress=30)
                logger.info("Skip splitting_audio (segment_urls ya en payload)")
            else:
                split_resp = _step(
                    "splitting_audio",
                    30,
                    _post_json,
                    f"{base_url}/split_audio/",
                    {
                        "audio_url": audio_url,
                        "job_id": job_id,
                        "target_segment_seconds": 10.0,
                        "min_total_seconds_no_split": 20.0,
                        "min_segment_seconds": 5.0,
                        "min_segment_seconds_merge": 4.0,
                    },
                )
                segments_list = split_resp.get("segments") or []
                segment_audio_urls = [s["download_url"] for s in segments_list if s.get("download_url")]
                if not segment_audio_urls:
                    raise RuntimeError("Split audio no devolvio segmentos con download_url")
                _merge_payload(job_id, payload, segment_urls=segment_audio_urls)

            # Validar que todas las URLs de audio sean públicas antes de enviar a HeyGen.
            public_base = (config.minio_public_base_url or "").rstrip("/")
            _forbidden_hosts = {"localhost", "127.0.0.1", "video-apiv2", "minio", "api", "app"}
            for i, url in enumerate(segment_audio_urls):
                logger.info("HeyGen: audio_url (segment_%s)=%s", i, url)
                if not url or not url.startswith("https://"):
                    raise RuntimeError(
                        f"audio_url no es público: el segmento {i} no usa https (url={url!r}). "
                        "HeyGen requiere URLs accesibles por internet; use MINIO_PUBLIC_BASE_URL con https."
                    )
                parsed = urlparse(url)
                host = (parsed.hostname or "").lower()
                if host in _forbidden_hosts or host.startswith("10."):
                    raise RuntimeError(
                        f"audio_url no es público: el segmento {i} usa host interno o privado (host={host!r}). "
                        "No use localhost, 127.0.0.1, 10.x.x.x ni nombres de servicio Docker."
                    )
                if public_base and not url.startswith(public_base):
                    raise RuntimeError(
                        f"audio_url no es público: el segmento {i} no usa el dominio configurado. "
                        f"Esperado que comience con MINIO_PUBLIC_BASE_URL={public_base!r}; recibido={url!r}"
                    )

            # STEP 3b — Planner timeline (early: solo necesita overlays; permite paralelizar HeyGen+Concat con Assets).
            if payload.get("timeline") is not None and payload.get("asset_prompts") is not None:
                timeline = payload["timeline"]
                asset_prompts = payload["asset_prompts"]
                update_job(job_id, current_step="generating_timeline", progress=67)
                logger.info("Skip generating_timeline (timeline y asset_prompts ya en payload)")
            else:
                planner_body = {"overlays": overlays}
                if use_style_transfer:
                    planner_body["use_style_transfer"] = True
                if getattr(request, "subtitle_style", None):
                    planner_body["subtitle_style"] = request.subtitle_style.model_dump()
                styled_words_list = payload.get("styled_words")
                if styled_words_list is None and getattr(request, "styled_words", None):
                    styled_words_list = [w.model_dump() for w in request.styled_words]
                if styled_words_list:
                    planner_body["styled_words"] = styled_words_list
                planner_resp = _step(
                    "generating_timeline",
                    65,
                    _post_json,
                    f"{base_url}/planner/generate_timeline",
                    planner_body,
                )
                timeline = planner_resp.get("timeline")
                asset_prompts = planner_resp.get("asset_prompts") or []
                if not timeline:
                    raise RuntimeError("Planner no devolvio timeline")
                if hasattr(timeline, "model_dump"):
                    timeline = timeline.model_dump()
                if asset_prompts and hasattr(asset_prompts[0], "model_dump"):
                    asset_prompts = [p.model_dump() for p in asset_prompts]
                update_job(job_id, progress=70)
                _merge_payload(job_id, payload, timeline=timeline, asset_prompts=asset_prompts)

            # HeyGen+Concat y Assets: en paralelo (con o sin style transfer); frame desde primer segmento si style transfer.
            if use_style_transfer:
                # Obtener video_urls (HeyGen si hace falta).
                if payload.get("heygen_video_urls"):
                    video_urls = payload["heygen_video_urls"]
                else:
                    video_urls = _run_heygen_segments_only(
                        job_id, payload, segment_audio_urls, request.avatar_ids, config, _step
                    )
                need_concat = not payload.get("base_video_url")
                need_assets = not payload.get("asset_urls")
                if need_concat and need_assets:
                    # Paralelo: Concat y (frame desde video_urls[0] + Assets).
                    def _frame_and_assets():
                        style_ref_url = _step(
                            "extracting_style_frame",
                            72,
                            _extract_and_upload_style_frame,
                            video_urls[0],
                            job_id,
                        )
                        return _asset_generate_via_job(
                            base_url, asset_prompts, job_id, style_ref_url=style_ref_url
                        )
                    with ThreadPoolExecutor(max_workers=2) as ex:
                        fut_concat = ex.submit(
                            _run_concat_only,
                            job_id, payload, video_urls, audio_url, base_url, _step,
                        )
                        fut_assets = ex.submit(_frame_and_assets)
                        base_video_url = fut_concat.result()
                        raw_asset_urls = fut_assets.result()
                    asset_urls = [base_url + u if u.startswith("/") else u for u in (raw_asset_urls or []) if u]
                    update_job(job_id, progress=80)
                    _merge_payload(job_id, payload, asset_urls=asset_urls)
                elif need_concat:
                    base_video_url = _run_concat_only(
                        job_id, payload, video_urls, audio_url, base_url, _step
                    )
                    asset_urls = payload.get("asset_urls") or []
                elif need_assets:
                    base_video_url = payload["base_video_url"]
                    style_ref_url = _step(
                        "extracting_style_frame",
                        72,
                        _extract_and_upload_style_frame,
                        video_urls[0],
                        job_id,
                    )
                    raw_asset_urls = _step(
                        "generating_assets",
                        75,
                        _asset_generate_via_job,
                        base_url,
                        asset_prompts,
                        job_id,
                        style_ref_url=style_ref_url,
                    )
                    asset_urls = [base_url + u if u.startswith("/") else u for u in (raw_asset_urls or []) if u]
                    update_job(job_id, progress=80)
                    _merge_payload(job_id, payload, asset_urls=asset_urls)
                else:
                    base_video_url = payload["base_video_url"]
                    asset_urls = payload["asset_urls"]
            else:
                need_heygen = not payload.get("base_video_url")
                need_assets = not payload.get("asset_urls")
                if need_heygen and need_assets:
                    with ThreadPoolExecutor(max_workers=2) as ex:
                        fut_heygen = ex.submit(
                            _run_heygen_and_concat,
                            job_id,
                            payload,
                            segment_audio_urls,
                            audio_url,
                            base_url,
                            request.avatar_ids,
                            config,
                            _step,
                        )
                        fut_assets = ex.submit(_asset_generate_via_job, base_url, asset_prompts, job_id, None)
                        base_video_url = fut_heygen.result()
                        raw_asset_urls = fut_assets.result()
                    asset_urls = [base_url + u if u.startswith("/") else u for u in (raw_asset_urls or []) if u]
                    update_job(job_id, progress=80)
                    _merge_payload(job_id, payload, asset_urls=asset_urls)
                elif need_heygen:
                    base_video_url = _run_heygen_and_concat(
                        job_id, payload, segment_audio_urls, audio_url, base_url, request.avatar_ids, config, _step
                    )
                    asset_urls = payload.get("asset_urls") or []
                elif need_assets:
                    base_video_url = payload["base_video_url"]
                    raw_asset_urls = _step(
                        "generating_assets",
                        75,
                        _asset_generate_via_job,
                        base_url,
                        asset_prompts,
                        job_id,
                        style_ref_url=None,
                    )
                    asset_urls = [base_url + u if u.startswith("/") else u for u in (raw_asset_urls or []) if u]
                    update_job(job_id, progress=80)
                    _merge_payload(job_id, payload, asset_urls=asset_urls)
                else:
                    base_video_url = payload["base_video_url"]
                    asset_urls = payload["asset_urls"]

        # STEP 9 — Event render. Idempotente: si el job ya tiene result_url, skip.
        job_now = get_job(job_id) or {}
        if job_now.get("result_url"):
            final_url = job_now["result_url"]
            logger.info("Skip rendering_final (result_url ya en job): %s", job_id)
        else:
            # Si hay Suno en curso, esperar URL de música de fondo antes de render.
            _suno_key = os.environ.get("SUNO_API_KEY", "").strip()
            if payload.get("suno_task_id") and not payload.get("suno_audio_url") and _suno_key:
                update_job(job_id, current_step="waiting_background_music", progress=82)
                suno_url = poll_background_music_url(_suno_key, payload["suno_task_id"])
                if suno_url:
                    _merge_payload(job_id, payload, suno_audio_url=suno_url)
            if filter_timeline_to_asset_count is not None:
                timeline = filter_timeline_to_asset_count(timeline, len(asset_urls))
            render_body = {
                "base_video_url": base_video_url,
                "audio_url": audio_url,
                "asset_urls": asset_urls,
                "timeline": timeline,
                "job_id": job_id,
            }
            if payload.get("suno_audio_url"):
                render_body["background_music_url"] = payload["suno_audio_url"]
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
                timeout_sec=EVENT_RENDER_POLL_TIMEOUT,
            )
            res = render_result or {}
            final_url = res.get("result_url")
            if not final_url:
                filename = res.get("filename") or (res.get("path") or "").split("/")[-1]
                if not filename:
                    raise RuntimeError("event_render result sin filename ni result_url")
                video_resp = requests.get(f"{base_url}/videos/{filename}", timeout=HTTP_TIMEOUT)
                video_resp.raise_for_status()
                video_bytes = video_resp.content
                if len(video_bytes) < 1000:
                    raise RuntimeError("Video final descargado vacio o invalido")
                final_url = upload_bytes(video_bytes, f"final/{job_id}/video.mp4", "video/mp4")
        update_job(job_id, progress=90)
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
    if not resp.ok:
        logger.error("Error en llamada HTTP url=%s status=%s body=%s", url, resp.status_code, resp.text)
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text}")
    return resp.json()


def _extract_and_upload_style_frame(video_url: str, job_id: str) -> str:
    """
    Extrae un frame del video en 00:00:01.000 con FFmpeg, sube a MinIO y devuelve la URL pública.
    Acepta cualquier URL de video (segmento HeyGen o concatenado). Ruta experimental para style transfer.
    """
    out_path = Path(tempfile.gettempdir()) / f"style_ref_{job_id}.jpg"
    try:
        # -ss antes de -i para seek rápido; -vframes 1 una sola imagen
        cmd = [
            "ffmpeg", "-y",
            "-ss", "1.0",
            "-i", video_url,
            "-vframes", "1",
            "-q:v", "2",
        ]
        proc = subprocess.run(cmd + [str(out_path)], capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"FFmpeg frame extraction failed: {proc.stderr or proc.stdout}")
        key = f"style_ref/{job_id}/frame.jpg"
        url = upload_file(str(out_path), key, content_type="image/jpeg")
        logger.info("Style frame uploaded: %s", url)
        return url
    finally:
        if out_path.exists():
            try:
                out_path.unlink()
            except Exception:
                pass


def _asset_generate_via_job(
    base_url: str, asset_prompts: list, job_id: str, style_ref_url: Optional[str] = None
) -> list:
    """POST /asset/generate, luego poll GET /asset/jobs/{job_id} hasta status=completed; devuelve asset_urls."""
    url = base_url.rstrip("/") + "/asset/generate"
    body = {"asset_prompts": asset_prompts, "job_id": job_id}
    if style_ref_url:
        body["style_ref_url"] = style_ref_url
    resp = requests.post(url, json=body, timeout=HTTP_TIMEOUT, headers={"Content-Type": "application/json"})
    if not resp.ok:
        logger.error("Error en llamada HTTP url=%s status=%s body=%s", url, resp.status_code, resp.text)
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text}")
    data = resp.json()
    asset_job_id = data.get("job_id")
    if not asset_job_id:
        raise RuntimeError("asset/generate no devolvio job_id")
    return _poll_job_until_done(
        base_url,
        f"/asset/jobs/{asset_job_id}",
        "asset_urls",
        "asset",
        result_key="asset_urls",
    )


def _poll_job_until_done(
    base_url: str,
    path: str,
    url_key: str,
    label: str,
    result_key: Optional[str] = None,
    timeout_sec: Optional[int] = None,
) -> Any:
    """Poll GET base_url+path hasta status completed; devuelve job[url_key] o job[result_key]."""
    url = base_url.rstrip("/") + path
    timeout = timeout_sec if timeout_sec is not None else POLL_TIMEOUT
    deadline = time.monotonic() + timeout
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
    raise TimeoutError(f"{label} job no completo en {timeout}s")
