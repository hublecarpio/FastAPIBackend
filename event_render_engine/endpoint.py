"""
Nuevo endpoint para Event Timeline Rendering
Diseñado para ser importado e integrado en el app/main.py existente
sin modificar código actual.
"""

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pathlib import Path
import uuid
import json

from .timeline_models import RenderRequest
from .event_renderer import create_renderer_from_existing_dirs

# Crear router separado
router = APIRouter(prefix="/event_render", tags=["Event Timeline Rendering"])

# Almacenamiento de trabajos (similar al sistema existente)
jobs_store = {}


@router.post("/render_event_video/")
async def render_event_video(
    request: RenderRequest,
    background_tasks: BackgroundTasks
):
    """
    Renderiza un video basado en timeline de eventos usando FFmpeg filter_complex
    
    - **base_video_path**: Ruta al video base (debe existir en el sistema de archivos)
    - **audio_path**: Ruta opcional al audio (reemplaza audio original)
    - **timeline**: JSON con eventos y duración total
    - **output_name**: Nombre opcional para el archivo de salida
    
    Retorna job_id para monitoreo asíncrono
    """
    try:
        # Crear job ID (mismo patrón que sistema existente)
        job_id = str(uuid.uuid4())
        
        # Validar timeline
        renderer = create_renderer_from_existing_dirs()
        validation = renderer.validate_timeline(request.timeline)
        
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
            "request": request.dict(),
            "validation": validation,
            "result": None,
            "error": None
        }
        
        # Ejecutar en background (mismo patrón que sistema existente)
        background_tasks.add_task(
            _process_render_job,
            job_id,
            request,
            renderer
        )
        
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
    Retorna un ejemplo de timeline JSON para testing
    """
    example = {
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
                "background_opacity": 0.7
            },
            {
                "type": "image_overlay",
                "asset_path": "/path/to/asset.png",
                "start": 3.3,
                "end": 4.5,
                "x": "center",
                "y": 800,
                "width": 200,
                "height": 200,
                "opacity": 1.0,
                "animation": "pop",
                "scale_factor": 1.5
            },
            {
                "type": "blur_effect",
                "start": 3.2,
                "end": 3.8,
                "intensity": 8,
                "region": "full"
            },
            {
                "type": "color_filter",
                "start": 5.0,
                "end": 7.0,
                "filter_type": "sepia",
                "intensity": 0.8
            }
        ]
    }
    
    return {
        "example": example,
        "description": "Ejemplo de timeline con múltiples eventos",
        "usage": "Usar en POST /event_render/render_event_video/"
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
            "FFmpeg filter_complex dinámico",
            "Timeline por tiempo absoluto",
            "Múltiples eventos simultáneos",
            "Overlap controlado de eventos",
            "Compatibilidad con sistema de archivos existente"
        ]
    }


# Función de background processing
async def _process_render_job(job_id: str, request: RenderRequest, renderer):
    """Procesa trabajo de renderizado en background"""
    try:
        # Ejecutar renderizado
        result = renderer.render_timeline(request)
        
        # Actualizar job
        jobs_store[job_id].update({
            "status": "completed",
            "result": result,
            "error": None
        })
        
    except Exception as e:
        # Marcar como fallado
        jobs_store[job_id].update({
            "status": "failed",
            "result": None,
            "error": str(e)
        })


# Función para integrar con app existente
def integrate_with_existing_app(app):
    """
    Integra los endpoints de event render con la app FastAPI existente
    Sin modificar el código original del app
    """
    app.include_router(router)
    return app