# Ejemplos Prácticos - Event Timeline Rendering

## 📋 Ejemplo 1: Timeline Básico con Subtítulos

### JSON Timeline:
```json
{
  "duration": 15.0,
  "events": [
    {
      "type": "subtitle",
      "start": 2.0,
      "end": 4.0,
      "text": "¡Bienvenidos!",
      "style": "highlight",
      "x": "center",
      "y": 200,
      "font_size": 60,
      "font_color": "#FFFFFF",
      "background_color": "#000000",
      "background_opacity": 0.7
    },
    {
      "type": "subtitle",
      "start": 5.0,
      "end": 8.0,
      "text": "Este es un video generado\nde forma dinámica",
      "style": "normal",
      "x": "center",
      "y": 300,
      "font_size": 40,
      "font_color": "#FFFF00"
    }
  ]
}
```

### Filter_Complex Generado:
```bash
[0:v]ass='filename=/tmp/sub1.ass':original_size=1920x1080[sub1];
[sub1]ass='filename=/tmp/sub2.ass':original_size=1920x1080[output]
```

## 📋 Ejemplo 2: Overlay de Imagen con Animación Pop

### JSON Timeline:
```json
{
  "duration": 10.0,
  "events": [
    {
      "type": "image_overlay",
      "asset_path": "/assets/logo.png",
      "start": 1.0,
      "end": 9.0,
      "x": "right",
      "y": "top",
      "width": 150,
      "height": 75,
      "opacity": 0.9,
      "animation": "pop",
      "scale_factor": 1.3
    },
    {
      "type": "image_overlay",
      "asset_path": "/assets/badge.png",
      "start": 4.0,
      "end": 6.0,
      "x": "center",
      "y": 500,
      "animation": "fade",
      "opacity": 0.8
    }
  ]
}
```

### Filter_Complex Generado:
```bash
[1:v]scale=150:75[scaled1];
[0:v][scaled1]overlay=x=main_w-overlay_w-10:y=10:enable='between(t,1.0,9.0)'[overlay1];
[2:v]format=rgba,colorchannelmixer=aa=0.8[img2];
[overlay1][img2]overlay=x=(main_w-overlay_w)/2:y=500:enable='between(t,4.0,6.0)'[output]
```

## 📋 Ejemplo 3: Efectos Temporales Avanzados

### JSON Timeline:
```json
{
  "duration": 20.0,
  "events": [
    {
      "type": "blur_effect",
      "start": 5.0,
      "end": 7.0,
      "intensity": 10,
      "region": "full"
    },
    {
      "type": "blur_effect",
      "start": 10.0,
      "end": 12.0,
      "intensity": 5,
      "region": "top"
    },
    {
      "type": "color_filter",
      "start": 15.0,
      "end": 18.0,
      "filter_type": "sepia",
      "intensity": 0.7
    },
    {
      "type": "color_filter",
      "start": 18.0,
      "end": 20.0,
      "filter_type": "vintage",
      "intensity": 0.5
    }
  ]
}
```

### Filter_Complex Generado:
```bash
[0:v]boxblur=10:enable='between(t,5.0,7.0)'[blur1];
[blur1]split[orig][blurred];
[blurred]crop=0:0:iw:ih/2,boxblur=5[blurred_crop];
[orig][blurred_crop]overlay=enable='between(t,10.0,12.0)'[blur2];
[blur2]colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131:0:enable='between(t,15.0,18.0)'[sepia];
[sepia]split[orig2][vintage];
[vintage]colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131:0[vintage];
[vintage]vignette=vignette*0.5[vintage];
[orig2][vintage]blend=all_mode='overlay':all_opacity=0.5:enable='between(t,18.0,20.0)'[output]
```

## 📋 Ejemplo 4: Timeline Completo (Como solicitado)

### JSON Timeline (Solicitud Original):
```json
{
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
      "asset_path": "/assets/dinero.png",
      "start": 3.3,
      "end": 4.5,
      "x": "center",
      "y": 800,
      "width": 200,
      "height": 200,
      "animation": "pop",
      "scale_factor": 1.5
    },
    {
      "type": "blur_effect",
      "start": 3.2,
      "end": 3.8,
      "intensity": 8,
      "region": "full"
    }
  ]
}
```

