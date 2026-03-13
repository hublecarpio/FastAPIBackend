"""
Endpoints del Orchestrator: POST /orchestrate/render, GET /orchestrate/status/{job_id},
POST /orchestrate/resume/{job_id}, POST /orchestrate/restart/{job_id}.
"""

import threading

from fastapi import APIRouter, HTTPException

from .job_manager import JobStatus, create_job, get_job, update_job
from .models import JobStatusResponse, OrchestrateRenderRequest, OrchestrateRenderResponse, StyledWord, SubtitleStyleRequest
from .workflow_runner import run_workflow


router = APIRouter(prefix="/orchestrate", tags=["orchestrator"])


@router.post("/render", response_model=OrchestrateRenderResponse)
def render(request: OrchestrateRenderRequest):
    """
    Crea un job de orquestacion y lanza el pipeline en background.
    Devuelve job_id y status RUNNING; consultar GET /orchestrate/status/{job_id} para progreso.
    """
    try:
        payload = {
            "script": request.script,
            "avatar_ids": request.avatar_ids,
            "style": request.style,
            "subtitle_style": request.subtitle_style.model_dump() if request.subtitle_style else None,
            "styled_words": [w.model_dump() for w in request.styled_words] if request.styled_words else None,
            "script_marked": request.script_marked,
        }
        job_id = create_job(payload=payload)
        thread = threading.Thread(target=run_workflow, args=(job_id, request), kwargs={"resume": False}, daemon=True)
        thread.start()
        return OrchestrateRenderResponse(job_id=job_id, status="RUNNING")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status/{job_id}", response_model=JobStatusResponse)
def status(job_id: str):
    """Devuelve el estado completo del job: current_step, progress y payload_json con todas las URLs generadas."""
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    payload = job.get("payload_json") or job.get("payload") or {}
    return JobStatusResponse(
        job_id=job.get("job_id", job_id),
        status=job.get("status", "PENDING"),
        current_step=job.get("current_step"),
        progress=job.get("progress"),
        result_url=job.get("result_url"),
        error=job.get("error"),
        payload_json=payload,
    )


@router.post("/resume/{job_id}")
def resume_job(job_id: str):
    """
    Reanuda un job desde el último paso pendiente.
    Lee el job desde DB, reconstruye el request desde payload y llama run_workflow con resume=True.
    """
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") == JobStatus.COMPLETED.value:
        raise HTTPException(status_code=400, detail="Job already completed")
    payload = job.get("payload_json") or job.get("payload") or {}
    script = payload.get("script")
    avatar_ids = payload.get("avatar_ids")
    if not script or not avatar_ids:
        raise HTTPException(status_code=400, detail="Job payload missing script or avatar_ids, cannot resume")
    subtitle_style = SubtitleStyleRequest(**payload["subtitle_style"]) if payload.get("subtitle_style") else None
    styled_words = [StyledWord(**w) for w in payload["styled_words"]] if payload.get("styled_words") else None
    request = OrchestrateRenderRequest(
        script=script,
        avatar_ids=avatar_ids,
        style=payload.get("style"),
        subtitle_style=subtitle_style,
        styled_words=styled_words,
        script_marked=payload.get("script_marked"),
    )
    update_job(job_id, status=JobStatus.RUNNING, error=None)
    thread = threading.Thread(target=run_workflow, args=(job_id, request), kwargs={"resume": True}, daemon=True)
    thread.start()
    return {"job_id": job_id, "status": "RUNNING", "message": "Resume started"}


@router.post("/restart/{job_id}")
def restart_job(job_id: str):
    """
    Reinicia un job existente (RUNNING o FAILED) desde el último paso completado.
    No crea nuevo job; reutiliza job_id y payload_json. Lanza run_workflow(job_id, request, resume=True).
    """
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") == JobStatus.COMPLETED.value:
        raise HTTPException(status_code=400, detail="Job already completed")
    if job.get("status") not in (JobStatus.RUNNING.value, JobStatus.FAILED.value):
        raise HTTPException(status_code=400, detail="Can only restart RUNNING or FAILED jobs")
    payload = job.get("payload_json") or job.get("payload") or {}
    script = payload.get("script")
    avatar_ids = payload.get("avatar_ids")
    if not script or not avatar_ids:
        raise HTTPException(status_code=400, detail="Job payload missing script or avatar_ids, cannot restart")
    subtitle_style = SubtitleStyleRequest(**payload["subtitle_style"]) if payload.get("subtitle_style") else None
    styled_words = [StyledWord(**w) for w in payload["styled_words"]] if payload.get("styled_words") else None
    request = OrchestrateRenderRequest(
        script=script,
        avatar_ids=avatar_ids,
        style=payload.get("style"),
        subtitle_style=subtitle_style,
        styled_words=styled_words,
        script_marked=payload.get("script_marked"),
    )
    update_job(job_id, status=JobStatus.RUNNING, clear_error=True)
    thread = threading.Thread(target=run_workflow, args=(job_id, request), kwargs={"resume": True}, daemon=True)
    thread.start()
    return {"job_id": job_id, "status": "RUNNING", "message": "Restart started"}


