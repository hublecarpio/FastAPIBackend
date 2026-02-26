"""
Renderer principal para Event Timeline Rendering
Ejecuta FFmpeg con filter_complex generado dinámicamente.
"""

import subprocess
import tempfile
import shutil
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
import uuid
import json

from .timeline_models import RenderRequest, TimelineRequest
from .ffmpeg_graph_builder import FFmpegGraphBuilder


class EventRenderer:
    """Renderer principal para eventos timeline"""
    
    def __init__(self, output_dir: Path, temp_dir: Path):
        self.output_dir = output_dir
        self.temp_dir = temp_dir
        self.output_dir.mkdir(exist_ok=True)
        self.temp_dir.mkdir(exist_ok=True)
    
    def render_timeline(self, request: RenderRequest) -> Dict[str, Any]:
        """
        Renderiza un video basado en timeline de eventos
        Retorna diccionario con resultados
        """
        # Crear sesión temporal única
        session_id = str(uuid.uuid4())
        session_dir = self.temp_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        
        try:
            # Validar paths
            base_video_path = Path(request.base_video_path)
            if not base_video_path.exists():
                raise ValueError(f"Video base no encontrado: {base_video_path}")
            
            audio_path = Path(request.audio_path) if request.audio_path else None
            if audio_path and not audio_path.exists():
                raise ValueError(f"Audio no encontrado: {audio_path}")
            
            # Generar nombre de output
            if request.output_name:
                output_filename = f"{request.output_name}.mp4"
            else:
                output_filename = f"event_render_{session_id[:8]}.mp4"
            
            output_path = self.output_dir / output_filename
            
            # Construir grafo FFmpeg
            builder = FFmpegGraphBuilder(
                base_video_path=str(base_video_path),
                audio_path=str(audio_path) if audio_path else None
            )
            
            # Generar comando FFmpeg
            ffmpeg_args, temp_files = builder.build_ffmpeg_command(
                timeline=request.timeline,
                output_path=str(output_path)
            )
            
            # Ejecutar FFmpeg
            result = self._run_ffmpeg(ffmpeg_args, session_dir)
            
            if result["success"]:
                # Verificar que el output fue creado
                if not output_path.exists():
                    raise ValueError("FFmpeg ejecutó pero no creó archivo de output")
                
                # Calcular duración real
                duration = self._get_video_duration(output_path)
                
                return {
                    "status": "success",
                    "path": str(output_path),
                    "filename": output_filename,
                    "duration": duration,
                    "session_id": session_id,
                    "ffmpeg_command": " ".join(ffmpeg_args),
                    "temp_files_count": len(temp_files)
                }
            else:
                raise RuntimeError(f"FFmpeg failed: {result['error']}")
                
        except Exception as e:
            # Limpiar en caso de error
            self._cleanup_session(session_dir)
            raise e
        finally:
            # Limpiar archivos temporales ASS
            for temp_file in temp_files:
                try:
                    if Path(temp_file).exists():
                        Path(temp_file).unlink()
                except:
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
                timeout=300  # 5 minutos timeout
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
                return {
                    "success": False,
                    "error": process.stderr[:500],
                    "stdout": process.stdout,
                    "stderr": process.stderr,
                    "returncode": process.returncode
                }
                
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "error": "FFmpeg timeout (5 minutos excedidos)"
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
    
    def validate_timeline(self, timeline: TimelineRequest) -> Dict[str, Any]:
        """Valida timeline sin renderizar"""
        errors = []
        warnings = []
        
        # Validar duración consistente
        for i, event in enumerate(timeline.events):
            if event.end > timeline.duration:
                errors.append(f"Evento {i} termina en {event.end}s pero duración total es {timeline.duration}s")
            
            # Validar overlays de imagen
            if hasattr(event, 'asset_path'):
                asset_path = Path(getattr(event, 'asset_path'))
                if not asset_path.exists():
                    errors.append(f"Evento {i}: Asset no encontrado: {asset_path}")
        
        # Validar superposiciones de tiempo (warning, no error)
        events_by_time = []
        for i, event in enumerate(timeline.events):
            events_by_time.append((event.start, event.end, i, event.type))
        
        events_by_time.sort()
        
        for j in range(1, len(events_by_time)):
            prev_start, prev_end, prev_idx, prev_type = events_by_time[j-1]
            curr_start, curr_end, curr_idx, curr_type = events_by_time[j]
            
            if curr_start < prev_end:
                overlap = prev_end - curr_start
                warnings.append(
                    f"Eventos {prev_idx}({prev_type}) y {curr_idx}({curr_type}) "
                    f"se superponen {overlap:.2f}s ({prev_start}-{prev_end} vs {curr_start}-{curr_end})"
                )
        
        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "event_count": len(timeline.events),
            "duration": timeline.duration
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