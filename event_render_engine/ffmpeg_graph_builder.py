"""
Constructor dinámico de filter_complex para FFmpeg
Genera grafos complejos basados en timeline de eventos.
"""

import re
import subprocess
import tempfile
from typing import List, Dict, Tuple, Optional
from pathlib import Path
from .timeline_models import (
    SubtitleEvent, ImageOverlayEvent, BlurEffectEvent, 
    ColorFilterEvent, TimelineRequest
)

# Anticipar el brillo del texto al audio (compensa retraso animación HeyGen). Negativo = antes.
KARAOKE_OFFSET = -0.1

# Lienzo ASS fijo para escala exacta de fuente (evitar letras gigantes). Coherente con video HeyGen 720x1280.
ASS_PLAY_RES_X = 720
ASS_PLAY_RES_Y = 1280
ASS_FONT_SIZE = 52
ASS_MARGIN_L = 60
ASS_MARGIN_R = 60
ASS_MARGIN_V = 0
ASS_OUTLINE = 3
ASS_SHADOW = 2
ASS_ALIGNMENT = 5  # Centro de pantalla

# Estilos adicionales para word_styles (nombres deben coincidir con \\r en diálogos)
ASS_STYLE_HIGHLIGHT_COLOUR = "&H00FFFF00&"  # Amarillo
ASS_STYLE_HIGHLIGHT_FONT_SIZE = 56
ASS_STYLE_IMPACT_SCALE = 120  # ScaleX/ScaleY %
ASS_STYLE_SCRIPT_FONT = "DejaVu Serif"  # Fuente distinta para "script"


