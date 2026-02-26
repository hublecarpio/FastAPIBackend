# Guía de Integración - Event Timeline Rendering

## 📋 Resumen
Extensión segura del Video Generator API con **Event Timeline Rendering usando FFmpeg filter_complex** sin modificar el sistema actual en producción.

## 🎯 Arquitectura del Nuevo Módulo

```
event_render_engine/
├── __init__.py              # Inicialización del módulo
├── timeline_models.py       # Modelos Pydantic para timeline
├── ffmpeg_graph_builder.py  # Constructor de filter_complex
├── event_renderer.py        # Renderer principal
└── endpoint.py              # Nuevos endpoints FastAPI
```

## 🔧 Integración con Sistema Existente

### Opción 1: Importación Directa (Recomendada)
Agregar **SOLO ESTAS 2 LÍNEAS** al final de `app/main.py`:

```python
# === EXTENSIÓN EVENT TIMELINE RENDERING (NO MODIFICAR CÓDIGO EXISTENTE) ===
from event_render_engine.endpoint import integrate_with_existing_app
app = integrate_with_existing_app(app)
```

### Opción 2: Archivo Separado
Crear `app/event_render.py` e importarlo en `main.py`:

```python
# En app/event_render.py
from fastapi import FastAPI
from event_render_engine.endpoint import router as event_render_router

def create_event_render_app():
    app = FastAPI()
    app.include_router(event_render_router)
    return app

# En app/main.py (al final)
from app.event_render import create_event_render_app
event_render_app = create_event_render_app()
# Montar bajo prefijo /event_render
app.mount("/event_render", event_render_app)
```

## 🚀 Nuevo Endpoint

**POST** `/event_render/render_event_video/`

### Request Body:
```json
{
  "base_video_path": "/path/to/base_video.mp4",
  "audio_path": "/path/to/audio.mp3",
  "timeline": {
    "duration": 12.0,
    "events": [
      {
        "type": "subtitle",
        "start": 3.2,
        "end": 3.9,
        "text": "dinero",
        "style": "highlight"
      },
      {
        "type": "image_overlay",
        "asset_path": "/assets/dinero.png",
        "start": 3.3,
        "end": 4.5,
        "x": "center",
        "y": 800,
        "animation": "pop"
      },
      {
        "type": "blur_effect",
        "start": 3.2,
        "end": 3.8,
        "intensity": 8
      }
    ]
  },
  "output_name": "mi_video_renderizado"
}
```

### Response:
```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "status": "processing",
  "message": "Render job started"
}
```

## 📊 Endpoints Adicionales

1. **GET** `/event_render/jobs/{job_id}` - Estado del trabajo
2. **GET** `/event_render/example_timeline/` - Ejemplo de timeline
3. **GET** `/event_render/capabilities/` - Capacidades soportadas

## 🔍 Ejemplo de Filter_Complex Generado

Para el timeline de ejemplo, se generaría:

```bash
ffmpeg -y -i base_video.mp4 -i audio.mp3 -filter_complex \
"[0:v]ass='filename=/tmp/subtitle.ass':original_size=1920x1080[subtitle1]; \
[subtitle1][1:v]overlay=x=(main_w-overlay_w)/2:y=800:enable='between(t,3.3,4.5)'[overlay1]; \
[overlay1]boxblur=8:enable='between(t,3.2,3.8)'[output]" \
-map "[output]:v" -map "1:a" -c:v libx264 -preset medium -crf 23 \
-c:a aac -b:a 192k -shortest output_video.mp4
```

## 🧪 Ejemplo Curl de Prueba

```bash
curl -X POST "http://localhost:5000/event_render/render_event_video/" \
  -H "Content-Type: application/json" \
  -d '{
    "base_video_path": "/path/to/test_video.mp4",
    "timeline": {
      "duration": 10.0,
      "events": [
        {
          "type": "subtitle",
          "start": 2.0,
          "end": 4.0,
          "text": "¡Hola Mundo!",
          "style": "highlight",
          "font_color": "#FF0000"
        }
      ]
    }
  }'
```

## 📁 Estructura de Archivos Temporal

El nuevo módulo usa el **mismo sistema de archivos** que la API existente:

```
output/                          # Videos finales (existente)
  ├── video1.mp4                 # Videos del sistema original
  └── event_render_abc123.mp4    # Videos del nuevo sistema

temp/                           # Archivos temporales (existente)
  ├── uuid-session-1/           # Sesiones del sistema original
  └── event_render/             # Sesiones del nuevo sistema
      └── uuid-session-2/
          ├── ffmpeg_command.txt
          ├── ffmpeg_stdout.txt
          └── ffmpeg_stderr.txt
```

## ⚠️ Consideraciones de Seguridad

### NO se modificó:
- ✅ `Dockerfile` existente
- ✅ `requirements.txt` existente  
- ✅ Endpoints originales (`/generate_video/`, `/concat_videos/`, etc.)
- ✅ Lógica MoviePy existente
- ✅ Modelos de datos originales (`TextOverlay`, `ImageOverlay`)

### Dependencias Adicionales (si se necesita):
```txt
# Agregar SOLO si se hace build nuevo
# No afecta servicio en ejecución
event_render_engine/
```

## 🔄 Flujo de Trabajo Recomendado

1. **Testing en branch:** `feature/event-render-engine`
2. **Validar** que sistema original sigue funcionando
3. **Integrar** con 2 líneas en `main.py`
4. **Probar** endpoints nuevos
5. **Deploy** solo si todo funciona correctamente

## 🐛 Solución de Problemas

### Error: "ModuleNotFoundError: No module named 'event_render_engine'"
- Verificar que la carpeta `event_render_engine/` esté en el mismo directorio que `app/`
- Agregar `__init__.py` vacío en `event_render_engine/`

### Error: "FFmpeg command failed"
- Verificar que FFmpeg esté instalado en el contenedor
- Revisar logs en `temp/event_render/{session_id}/`
- Validar paths de archivos de entrada

### Error: "Asset not found"
- Usar paths absolutos o relativos al directorio de trabajo
- Verificar permisos de archivos

## 📈 Capacidades del Nuevo Engine

### ✅ Soportado:
- Overlay de imágenes con `enable=between(t)`
- Animación de escala tipo "pop"
- Blur temporal con `boxblur`
- Subtítulos ASS dinámicos
- Posicionamiento XY absoluto/relativo
- Timeline por tiempo absoluto
- Múltiples eventos simultáneos

### 🔄 Compatibilidad con Sistema Existente:
- Mismo sistema de archivos (`output/`, `temp/`)
- Mismo patrón UUID para sesiones
- Mismo formato de respuesta JSON
- Mismo manejo de background jobs

---

**Estado:** Código listo para integración  
**Riesgo:** CERO (no modifica sistema actual)  
**Pruebas requeridas:** Validación con video/audio real  
**Branch:** `feature/event-render-engine` (creado)  

*Última actualización: 2026-02-26*