### Comando FFmpeg Completo Generado:
```bash
ffmpeg -y \
  -i base_video.mp4 \
  -i /assets/dinero.png \
  -filter_complex \
    "[0:v]ass='filename=/tmp/subtitle.ass':original_size=1920x1080[subtitle1];
     [subtitle1][1:v]overlay=x=(main_w-overlay_w)/2:y=800:enable='between(t,3.3,4.5)'[overlay1];
     [overlay1]boxblur=8:enable='between(t,3.2,3.8)'[output]" \
  -map "[output]:v" \
  -map "0:a" \
  -c:v libx264 \
  -preset medium \
  -crf 23 \
  -c:a aac \
  -b:a 192k \
  -shortest \
  output_video.mp4
```

## 🧪 Script de Prueba Automática

```python
#!/usr/bin/env python3
"""
Script de prueba para Event Timeline Rendering
"""

import json
import requests
import time

# Configuración
API_URL = "http://localhost:5000"
TEST_VIDEO = "/path/to/test_video.mp4"
TEST_ASSET = "/path/to/test_asset.png"

def test_basic_timeline():
    """Prueba timeline básico"""
    timeline = {
        "duration": 10.0,
        "events": [
            {
                "type": "subtitle",
                "start": 2.0,
                "end": 4.0,
                "text": "Test Subtitle",
                "style": "normal",
                "x": "center",
                "y": 100
            }
        ]
    }
    
    payload = {
        "base_video_path": TEST_VIDEO,
        "timeline": timeline,
        "output_name": "test_basic"
    }
    
    response = requests.post(
        f"{API_URL}/event_render/render_event_video/",
        json=payload
    )
    
    if response.status_code == 200:
        job_id = response.json()["job_id"]
        print(f"✅ Job creado: {job_id}")
        
        # Monitorear progreso
        for _ in range(10):
            time.sleep(2)
            status = requests.get(f"{API_URL}/event_render/jobs/{job_id}")
            if status.json()["status"] == "completed":
                print(f"✅ Render completado: {status.json()['result']['path']}")
                return True
            elif status.json()["status"] == "failed":
                print(f"❌ Render falló: {status.json()['error']}")
                return False
        
        print("⚠️ Timeout esperando render")
        return False
    else:
        print(f"❌ Error: {response.status_code} - {response.text}")
        return False

def test_capabilities():
    """Prueba endpoint de capacidades"""
    response = requests.get(f"{API_URL}/event_render/capabilities/")
    
    if response.status_code == 200:
        capabilities = response.json()
        print("✅ Capacidades obtenidas:")
        print(f"  - Tipos de evento: {len(capabilities['supported_event_types'])}")
        print(f"  - Capacidades técnicas: {len(capabilities['technical_capabilities'])}")
        return True
    else:
        print(f"❌ Error obteniendo capacidades: {response.status_code}")
        return False

if __name__ == "__main__":
    print("🧪 Iniciando pruebas de Event Timeline Rendering")
    print("=" * 50)
    
    # Test 1: Capacidades
    if test_capabilities():
        print("✅ Test 1: Capacidades - PASÓ")
    else:
        print("❌ Test 1: Capacidades - FALLÓ")
    
    print()
    
    # Test 2: Timeline básico (requiere video real)
    print("⚠️ Test 2: Timeline básico - Requiere video en {TEST_VIDEO}")
    # Descomentar cuando haya video de prueba:
    # if test_basic_timeline():
    #     print("✅ Test 2: Timeline básico - PASÓ")
    # else:
    #     print("❌ Test 2: Timeline básico - FALLÓ")
    
    print()
    print("🧪 Pruebas completadas")
```

## 🔗 Integración con Workflows Existentes

### Uso con N8n:
```json
{
  "method": "POST",
  "url": "http://localhost:5000/event_render/render_event_video/",
  "body": {
    "base_video_path": "={{ $json.video_path }}",
    "audio_path": "={{ $json.audio_path }}",
    "timeline": "={{ $json.timeline }}",
    "output_name": "processed_{{ $json.video_id }}"
  },
  "headers": {
    "Content-Type": "application/json"
  }
}
```

### Webhook de Finalización:
```python
# En callback después de render completado
def on_render_complete(job_result):
    # Enviar notificación
    send_whatsapp_message(
        to="51987654321",
        message=f"✅ Video renderizado: {job_result['path']}"
    )
    
    # Subir a S3/CDN
    upload_to_s3(job_result['path'])
    
    # Actualizar base de datos
    update_video_status(job_result['filename'], 'completed')
```

---

**Nota:** Todos los ejemplos usan el **mismo sistema de archivos** que la API existente.  
**Paths deben ser absolutos** o relativos al directorio de trabajo del servicio.

*Ejemplos listos para usar - 2026-02-26*