class FFmpegGraphBuilder:
    """Construye comandos filter_complex para FFmpeg basados en timeline"""

    def __init__(
        self,
        base_video_path: str,
        audio_path: Optional[str] = None,
        background_audio_path: Optional[str] = None,
    ):
        self.base_video_path = base_video_path
        self.audio_path = audio_path
        self.background_audio_path = background_audio_path
        self.filter_chains = []
        self.stream_count = 0
        self._video_w, self._video_h = 720, 1280  # fallback HeyGen; se actualiza con ffprobe
        # Orden de inputs: [video_base, audio_voz?, background_music?, imagen1, imagen2, ...]
        self.input_paths: List[str] = [base_video_path]
        if audio_path:
            self.input_paths.append(audio_path)
        if background_audio_path:
            self.input_paths.append(background_audio_path)
        self.input_count = len(self.input_paths)

    def _get_video_dimensions(self) -> Tuple[int, int]:
        """Obtiene ancho y alto del video base con ffprobe. Cache en self._video_w/_video_h."""
        if getattr(self, "_video_dimensions_done", False):
            return self._video_w, self._video_h
        try:
            out = subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height",
                    "-of", "csv=p=0",
                    self.base_video_path,
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if out.returncode == 0 and out.stdout.strip():
                w, h = out.stdout.strip().split(",")
                self._video_w, self._video_h = int(w), int(h)
        except Exception:
            pass
        self._video_dimensions_done = True
        return self._video_w, self._video_h

    def _add_input(self, file_path: str, is_video: bool = True) -> str:
        """Agrega un input (ej. imagen) y retorna su referencia [N:v]."""
        self.input_paths.append(file_path)
        self.input_count += 1
        stream_type = "v" if is_video else "a"
        return f"[{self.input_count - 1}:{stream_type}]"
    
    def _create_stream_ref(self, prefix: str = "stream") -> str:
        """Crea una referencia única para un stream"""
        self.stream_count += 1
        return f"{prefix}{self.stream_count}"
    
    def _style_params_from_event(self, event: SubtitleEvent) -> Tuple[str, int, int]:
        """
        Geometría y estilo limpio para ASS: lienzo 720x1280, fuente razonable, márgenes fijos.
        Texto centrado en pantalla. Outline=3, Shadow=2, Alignment=5.
        """
        vw, vh = self._get_video_dimensions()
        style_name = getattr(event, "style", None) or "normal"
        if style_name == "highlight":
            primary = "&H00FFFF00&"
            font_size = getattr(event, "font_size", None) or (ASS_FONT_SIZE + 4)
        else:
            primary = self._rgb_to_ass_color(getattr(event, "font_color", None) or "#FFFFFF")
            font_size = getattr(event, "font_size", None) or ASS_FONT_SIZE
        outline_colour = self._rgb_to_ass_color(getattr(event, "stroke_color", None) or "#000000")
        outline = getattr(event, "stroke_width", None) if hasattr(event, "stroke_width") and getattr(event, "stroke_width") is not None else ASS_OUTLINE
        secondary = self._rgb_to_ass_color("#000000")
        back_colour = self._rgb_to_ass_color(
            getattr(event, "background_color", None) or "#000000"
        )
        font_family = getattr(event, "font_family", None) or "DejaVu Sans Bold"
        style_line = (
            f"Style: Default,{font_family},{font_size},"
            f"{primary},{secondary},{outline_colour},{back_colour},"
            f"1,0,0,0,100,100,0,1,{outline},{ASS_SHADOW},{ASS_ALIGNMENT},"
            f"{ASS_MARGIN_L},{ASS_MARGIN_R},{ASS_MARGIN_V}"
        )
        return style_line, vw, vh

    def build_subtitle_filter(self, event: SubtitleEvent, video_input: str) -> Tuple[str, str, str]:
        """Un solo evento: genera ASS y filtro (legacy/uso interno). Preferir build_single_ass_filter_for_all."""
        stream_ref = self._create_stream_ref("subtitle")
        style_line, vw, vh = self._style_params_from_event(event)
        start_time = self._format_ass_time(event.start)
        end_time = self._format_ass_time(event.end)
        text_escaped = (event.text or "").replace("\n", "\\N")
        dialogue = f"Dialogue: 0,{start_time},{end_time},Default,,0,0,0,,{text_escaped}"
        ass_content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayDepth: 0\n"
            f"PlayResX: {ASS_PLAY_RES_X}\n"
            f"PlayResY: {ASS_PLAY_RES_Y}\n"
            "\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
            f"{style_line}\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"{dialogue}\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ass", delete=False, encoding="utf-8"
        ) as f:
            f.write(ass_content)
            ass_path = f.name
        ass_escaped = ass_path.replace("\\", "\\\\").replace("'", "'\\''")
        filter_str = (
            f"{video_input}subtitles='{ass_escaped}':original_size={vw}x{vh}"
            f"[{stream_ref}]"
        )
        return filter_str, stream_ref, ass_path

    def _normalize_ass_text_for_dedup(self, text: str) -> str:
        """Quita tags ASS ({\kf...}) para comparar texto y evitar duplicados."""
        if not text:
            return ""
        return re.sub(r"\\?{\\[^}]*}", "", text).strip()

    def _build_v4_styles_multi(self, first_event: SubtitleEvent) -> str:
        """Genera [V4+ Styles] con Default, Highlight, Impact, Script (para word_styles)."""
        primary = self._rgb_to_ass_color(getattr(first_event, "font_color", None) or "#FFFFFF")
        outline_colour = self._rgb_to_ass_color(getattr(first_event, "stroke_color", None) or "#000000")
        outline = getattr(first_event, "stroke_width", None) if getattr(first_event, "stroke_width", None) is not None else ASS_OUTLINE
        back_colour = self._rgb_to_ass_color(getattr(first_event, "background_color", None) or "#000000")
        font_family = getattr(first_event, "font_family", None) or "DejaVu Sans Bold"
        font_size = getattr(first_event, "font_size", None) or ASS_FONT_SIZE
        # Default
        default_line = (
            f"Style: Default,{font_family},{font_size},"
            f"{primary},&H00000000&,{outline_colour},{back_colour},"
            f"0,0,0,0,100,100,0,1,{outline},{ASS_SHADOW},{ASS_ALIGNMENT},"
            f"{ASS_MARGIN_L},{ASS_MARGIN_R},{ASS_MARGIN_V}\n"
        )
        # Highlight: amarillo, bold, algo más grande
        highlight_line = (
            f"Style: Highlight,{font_family},{ASS_STYLE_HIGHLIGHT_FONT_SIZE},"
            f"{ASS_STYLE_HIGHLIGHT_COLOUR},&H00000000&,{outline_colour},{back_colour},"
            f"1,0,0,0,100,100,0,1,{outline},{ASS_SHADOW},{ASS_ALIGNMENT},"
            f"{ASS_MARGIN_L},{ASS_MARGIN_R},{ASS_MARGIN_V}\n"
        )
        # Impact: mismo color, escala mayor
        impact_line = (
            f"Style: Impact,{font_family},{font_size},"
            f"{primary},&H00000000&,{outline_colour},{back_colour},"
            f"1,0,0,0,{ASS_STYLE_IMPACT_SCALE},{ASS_STYLE_IMPACT_SCALE},0,1,{outline},{ASS_SHADOW},{ASS_ALIGNMENT},"
            f"{ASS_MARGIN_L},{ASS_MARGIN_R},{ASS_MARGIN_V}\n"
        )
        # Script: fuente serif
        script_line = (
            f"Style: Script,{ASS_STYLE_SCRIPT_FONT},{font_size},"
            f"{primary},&H00000000&,{outline_colour},{back_colour},"
            f"0,1,0,0,100,100,0,1,{outline},{ASS_SHADOW},{ASS_ALIGNMENT},"
            f"{ASS_MARGIN_L},{ASS_MARGIN_R},{ASS_MARGIN_V}\n"
        )
        return default_line + highlight_line + impact_line + script_line

    def _dialogue_text_with_word_styles(self, ev: SubtitleEvent) -> str:
        """Construye el texto del Dialogue inyectando {\\rStyleName} por palabra según word_styles."""
        text = ev.text or ""
        word_styles = getattr(ev, "word_styles", None) or []
        if not word_styles:
            return text.replace("\n", "\\N")
        # Tokens: ({\kfN}, word) en orden
        tokens = re.findall(r"({\\kf\d+})(\S+)", text)
        if len(tokens) != len(word_styles):
            return text.replace("\n", "\\N")
        parts = []
        for (kf_tag, word), ws in zip(tokens, word_styles):
            style = (ws.get("style") or "normal").strip().lower()
            if style == "normal":
                style_name = "Default"
            else:
                style_name = style.capitalize()
            parts.append("{\\r" + style_name + "}" + kf_tag + word)
        result = " ".join(parts).replace("\n", "\\N")
        return result

    def build_single_ass_filter_for_all(
        self, subtitle_events: List[SubtitleEvent], video_input: str
    ) -> Tuple[str, str, str]:
        """Único método que aplica subtítulos: un solo ASS y un solo filtro subtitles en el grafo. Sin capas duplicadas."""
        if not subtitle_events:
            raise ValueError("build_single_ass_filter_for_all requiere al menos un evento de subtítulo")
        # Deduplicar: mismo texto en mismo intervalo no se repite; consecutivos con mismo texto se fusionan
        sorted_ev = sorted(subtitle_events, key=lambda e: (e.start, e.end))
        merged = []
        for ev in sorted_ev:
            norm = self._normalize_ass_text_for_dedup(ev.text or "")
            if not norm:
                continue
            if merged:
                last = merged[-1]
                last_norm = self._normalize_ass_text_for_dedup(last.text or "")
                if last_norm == norm and last.end >= ev.start - 0.01:
                    last.end = max(last.end, ev.end)
                    continue
            merged.append(ev)
        subtitle_events = merged
        if not subtitle_events:
            raise ValueError("Tras deduplicar no quedan eventos de subtítulo")

        stream_ref = self._create_stream_ref("subtitle")
        first = subtitle_events[0]
        use_multi_style = any(getattr(ev, "word_styles", None) for ev in subtitle_events)
        if use_multi_style:
            style_block = self._build_v4_styles_multi(first)
        else:
            style_line, _, _ = self._style_params_from_event(first)
            style_block = style_line + "\n"
        vw, vh = self._get_video_dimensions()
        dialogue_lines = []
        for ev in subtitle_events:
            start_adj = max(0.0, ev.start + KARAOKE_OFFSET)
            end_adj = max(0.0, ev.end)
            if end_adj <= start_adj:
                end_adj = start_adj + 0.1
            start_time = self._format_ass_time(start_adj)
            end_time = self._format_ass_time(end_adj)
            if use_multi_style and getattr(ev, "word_styles", None):
                text_escaped = self._dialogue_text_with_word_styles(ev)
            else:
                text_escaped = (ev.text or "").replace("\n", "\\N")
            dialogue_lines.append(
                f"Dialogue: 0,{start_time},{end_time},Default,,0,0,0,,{text_escaped}"
            )
        ass_content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayDepth: 0\n"
            f"PlayResX: {ASS_PLAY_RES_X}\n"
            f"PlayResY: {ASS_PLAY_RES_Y}\n"
            "\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
            f"{style_block}\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(dialogue_lines) + "\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ass", delete=False, encoding="utf-8"
        ) as f:
            f.write(ass_content)
            ass_path = f.name
        ass_escaped = ass_path.replace("\\", "\\\\").replace("'", "'\\''")
        filter_str = (
            f"{video_input}subtitles='{ass_escaped}':original_size={vw}x{vh}"
            f"[{stream_ref}]"
        )
        return filter_str, stream_ref, ass_path
    
    def _rgb_to_ass_color(self, hex_rgb: str) -> str:
        """Convierte #RRGGBB a formato ASS &HAABBGGRR& (BGR)."""
        h = (hex_rgb or "#FFFFFF").lstrip("#")
        if len(h) != 6:
            return "&H00FFFFFF&"
        r, g, b = h[0:2], h[2:4], h[4:6]
        return f"&H00{b}{g}{r}&"

    def _format_ass_time(self, seconds: float) -> str:
        """Formatea segundos a formato ASS (H:MM:SS.cc)"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = seconds % 60
        centisecs = int((secs - int(secs)) * 100)
        return f"{hours}:{minutes:02d}:{int(secs):02d}.{centisecs:02d}"
    
    def build_image_overlay_filter(self, event: ImageOverlayEvent, video_input: str) -> Tuple[str, str]:
        """Construye filtro para overlay de imágenes. Requiere asset_path (timeline ya resuelto desde URLs)."""
        stream_ref = self._create_stream_ref("overlay")
        if not event.asset_path:
            raise ValueError("image_overlay debe tener asset_path resuelto (usar asset_index en request y asset_urls)")
        image_path = Path(event.asset_path)
        if not image_path.exists():
            raise ValueError(f"Imagen no encontrada: {event.asset_path}")
        
        raw_image = self._add_input(str(image_path))
        loop_ref = self._create_stream_ref("loop")
        loop_filter = f"{raw_image}loop=loop=-1:size=1:start=0[{loop_ref}]"
        vw, vh = self._get_video_dimensions()
        # Composición premium: cubrir pantalla (720x1280) con force_original_aspect_ratio=increase + crop
        sized_ref = self._create_stream_ref("sized")
        normalizer = (
            f"{loop_filter};[{loop_ref}]scale={vw}:{vh}:force_original_aspect_ratio=increase,"
            f"crop={vw}:{vh}:(iw-{vw})/2:(ih-{vh})/2[{sized_ref}]"
        )
        image_input = f"[{sized_ref}]"
        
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
            scale_filter = f"{image_input}scale={width}:{height}[scaled]"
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
            scale_filter = f"{image_input}{scale_expr}[scaled]" if scale_filter == "" else scale_filter
            image_input = "[scaled]" if scale_filter != "" else image_input
        
        # Opacidad
        opacity_expr = ""
        if event.opacity < 1.0:
            opacity_expr = f"format=rgba,colorchannelmixer=aa={event.opacity}"
        
        # Filtro completo de overlay: normalizer (720x1280) + scale opcional + overlay
        filter_parts = [normalizer]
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
        Construye el grafo filter_complex completo.
        Un único archivo ASS para todos los subtítulos (una sola capa, sin duplicados).
        Retorna: (filter_complex_str, output_stream_ref, temp_files)
        """
        temp_files = []
        self._get_video_dimensions()
        video_input = self._add_input(self.base_video_path, is_video=True)
        current_stream = video_input
        subtitle_events: List[SubtitleEvent] = []

        def normalize_ev(raw):
            if isinstance(raw, dict):
                t = raw.get("type")
                try:
                    if t == "subtitle":
                        return SubtitleEvent(**{k: v for k, v in raw.items() if k in SubtitleEvent.model_fields})
                    if t == "image_overlay":
                        return ImageOverlayEvent(**{k: v for k, v in raw.items() if k in ImageOverlayEvent.model_fields})
                    if t == "blur_effect":
                        return BlurEffectEvent(**{k: v for k, v in raw.items() if k in BlurEffectEvent.model_fields})
                    if t == "color_filter":
                        return ColorFilterEvent(**{k: v for k, v in raw.items() if k in ColorFilterEvent.model_fields})
                except Exception:
                    pass
            return raw

        for i, event in enumerate(timeline.events):
            try:
                ev = normalize_ev(event)
                if isinstance(ev, SubtitleEvent):
                    subtitle_events.append(ev)
                    continue
                if isinstance(ev, ImageOverlayEvent):
                    filter_str, new_stream = self.build_image_overlay_filter(ev, current_stream)
                elif isinstance(ev, BlurEffectEvent):
                    filter_str, new_stream = self.build_blur_filter(ev, current_stream)
                elif isinstance(ev, ColorFilterEvent):
                    filter_str, new_stream = self.build_color_filter(ev, current_stream)
                else:
                    continue
                self.filter_chains.append(filter_str)
                current_stream = f"[{new_stream}]"
            except Exception as e:
                raise ValueError(f"Error procesando evento {i}: {str(e)}")

        if subtitle_events:
            filter_str, new_stream, ass_path = self.build_single_ass_filter_for_all(subtitle_events, current_stream)
            temp_files.append(ass_path)
            self.filter_chains.append(filter_str)
            current_stream = f"[{new_stream}]"

        output_stream = current_stream
        filter_complex = ";".join(self.filter_chains)
        return filter_complex, output_stream, temp_files
    
    def build_ffmpeg_command(self, timeline: TimelineRequest, output_path: str) -> Tuple[List[str], List[str]]:
        """
        Construye el comando FFmpeg completo. Incluye todos los -i (video, audio, imágenes).
        Si hay background_audio_path, mezcla voz (100%) + música de fondo (7%), recortada a timeline.duration.
        Retorna: (args_list, temp_files_list)
        """
        filter_complex, output_stream, temp_files = self.build_complete_graph(timeline)

        # Todos los inputs en orden: video, audio_voz?, background?, imágenes
        args = ["ffmpeg", "-y"]
        for p in self.input_paths:
            args.extend(["-i", p])

        duration_sec = getattr(timeline, "duration", None) or 0.0
        if self.background_audio_path and self.audio_path and duration_sec > 0:
            # Inputs: 0=video, 1=voz, 2=background. Mezcla: voz 100% + background 7%, duración = voz (first).
            audio_filter = (
                f"[1:a]volume=1[vo];[2:a]atrim=0:{duration_sec:.2f},volume=0.07[bg];"
                "[vo][bg]amix=inputs=2:duration=first[a]"
            )
            filter_complex = filter_complex + ";" + audio_filter
            audio_map_arg = "[a]"
        else:
            audio_map_arg = "1:a" if self.audio_path else "0:a"

        args.extend([
            "-filter_complex", filter_complex,
            "-map", output_stream,
            "-map", audio_map_arg,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            output_path,
        ])
        return args, temp_files