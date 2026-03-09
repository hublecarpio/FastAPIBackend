# API Orchestrator (Pipeline Render)

Base URL: `https://<tu-host>/orchestrate` (o la que corresponda a tu despliegue).

---

## POST `/orchestrate/render`

Lanza un job de render completo (TTS, karaoke, HeyGen, planner, assets, event render). La respuesta es inmediata; el progreso se consulta con `GET /orchestrate/status/{job_id}`.

### Request body

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `script` | string | **Sí** | Guion para TTS y subtítulos. |
| `avatar_id` | string | No* | Un solo avatar (compatibilidad). Se convierte a `avatar_ids`. |
| `avatar_ids` | string[] | No* | Lista de IDs de avatar. Se rota por segmento. *Debe haber al menos uno de `avatar_id` o `avatar_ids`. |
| `style` | string | No | Estilo opcional (ej. "corporativo"). Uso dependiente del pipeline. |
| `subtitle_style` | object | No | **Opcional.** Personalización de subtítulos. Si se omite o se envía vacío, se usan los valores por defecto del servicio de karaoke. |

#### Objeto `subtitle_style` (todos los campos opcionales)

Solo se envían los campos que quieras personalizar. El resto usa los defaults del endpoint de karaoke.

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `y` | number | Posición vertical del subtítulo (ej. 900). |
| `font_size` | number | Tamaño de fuente (ej. 48). |
| `font_color` | string | Color del texto en hex (ej. `"#FFFFFF"`). |
| `highlight_color` | string | Color de la palabra resaltada en modo highlight (ej. `"#FFFF00"`). |
| `inactive_color` | string | Color del texto no resaltado en modo highlight (ej. `"#666666"`). |
| `stroke_color` | string | Color del borde (ej. `"#000000"`). |
| `stroke_width` | number | Grosor del borde (ej. 2). |
| `background_color` | string | Color de fondo en hex (ej. `"#000000"`). |
| `background_opacity` | number | Opacidad del fondo 0–1 (ej. 0.7). |
| `padding` | number | Relleno alrededor del texto (ej. 10). |
| `align` | string | Alineación: `"center"`, `"left"`, `"right"`. |
| `style_prompt` | string | Descripción para que la IA genere estilo (ej. "estilo TikTok neón"). Si se omite, no se usa generación por IA. |

### Ejemplo mínimo (sin personalizar subtítulos)

```json
{
  "script": "Tu guion aquí.",
  "avatar_ids": ["avatar-id-heygen"]
}
```

### Ejemplo con subtítulos personalizados

```json
{
  "script": "Tu guion aquí.",
  "avatar_ids": ["avatar-id-heygen"],
  "subtitle_style": {
    "y": 920,
    "font_size": 52,
    "font_color": "#FFFFFF",
    "highlight_color": "#FFFF00",
    "stroke_color": "#000000",
    "stroke_width": 2,
    "align": "center"
  }
}
```

### Ejemplo con estilo por IA

```json
{
  "script": "Tu guion aquí.",
  "avatar_ids": ["avatar-id-heygen"],
  "subtitle_style": {
    "style_prompt": "estilo TikTok neón amarillo con borde negro"
  }
}
```

### Response 200

```json
{
  "job_id": "uuid-del-job",
  "status": "RUNNING"
}
```

---

## GET `/orchestrate/status/{job_id}`

Devuelve el estado del job y el payload completo (incluido `subtitle_style` si se envió).

### Response 200

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `job_id` | string | ID del job. |
| `status` | string | `PENDING` \| `RUNNING` \| `FAILED` \| `COMPLETED`. |
| `current_step` | string | Paso actual (ej. `generating_karaoke`, `generating_heygen_videos`). |
| `progress` | number | 0–100. |
| `result_url` | string | URL del video final (cuando `status == COMPLETED`). |
| `error` | string | Mensaje de error (cuando `status == FAILED`). |
| `payload_json` | object | Payload completo: `script`, `avatar_ids`, `style`, `subtitle_style`, `audio_url`, `overlays`, `timeline`, `asset_urls`, `base_video_url`, `result_url`, etc. |

---

## POST `/orchestrate/resume/{job_id}`

Reanuda un job en pausa o fallido. Usa el `payload_json` guardado (incluido `subtitle_style` si existía). No requiere body.

---

## POST `/orchestrate/restart/{job_id}`

Reinicia el job (RUNNING o FAILED). Misma lógica que resume; el request original (con `subtitle_style`) se reconstruye desde el payload.

---

## POST `/orchestrate/rerender/{job_id}`

Vuelve a generar timeline y assets sin regenerar HeyGen. Mantiene audio y vídeos base. Respeta el `subtitle_style` guardado en el payload.

---

## POST `/orchestrate/rerender_styled/{job_id}`

Igual que rerender pero con transferencia de estilo (frame maestro + visual_concept). También respeta el `subtitle_style` del payload.
