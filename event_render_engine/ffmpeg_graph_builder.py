"""
Constructor dinámico de filter_complex para FFmpeg
Genera grafos complejos basados en timeline de eventos.
"""

import re
from typing import List, Dict, Tuple, Optional
from pathlib import Path
from .timeline_models import (
    SubtitleEvent, ImageOverlayEvent, BlurEffectEvent, 
    ColorFilterEvent, TimelineRequest
)


class FFmpegGraphBuilder:
    """Construye comandos filter_complex para FFmpeg basados en timeline"""
    
    def __init__(self, base_video_path: str, audio_path: Optional[str] = None):
        self.base_video_path = base_video_path
        self.audio_path = audio_path
        self.video_streams = []  # Lista de streams de video procesados
        self.audio_streams = []  # Lista de streams de audio
        self.filter_chains = []  # Cadenas de filtros
        self.input_count = 0     # Contador de inputs
        self.stream_count = 0    # Contador de streams
        
    def _add_input(self, file_path: str, is_video: bool = True) -> str:
        """Agrega un input y retorna su referencia"""
        self.input_count += 1
        stream_type = "v" if is_video else "a"
        return f"[{self.input_count - 1}:{stream_type}]"
    
    def _create_stream_ref(self, prefix: str = "stream") -> str:
        """Crea una referencia única para un stream"""
        self.stream_count += 1
        return f"{prefix}{self.stream_count}"
    
    def build_subtitle_filter(self, event: SubtitleEvent, video_input: str) -> Tuple[str, str]:
        """Construye filtro para subtítulos ASS dinámicos"""
        stream_ref = self._create_stream_ref("subtitle")
        
        # Convertir coordenadas relativas a absolutas
        if event.x == "left":
            x_pos = "10"
        elif event.x == "right":
            x_pos = "main_w-text_w-10"
        else:  # center
            x_pos = "(main_w-text_w)/2"
        
        # Crear estilo ASS básico
        font_color = event.font_color.lstrip('#')
        bg_color = f"&H{event.background_color.lstrip('#')}&" if event.background_color else "&H000000&"
        bg_alpha = f"{int((1 - event.background_opacity) * 255):02X}"
        
        style = (
            f"Style: Default,Arial,{event.font_size},"
            f"&H{font_color}&,&H000000&,&H000000&,"
            f"0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1"
        )
        
        # Crear diálogo ASS con timing
        start_time = self._format_ass_time(event.start)
        end_time = self._format_ass_time(event.end)
        dialogue = f"Dialogue: 0,{start_time},{end_time},Default,,0,0,0,,{event.text}"
        
        ass_content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1920\n"
            "PlayResY: 1080\n"
            "\n"
            "[V4+ Styles]\n"
            f"{style}\n"
            "\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"{dialogue}\n"
        )
        
        # Crear archivo ASS temporal
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.ass', delete=False) as f:
            f.write(ass_content)
            ass_path = f.name
        
        # Filtro FFmpeg para subtítulos
        filter_str = (
            f"{video_input}ass='filename={ass_path}':original_size=1920x1080"
            f"[{stream_ref}]"
        )
        
        return filter_str, stream_ref, ass_path
    
    def _format_ass_time(self, seconds: float) -> str:
        """Formatea segundos a formato ASS (H:MM:SS.cc)"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = seconds % 60
        centisecs = int((secs - int(secs)) * 100)
        return f"{hours}:{minutes:02d}:{int(secs):02d}.{centisecs:02d}"
    
    def build_image_overlay_filter(self, event: ImageOverlayEvent, 
                                  video_input: str) -> Tuple[str, str]:
        """Construye filtro para overlay de imágenes con animaciones"""
        stream_ref = self._create_stream_ref("overlay")
        
        # Validar que la imagen existe
        image_path = Path(event.asset_path)
        if not image_path.exists():
            raise ValueError(f"Imagen no encontrada: {event.asset_path}")
        
        # Agregar imagen como input
        image_input = self._add_input(str(image_path))
        
        # Calcular posición
        if event.x == "left":
            x_expr = "10"
        elif event.x == "right":
            x_expr = "main_w-overlay_w-10"
        else:  # center
            x_expr = "(main_w-overlay_w)/2"
        
        if event.y == "top":
            y_expr = "10"
        elif event.y == "bottom":
            y_expr = "main_h-overlay_h-10"
        else:  # center
            y_expr = "(main_h-overlay_h)/2"
        
        # Escalar imagen si se especifica tamaño
        scale_filter = ""
        if event.width or event.height:
            width = event.width or -1
            height = event.height or -1
            scale_filter = f"{image_input}scale={width}:{height}[scaled];[scaled]"
            image_input = "[scaled]"
        
        # Construir expresión de enable
        enable_expr = f"between(t,{event.start},{event.end})"
        
        # Animación pop
        if event.animation == "pop":
            # Escala animada: 0 → scale_factor → scale_factor
            scale_anim = (
                f"if(between(t,{event.start},{event.start+0.2}),"
                f"({event.scale_factor}/0.2)*(t-{event.start}),"
                f"if(between(t,{event.end-0.2},{event.end}),"
                f"{event.scale_factor}-({event.scale_factor}/0.2)*(t-({event.end-0.2})),"
                f"{event.scale_factor}))"
            )
            scale_expr = f"scale=iw*{scale_anim}:ih*{scale_anim}"
            scale_filter = f"{image_input}{scale_expr}[scaled];[scaled]" if scale_filter == "" else scale_filter
            image_input = "[scaled]" if scale_filter != "" else image_input
        
        # Opacidad
        opacity_expr = ""
        if event.opacity < 1.0:
            opacity_expr = f"format=rgba,colorchannelmixer=aa={event.opacity}"
        
        # Filtro completo de overlay
        filter_parts = []
        if scale_filter:
            filter_parts.append(scale_filter.rstrip(';'))
        
        filter_parts.append(
            f"{video_input}{image_input}overlay={x_expr}:{y_expr}:enable='{enable_expr}'"
        )
        
        if opacity_expr:
            filter_parts.append(f"{opacity_expr}")
        
        filter_str = ";".join(filter_parts) + f"[{stream_ref}]"
        
        return filter_str, stream_ref
    
    def build_blur_filter(self, event: BlurEffectEvent, video_input: str) -> Tuple[str, str]:
        """Construye filtro para efecto blur temporal"""
        stream_ref = self._create_stream_ref("blur")
        
        # Expresión de enable
        enable_expr = f"between(t,{event.start},{event.end})"
        
        if event.region == "full":
            # Blur completo
            filter_str = (
                f"{video_input}boxblur={event.intensity}:enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        else:
            # Blur en región específica
            # Crear máscara para la región
            if event.region == "top":
                crop_expr = "0:0:iw:ih/2"
            elif event.region == "bottom":
                crop_expr = f"0:ih/2:iw:ih/2"
            elif event.region == "left":
                crop_expr = "0:0:iw/2:ih"
            elif event.region == "right":
                crop_expr = "iw/2:0:iw/2:ih"
            else:
                crop_expr = f"{event.x-event.radius}:{event.y-event.radius}:{event.radius*2}:{event.radius*2}"
            
            filter_str = (
                f"{video_input}split[orig][blurred];"
                f"[blurred]crop={crop_expr},boxblur={event.intensity}[blurred_crop];"
                f"[orig][blurred_crop]overlay=enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        
        return filter_str, stream_ref
    
    def build_color_filter(self, event: ColorFilterEvent, video_input: str) -> Tuple[str, str]:
        """Construye filtro para efectos de color"""
        stream_ref = self._create_stream_ref("color")
        
        enable_expr = f"between(t,{event.start},{event.end})"
        
        if event.filter_type == "sepia":
            # Sepia: r=0.393g+0.769b+0.189, g=0.349r+0.686b+0.168, b=0.272r+0.534g+0.131
            filter_str = (
                f"{video_input}colorchannelmixer="
                f".393:.769:.189:0:"
                f".349:.686:.168:0:"
                f".272:.534:.131:0:"
                f"enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        elif event.filter_type == "grayscale":
            # Escala de grises
            filter_str = (
                f"{video_input}hue=s=0:enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        elif event.filter_type == "vintage":
            # Vintage (sepia + vignette)
            filter_str = (
                f"{video_input}split[orig][vintage];"
                f"[vintage]colorchannelmixer="
                f".393:.769:.189:0:"
                f".349:.686:.168:0:"
                f".272:.534:.131:0[vintage];"
                f"[vintage]vignette=vignette*{event.intensity}[vintage];"
                f"[orig][vintage]blend=all_mode='overlay':all_opacity={event.intensity}:enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        else:  # invert
            filter_str = (
                f"{video_input}lutrgb='r=negval:g=negval:b=negval':enable='{enable_expr}'"
                f"[{stream_ref}]"
            )
        
        return filter_str, stream_ref
    
    def build_complete_graph(self, timeline: TimelineRequest) -> Tuple[str, str, List[str]]:
        """
        Construye el grafo filter_complex completo
        Retorna: (filter_complex_str, output_stream_ref, temp_files)
        """
        temp_files = []
        
        # Input del video base
        video_input = self._add_input(self.base_video_path, is_video=True)
        current_stream = video_input
        
        # Procesar cada evento en orden
        for i, event in enumerate(timeline.events):
            try:
                if isinstance(event, SubtitleEvent):
                    filter_str, new_stream, ass_path = self.build_subtitle_filter(event, current_stream)
                    temp_files.append(ass_path)
                elif isinstance(event, ImageOverlayEvent):
                    filter_str, new_stream = self.build_image_overlay_filter(event, current_stream)
                elif isinstance(event, BlurEffectEvent):
                    filter_str, new_stream = self.build_blur_filter(event, current_stream)
                elif isinstance(event, ColorFilterEvent):
                    filter_str, new_stream = self.build_color_filter(event, current_stream)
                else:
                    continue
                
                # Agregar filtro a la cadena
                self.filter_chains.append(filter_str)
                current_stream = f"[{new_stream}]"
                
            except Exception as e:
                raise ValueError(f"Error procesando evento {i} ({event.type}): {str(e)}")
        
        # Stream final
        output_stream = current_stream
        
        # Construir filter_complex completo
        filter_complex = ";".join(self.filter_chains)
        
        return filter_complex, output_stream, temp_files
    
    def build_ffmpeg_command(self, timeline: TimelineRequest, 
                            output_path: str) -> Tuple[List[str], List[str]]:
        """
        Construye el comando FFmpeg completo
        Retorna: (args_list, temp_files_list)
        """
        # Construir grafo
        filter_complex, output_stream, temp_files = self.build_complete_graph(timeline)
        
        # Construir comando FFmpeg
        args = [
            "ffmpeg",
            "-y",  # Sobrescribir sin preguntar
            "-i", self.base_video_path,
        ]
        
        # Agregar audio si se especifica
        if self.audio_path:
            args.extend(["-i", self.audio_path])
            audio_mapping = f"-map {self.input_count}:a"
        else:
            audio_mapping = "-map 0:a"
        
        # Agregar filter_complex
        args.extend([
            "-filter_complex", filter_complex,
            "-map", output_stream.strip("[]") + ":v",
            audio_mapping,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            output_path
        ])
        
        return args, temp_files