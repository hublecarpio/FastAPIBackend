"""
Endpoints del Orchestrator: POST /orchestrate/render y GET /orchestrate/status/{job_id}.
"""

import threading

from fastapi import APIRouter, HTTPException

from .job_manager import create_job, get_job
from .models import JobStatusResponse, OrchestrateRenderRequest, OrchestrateRenderResponse
from .workflow_runner import run_workflow


router = APIRouter(prefix="/orchestrate", tags=["orchestrator"])


@router.post("/render", response_model=OrchestrateRenderResponse)
def render(request: OrchestrateRenderRequest):
    """
    Crea un job de orquestacion y lanza el pipeline en background.
    Devuelve job_id y status RUNNING; consultar GET /orchestrate/status/{job_id} para progreso.
    """
    try:
        payload = {"script": request.script[:200], "avatar_ids": request.avatar_ids, "style": request.style}
        job_id = create_job(payload=payload)
        thread = threading.Thread(target=run_workflow, args=(job_id, request), daemon=True)
        thread.start()
        return OrchestrateRenderResponse(job_id=job_id, status="RUNNING")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status/{job_id}", response_model=JobStatusResponse)
def status(job_id: str):
    """Devuelve el estado completo del job desde job_manager."""
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobStatusResponse(
        job_id=job.get("job_id", job_id),
        status=job.get("status", "PENDING"),
        current_step=job.get("current_step"),
        progress=job.get("progress"),
        result_url=job.get("result_url"),
        error=job.get("error"),
    )