@router.post("/rerender/{job_id}")
def rerender_job(job_id: str):
    """
    Itera el diseño sin gastar créditos HeyGen. Busca el job (permite COMPLETED).
    Limpia result_url, error, asset_urls, timeline y asset_prompts.
    Mantiene audio_url, heygen_video_urls y base_video_url.
    Fuerza reinicio desde generating_timeline (planner → assets → render).
    """
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    payload = dict(job.get("payload_json") or job.get("payload") or {})
    script = payload.get("script")
    avatar_ids = payload.get("avatar_ids")
    if not script or not avatar_ids:
        raise HTTPException(status_code=400, detail="Job payload missing script or avatar_ids, cannot rerender")
    # Limpiar para forzar nuevo timeline y assets; mantener audio y video base
    payload.pop("result_url", None)
    payload.pop("error", None)
    payload.pop("asset_urls", None)
    payload.pop("timeline", None)
    payload.pop("asset_prompts", None)
    update_job(
        job_id,
        payload_json=payload,
        clear_result_url=True,
        clear_error=True,
        status=JobStatus.RUNNING,
        current_step="generating_timeline",
        progress=70,
    )
    subtitle_style = SubtitleStyleRequest(**payload["subtitle_style"]) if payload.get("subtitle_style") else None
    styled_words = [StyledWord(**w) for w in payload["styled_words"]] if payload.get("styled_words") else None
    request = OrchestrateRenderRequest(
        script=script,
        avatar_ids=avatar_ids,
        style=payload.get("style"),
        subtitle_style=subtitle_style,
        styled_words=styled_words,
        script_marked=payload.get("script_marked"),
    )
    thread = threading.Thread(target=run_workflow, args=(job_id, request), kwargs={"resume": True}, daemon=True)
    thread.start()
    return {"job_id": job_id, "status": "RUNNING", "message": "Rerender started from generating_timeline (keeps audio_url, heygen_video_urls, base_video_url)"}


@router.post("/rerender_styled/{job_id}")
def rerender_styled_job(job_id: str):
    """
    Ruta experimental: mismo flujo que rerender pero con transferencia de estilo (frame maestro + visual_concept).
    Limpia result_url, error, asset_urls, timeline y asset_prompts.
    Lanza run_workflow(job_id, request, resume=True, use_style_transfer=True).
    """
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    payload = dict(job.get("payload_json") or job.get("payload") or {})
    script = payload.get("script")
    avatar_ids = payload.get("avatar_ids")
    if not script or not avatar_ids:
        raise HTTPException(status_code=400, detail="Job payload missing script or avatar_ids, cannot rerender")
    payload.pop("result_url", None)
    payload.pop("error", None)
    payload.pop("asset_urls", None)
    payload.pop("timeline", None)
    payload.pop("asset_prompts", None)
    update_job(
        job_id,
        payload_json=payload,
        clear_result_url=True,
        clear_error=True,
        status=JobStatus.RUNNING,
        current_step="generating_timeline",
        progress=70,
    )
    subtitle_style = SubtitleStyleRequest(**payload["subtitle_style"]) if payload.get("subtitle_style") else None
    styled_words = [StyledWord(**w) for w in payload["styled_words"]] if payload.get("styled_words") else None
    request = OrchestrateRenderRequest(
        script=script,
        avatar_ids=avatar_ids,
        style=payload.get("style"),
        subtitle_style=subtitle_style,
        styled_words=styled_words,
        script_marked=payload.get("script_marked"),
    )
    thread = threading.Thread(
        target=run_workflow,
        args=(job_id, request),
        kwargs={"resume": True, "use_style_transfer": True},
        daemon=True,
    )
    thread.start()
    return {
        "job_id": job_id,
        "status": "RUNNING",
        "message": "Rerender styled started (use_style_transfer=True, frame maestro + visual_concept)",
    }
