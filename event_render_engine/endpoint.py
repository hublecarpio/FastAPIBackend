"""
Nuevo endpoint para Event Timeline Rendering
Diseñado para ser importado e integrado en el app/main.py existente
sin modificar código actual.
"""

from fastapi import APIRouter, HTTPException
from pathlib import Path
import uuid
import threading

from .timeline_models import RenderRequest
from .event_renderer import create_renderer_from_existing_dirs

# Crear router separado
router = APIRouter(prefix="/event_render", tags=["Event Timeline Rendering"])

# Almacenamiento de trabajos (similar al sistema existente)
jobs_store = {}


@router.post("/render_event_video/")
async def render_event_video(request: RenderRequest):
    """
    Motor de composición dinámica integrado con el pipeline por URLs.

    - **base_video_url**: URL del video base (se descarga a temporal)
    - **audio_url**: URL opcional del audio (reemplaza el audio del video)
    - **asset_urls**: Lista de URLs de imágenes para overlays (se referencian por asset_index en eventos)
    - **timeline**: Duración y eventos (subtitle, image_overlay con asset_index, blur_effect, color_filter)
    - **output_name**: Nombre opcional del archivo de salida (sin extensión)

    Los archivos se descargan automáticamente; el resultado se guarda en /app/output y se sirve en /videos/{filename}.
    Retorna job_id para consultar estado (GET /event_render/jobs/{job_id}).
    """
    try:
        job_id = str(uuid.uuid4())
        renderer = create_renderer_from_existing_dirs()
        asset_urls_count = len(request.asset_urls or [])
        validation = renderer.validate_timeline(request.timeline, asset_urls_count=asset_urls_count)
        
        if not validation["valid"]:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Timeline validation failed",
                    "errors": validation["errors"],
                    "warnings": validation["warnings"]
                }
            )
        
        # Inicializar job en almacenamiento
        jobs_store[job_id] = {
            "status": "processing",
            "request": getattr(request, "model_dump", request.dict)(),
            "validation": validation,
            "result": None,
            "error": None
        }
        
        # Ejecutar en thread para no bloquear el event loop (igual que concat_videos)
        thread = threading.Thread(
            target=_run_render_job_sync,
            args=(job_id, request, renderer),
        )
        thread.start()
        
        return {
            "job_id": job_id,
            "status": "processing",
            "message": "Render job started",
            "validation_warnings": validation["warnings"]
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error starting render job: {str(e)}"
        )


@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    """
    Obtiene estado de un trabajo de renderizado
    
    Estados posibles:
    - processing: En progreso
    - completed: Completado exitosamente
    - failed: Falló con error
    """
    if job_id not in jobs_store:
        raise HTTPException(status_code=404, detail="Job not found")
    
    job = jobs_store[job_id]
    
    if job["status"] == "completed":
        return {
            "job_id": job_id,
            "status": "completed",
            "result": job["result"]
        }
    elif job["status"] == "failed":
        return {
            "job_id": job_id,
            "status": "failed",
            "error": job["error"]
        }
    else:
        return {
            "job_id": job_id,
            "status": "processing",
            "message": "Render in progress"
        }


@router.get("/example_timeline/")
async def get_example_timeline():
    """
    Ejemplo de request con URLs (base_video_url, audio_url, asset_urls) y timeline con asset_index.
    """
    example_request = {
        "base_video_url": "https://example.com/video.mp4",
        "audio_url": "https://example.com/audio.mp3",
        "asset_urls": [
            "https://example.com/logo.png",
            "https://example.com/badge.png",
        ],
        "output_name": "mi_video",
        "timeline": {
            "duration": 12.0,
            "events": [
                {
                    "type": "subtitle",
                    "start": 3.2,
                    "end": 3.9,
                    "text": "dinero",
                    "style": "highlight",
                    "x": "center",
                    "y": 800,
                    "font_size": 60,
                    "font_color": "#FFFF00",
                    "background_color": "#000000",
                    "background_opacity": 0.7,
                },
                {
                    "type": "image_overlay",
                    "asset_index": 0,
                    "start": 3.3,
                    "end": 4.5,
                    "x": "center",
                    "y": 800,
                    "width": 200,
                    "height": 200,
                    "opacity": 1.0,
                    "animation": "pop",
                    "scale_factor": 1.5,
                },
                {
                    "type": "blur_effect",
                    "start": 3.2,
                    "end": 3.8,
                    "intensity": 8,
                    "region": "full",
                },
                {
                    "type": "color_filter",
                    "start": 5.0,
                    "end": 7.0,
                    "filter_type": "sepia",
                    "intensity": 0.8,
                },
            ],
        },
    }
    return {
        "example": example_request,
        "description": "Request con URLs. asset_index 0 = primer elemento de asset_urls, 1 = segundo, etc.",
        "usage": "POST /event_render/render_event_video/",
    }


