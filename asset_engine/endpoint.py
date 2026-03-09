"""
Asset Engine: POST /asset/generate (async job), GET /asset/jobs/{job_id}.
Genera imagenes desde asset_prompts (Gemini), sube a MinIO. Job asíncrono para evitar timeouts.
"""

import logging
import os
import time
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException

from .models import GenerateAssetsRequest
from .gemini_client import generate_image, generate_image_with_style_transfer, get_solid_placeholder_png


router = APIRouter(prefix="/asset", tags=["Asset Engine"])
logger = logging.getLogger(__name__)

OUTPUT_DIR = Path(os.environ.get("ASSET_OUTPUT_DIR", "output"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Jobs de generación de assets (status, created_at, result=asset_urls, error)
jobs_store = {}

# Variables MinIO requeridas para /asset/generate
MINIO_REQUIRED = (
    "MINIO_ENDPOINT",
    "MINIO_ACCESS_KEY",
    "MINIO_SECRET_KEY",
    "MINIO_BUCKET",
    "MINIO_PUBLIC_BASE_URL",
)


def _check_openai_key():
    if not (os.environ.get("OPENAI_API_KEY") or "").strip():
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY no está configurado en el contenedor. Configure OPENAI_API_KEY.",
        )


def _check_minio_vars():
    missing = [n for n in MINIO_REQUIRED if not (os.environ.get(n) or "").strip()]
    if missing:
        raise HTTPException(
            status_code=500,
            detail=f"Variables MinIO no configuradas en el contenedor: {', '.join(sorted(missing))}. Configure MINIO_*.",
        )


def _generate_assets_sync(
    asset_prompts: list,
    storage_job_id: str,
    api_key: str,
    style_ref_url: Optional[str] = None,
) -> tuple:
    """
    Lógica interna: genera imágenes y sube a MinIO.
    Si style_ref_url y item.visual_concept existen, usa transferencia de estilo (Image-to-Image).
    Retorna (asset_urls, errors). No crashea: fallbacks con placeholder sólido si Gemini falla.
    """
    from orchestrator_engine.storage import upload_bytes

    prompts_received = [item.prompt for item in asset_prompts]
    logger.info(
        "generate_assets: count=%s style_ref_url=%s prompts=%s",
        len(prompts_received),
        bool(style_ref_url),
        prompts_received,
    )

    asset_urls = []
    errors = []

    for i, item in enumerate(asset_prompts):
        try:
            use_style = style_ref_url and getattr(item, "visual_concept", None)
            if use_style:
                png_bytes = generate_image_with_style_transfer(
                    visual_concept=item.visual_concept,
                    reference_image_url=style_ref_url,
                    fallback_prompt=item.prompt,
                    api_key=api_key,
                    job_id=storage_job_id,
                )
            else:
                png_bytes = generate_image(item.prompt, api_key=api_key, job_id=storage_job_id)
            if not png_bytes or len(png_bytes) < 50:
                png_bytes = get_solid_placeholder_png()
            logger.info("generate_assets: imagen generada index=%s size_bytes=%s", i, len(png_bytes))
            time.sleep(6)

            key = f"assets/{storage_job_id}/asset_{i}.png"
            url = upload_bytes(data=png_bytes, key=key, content_type="image/png")
            asset_urls.append(url)
        except Exception as e:
            logger.warning("generate_assets: error en index=%s: %s", i, e, exc_info=True)
            try:
                placeholder = get_solid_placeholder_png()
                key = f"assets/{storage_job_id}/asset_{i}.png"
                url = upload_bytes(data=placeholder, key=key, content_type="image/png")
                asset_urls.append(url)
            except Exception as e2:
                logger.warning("No se pudo subir placeholder para index=%s: %s", i, e2)
                asset_urls.append("")
            errors.append({"index": i, "prompt": (item.prompt or "")[:80], "error": str(e)})

    if not any(asset_urls):
        detail = "No se pudo generar ninguna imagen. Errores: " + str(errors)
        logger.error("generate_assets: %s", detail)
        raise RuntimeError(detail)

    return asset_urls, errors


def _run_asset_job_sync(job_id: str, request: GenerateAssetsRequest):
    """Ejecuta la generación en background y actualiza jobs_store."""
    try:
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            jobs_store[job_id].update(status="failed", error="GEMINI_API_KEY o GOOGLE_API_KEY no configurado")
            return
        storage_job_id = request.job_id or job_id
        asset_urls, errors = _generate_assets_sync(
            request.asset_prompts,
            storage_job_id,
            api_key,
            style_ref_url=getattr(request, "style_ref_url", None),
        )
        jobs_store[job_id].update(
            status="completed",
            asset_urls=asset_urls,
            errors=errors,
        )
        logger.info("Asset job %s completed with %s urls", job_id, len(asset_urls))
    except Exception as e:
        logger.exception("Asset job %s failed", job_id)
        jobs_store[job_id].update(status="failed", error=str(e))


@router.post("/generate")
def generate_assets(request: GenerateAssetsRequest):
    """
    Crea un job de generación de assets y lo ejecuta en background.
    Retorna job_id de inmediato. Consultar GET /asset/jobs/{job_id} para estado y asset_urls.
    """
    try:
        _check_openai_key()
        _check_minio_vars()

        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise HTTPException(
                status_code=500,
                detail="GEMINI_API_KEY o GOOGLE_API_KEY no configurado",
            )

        try:
            from orchestrator_engine.storage import upload_bytes  # noqa: F401
        except ImportError as e:
            logger.exception("MinIO upload no disponible (orchestrator_engine.storage)")
            raise HTTPException(
                status_code=503,
                detail="MinIO upload not available (orchestrator_engine.storage). Set MINIO_* env vars.",
            ) from e

        job_id = str(uuid.uuid4())
        jobs_store[job_id] = {
            "job_id": job_id,
            "status": "running",
            "created_at": datetime.utcnow().isoformat() + "Z",
            "asset_urls": None,
            "errors": None,
            "error": None,
        }

        thread = threading.Thread(target=_run_asset_job_sync, args=(job_id, request), daemon=True)
        thread.start()

        return {"job_id": job_id, "status": "running", "message": "Asset generation job started"}

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error en generate_assets")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/jobs/{job_id}")
def get_asset_job(job_id: str):
    """
    Estado del job de generación de assets.
    - status: running | completed | failed
    - asset_urls: presente si status=completed
    - error: presente si status=failed
    """
    if job_id not in jobs_store:
        raise HTTPException(status_code=404, detail="Job not found")

    job = jobs_store[job_id]
    out = {
        "job_id": job_id,
        "status": job.get("status", "running"),
        "created_at": job.get("created_at"),
    }
    if job.get("status") == "completed":
        out["asset_urls"] = job.get("asset_urls") or []
        out["errors"] = job.get("errors") or []
    elif job.get("status") == "failed":
        out["error"] = job.get("error") or "Unknown error"
    return out
