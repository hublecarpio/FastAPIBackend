"""
Renderer principal para Event Timeline Rendering.
Integrado con pipeline por URLs: descarga base_video_url, audio_url y asset_urls
a directorio temporal, ejecuta FFmpeg y guarda el resultado en output.
"""

import logging
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from .timeline_models import (
    RenderRequest,
    TimelineRequest,
    ImageOverlayEvent,
    SubtitleEvent,
    BlurEffectEvent,
    ColorFilterEvent,
)
from .ffmpeg_graph_builder import FFmpegGraphBuilder

logger = logging.getLogger(__name__)

# Timeout para FFmpeg (segundos). Override con EVENT_RENDER_FFMPEG_TIMEOUT (ej. 900 = 15 min).
FFMPEG_TIMEOUT = int(os.environ.get("EVENT_RENDER_FFMPEG_TIMEOUT", "1200"))

DOWNLOAD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}


def _download_file(url: str, dest_path: Path, timeout: int = 120) -> Path:
    """Descarga un archivo desde URL al path indicado. Retorna el path."""
    response = requests.get(url, headers=DOWNLOAD_HEADERS, timeout=timeout, stream=True)
    response.raise_for_status()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(dest_path, "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
    if dest_path.stat().st_size < 100:
        raise ValueError(f"Descarga demasiado pequeña para {url}")
    return dest_path


def _extension_from_url(url: str) -> str:
    """Extrae extensión desde URL (ej. .mp4, .png). Por defecto .bin."""
    path = url.split("?")[0]
    ext = os.path.splitext(path)[1].lower()
    return ext if ext else ".bin"


class EventRenderer:
    """Renderer principal para eventos timeline. Acepta URLs y descarga a temporal."""

    def __init__(self, output_dir: Path, temp_dir: Path):
        self.output_dir = output_dir
        self.temp_dir = temp_dir
        self.output_dir.mkdir(exist_ok=True)
        self.temp_dir.mkdir(exist_ok=True)

    def render_timeline(self, request: RenderRequest) -> Dict[str, Any]:
        """
        Descarga base_video_url, audio_url y asset_urls a temporal, resuelve timeline
        (asset_index -> paths locales) y ejecuta FFmpeg. Resultado en output_dir.
        """
        session_id = str(uuid.uuid4())
        session_dir = self.temp_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        temp_files: List[str] = []

        try:
            # 1) Descargar video base
            base_ext = _extension_from_url(str(request.base_video_url))
            if base_ext not in (".mp4", ".mov", ".mkv", ".webm"):
                base_ext = ".mp4"
            base_video_path = session_dir / f"base_video{base_ext}"
            _download_file(str(request.base_video_url), base_video_path)

            # 2) Descargar audio opcional
            audio_path: Optional[Path] = None
            if request.audio_url:
                audio_ext = _extension_from_url(str(request.audio_url))
                if audio_ext not in (".mp3", ".m4a", ".wav", ".aac", ".ogg"):
                    audio_ext = ".mp3"
                audio_path = session_dir / f"audio{audio_ext}"
                _download_file(str(request.audio_url), audio_path, timeout=60)

            # 2b) Descargar música de fondo opcional (Suno; se mezcla al 7% con la voz)
            background_audio_path: Optional[Path] = None
            if request.background_music_url:
                bg_ext = _extension_from_url(str(request.background_music_url))
                if bg_ext not in (".mp3", ".m4a", ".wav", ".aac", ".ogg"):
                    bg_ext = ".mp3"
                background_audio_path = session_dir / f"background_music{bg_ext}"
                _download_file(str(request.background_music_url), background_audio_path, timeout=60)

            # 3) Descargar assets (imágenes para overlays)
            asset_urls = request.asset_urls or []
            asset_paths: List[Path] = []
            for i, url in enumerate(asset_urls):
                ext = _extension_from_url(str(url))
                if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"):
                    ext = ".png"
                path = session_dir / f"asset_{i}{ext}"
                _download_file(str(url), path, timeout=30)
                asset_paths.append(path)

            # 4) Resolver timeline: eventos con asset_index -> asset_path local
            resolved_events = []
            for event in request.timeline.events:
                if isinstance(event, ImageOverlayEvent) and event.asset_index is not None:
                    if event.asset_index >= len(asset_paths):
                        logger.warning(
                            "Saltando overlay asset_index %s: no existe asset_url (asset_urls tiene %s elementos)",
                            event.asset_index,
                            len(asset_paths),
                        )
                        continue
                    d = getattr(event, "model_dump", event.dict)()
                    d["asset_path"] = str(asset_paths[event.asset_index])
                    d["asset_index"] = None
                    resolved_events.append(ImageOverlayEvent(**d))
                else:
                    resolved_events.append(event)

            resolved_timeline = TimelineRequest(
                duration=request.timeline.duration,
                events=resolved_events,
            )

            # 5) Nombre de salida y path
            if request.output_name:
                output_filename = f"{request.output_name}.mp4"
            else:
                output_filename = f"event_render_{session_id[:8]}.mp4"
            output_path = self.output_dir / output_filename

            # 6) Construir y ejecutar FFmpeg
            builder = FFmpegGraphBuilder(
                base_video_path=str(base_video_path),
                audio_path=str(audio_path) if audio_path else None,
                background_audio_path=str(background_audio_path) if background_audio_path else None,
            )
            ffmpeg_args, ass_temp_files = builder.build_ffmpeg_command(
                timeline=resolved_timeline,
                output_path=str(output_path),
            )
            temp_files.extend(ass_temp_files)

            result = self._run_ffmpeg(ffmpeg_args, session_dir)

            if result["success"]:
                if not output_path.exists():
                    raise ValueError("FFmpeg ejecutó pero no creó archivo de output")
                duration = self._get_video_duration(output_path)
                return {
                    "status": "success",
                    "path": str(output_path),
                    "filename": output_filename,
                    "duration": duration,
                    "session_id": session_id,
                    "download_url": f"/videos/{output_filename}",
                }
            else:
                raise RuntimeError(f"FFmpeg failed: {result['error']}")

        except Exception as e:
            self._cleanup_session(session_dir)
            raise e
        finally:
            for temp_file in temp_files:
                try:
                    if Path(temp_file).exists():
                        Path(temp_file).unlink()
                except Exception:
                    pass
    
    def _run_ffmpeg(self, args: list, session_dir: Path) -> Dict[str, Any]:
        """Ejecuta FFmpeg y captura resultados"""
        try:
            # Guardar comando para debugging
            cmd_file = session_dir / "ffmpeg_command.txt"
            with open(cmd_file, 'w') as f:
                f.write(" ".join(args))
            
            # Ejecutar FFmpeg
            process = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
            )
            
            # Guardar logs
            stdout_file = session_dir / "ffmpeg_stdout.txt"
            stderr_file = session_dir / "ffmpeg_stderr.txt"
            
            with open(stdout_file, 'w') as f:
                f.write(process.stdout)
            with open(stderr_file, 'w') as f:
                f.write(process.stderr)
            
            if process.returncode == 0:
                return {
                    "success": True,
                    "stdout": process.stdout,
                    "stderr": process.stderr,
                    "returncode": process.returncode
                }
            else:
                # Extraer líneas de error reales: ignorar versión/config de FFmpeg, quedarse con Error/Invalid/etc.
                stderr = process.stderr or ""
                lines = stderr.split("\n")
                error_lines = [
                    ln for ln in lines
                    if ln.strip()
                    and "libav" not in ln
                    and "  lib" not in ln
                    and "enable-" not in ln
                    and "configuration:" not in ln.lower()
                    and "Copyright" not in ln
                ]
                err_msg = "\n".join(error_lines[-12:]) if error_lines else (stderr[-800:] if len(stderr) > 800 else stderr)
                err_msg = (err_msg or "Unknown FFmpeg error").strip()
                return {
                    "success": False,
                    "error": err_msg,
                    "stdout": process.stdout,
                    "stderr": process.stderr,
                    "returncode": process.returncode
                }
                
        except subprocess.TimeoutExpired:
            mins = FFMPEG_TIMEOUT // 60
            return {
                "success": False,
                "error": f"FFmpeg timeout ({mins} minutos excedidos)"
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e)
            }
    
    def _get_video_duration(self, video_path: Path) -> float:
        """Obtiene duración de video usando FFprobe"""
        try:
            cmd = [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path)
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                return float(result.stdout.strip())
            else:
                return 0.0
        except:
            return 0.0
    
    def _cleanup_session(self, session_dir: Path):
        """Limpia archivos temporales de sesión"""
        try:
            if session_dir.exists():
                shutil.rmtree(session_dir)
        except:
            pass
    
    def validate_timeline(
        self,
        timeline: TimelineRequest,
        asset_urls_count: int = 0,
    ) -> Dict[str, Any]:
        """Valida timeline sin renderizar. asset_urls_count: número de asset_urls cuando se usa asset_index."""
        errors = []
        warnings = []

        for i, event in enumerate(timeline.events):
            if event.end > timeline.duration:
                errors.append(
                    f"Evento {i} termina en {event.end}s pero duración total es {timeline.duration}s"
                )

            if isinstance(event, ImageOverlayEvent):
                if event.asset_index is not None:
                    if event.asset_index >= asset_urls_count:
                        errors.append(
                            f"Evento {i}: asset_index {event.asset_index} fuera de rango "
                            f"(asset_urls tiene {asset_urls_count} elementos)"
                        )
                elif event.asset_path:
                    if not Path(event.asset_path).exists():
                        errors.append(f"Evento {i}: Asset no encontrado: {event.asset_path}")

        events_by_time = [
            (event.start, event.end, i, event.type)
            for i, event in enumerate(timeline.events)
        ]
        events_by_time.sort()

        for j in range(1, len(events_by_time)):
            prev_start, prev_end, prev_idx, prev_type = events_by_time[j - 1]
            curr_start, curr_end, curr_idx, curr_type = events_by_time[j]
            if curr_start < prev_end:
                overlap = prev_end - curr_start
                warnings.append(
                    f"Eventos {prev_idx}({prev_type}) y {curr_idx}({curr_type}) "
                    f"se superponen {overlap:.2f}s"
                )

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "event_count": len(timeline.events),
            "duration": timeline.duration,
        }


# Helper function para integración con el sistema existente
def create_renderer_from_existing_dirs() -> EventRenderer:
    """
    Crea un EventRenderer usando los directorios del sistema existente
    Mantiene compatibilidad con OUTPUT_DIR y TEMP_DIR existentes
    """
    from pathlib import Path
    
    # Usar mismos directorios que el sistema actual
    output_dir = Path("output")
    temp_dir = Path("temp") / "event_render"
    
    return EventRenderer(output_dir=output_dir, temp_dir=temp_dir)