@router.get("/capabilities/")
async def get_capabilities():
    """
    Retorna capacidades soportadas por el engine de renderizado
    """
    return {
        "supported_event_types": [
            {
                "type": "subtitle",
                "description": "Subtítulos con timing y estilos ASS",
                "capabilities": [
                    "Timing absoluto (start, end)",
                    "Posicionamiento XY",
                    "Estilos (normal, highlight, emphasis)",
                    "Colores personalizados",
                    "Fondos semitransparentes"
                ]
            },
            {
                "type": "image_overlay",
                "description": "Overlay de imágenes con animaciones",
                "capabilities": [
                    "Timing absoluto",
                    "Posicionamiento (left, center, right, top, bottom, custom)",
                    "Escalado automático",
                    "Animaciones (pop, fade, slide_in)",
                    "Opacidad controlada",
                    "enable=between(t) para aparición/desaparición"
                ]
            },
            {
                "type": "blur_effect",
                "description": "Efectos blur temporales",
                "capabilities": [
                    "Blur completo o regional",
                    "Intensidad controlable (0.1-20)",
                    "Regiones (full, top, bottom, left, right, circular)",
                    "Timing preciso"
                ]
            },
            {
                "type": "color_filter",
                "description": "Filtros de color temporales",
                "capabilities": [
                    "Sepia, escala de grises, vintage, invert",
                    "Intensidad controlable",
                    "Transiciones suaves"
                ]
            }
        ],
        "technical_capabilities": [
            "Pipeline por URLs: base_video_url, audio_url, asset_urls (descarga automática)",
            "FFmpeg filter_complex dinámico",
            "Timeline por tiempo absoluto",
            "Múltiples eventos simultáneos",
            "Overlap controlado de eventos",
            "Resultado en /app/output, servido en /videos/{filename}",
        ]
    }


def _run_render_job_sync(job_id: str, request: RenderRequest, renderer):
    """Ejecuta render_timeline (bloqueante) en un thread. Si request.job_id, sube resultado a MinIO."""
    try:
        result = renderer.render_timeline(request)
        storage_job_id = getattr(request, "job_id", None) or job_id
        if storage_job_id and result.get("path"):
            try:
                from pathlib import Path
                from orchestrator_engine.storage import upload_bytes
                output_path = Path(result["path"])
                if output_path.exists():
                    video_bytes = output_path.read_bytes()
                    result_url = upload_bytes(
                        data=video_bytes,
                        key=f"final/{storage_job_id}/video.mp4",
                        content_type="video/mp4",
                    )
                    result = dict(result)
                    result["result_url"] = result_url
            except Exception as e:
                jobs_store[job_id].update({
                    "status": "failed",
                    "result": None,
                    "error": f"MinIO upload failed: {e}",
                })
                return
        jobs_store[job_id].update({
            "status": "completed",
            "result": result,
            "error": None,
        })
    except Exception as e:
        jobs_store[job_id].update({
            "status": "failed",
            "result": None,
            "error": str(e),
        })


# Función para integrar con app existente
def integrate_with_existing_app(app):
    """
    Integra los endpoints de event render con la app FastAPI existente
    Sin modificar el código original del app
    """
    app.include_router(router)
    return app