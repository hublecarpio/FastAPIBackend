# API Orchestrator (Pipeline Render)

Base URL: `https://<tu-host>/orchestrate` (o la que corresponda a tu despliegue).

---

## POST `/orchestrate/render`

Lanza un job de render completo (TTS, karaoke, HeyGen, planner, assets, event render). La respuesta es inmediata; el progreso se consulta con `GET /orchestrate/status/{job_id}`.

### Request body

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `script` | string | **Sí*** | Guion para TTS y subtítulos. *Puede omitirse si se envía `script_marked` (se obtiene del parseo). |
| `avatar_id` | string | No* | Un solo avatar (compatibilidad). Se convierte a `avatar_ids`. |
| `avatar_ids` | string[] | No* | Lista de IDs de avatar. Se rota por segmento. *Debe haber al menos uno de `avatar_id` o `avatar_ids`. |
| `style` | string | No | Estilo opcional (ej. "corporativo"). Uso dependiente del pipeline. |
| `subtitle_style` | object | No | **Opcional.** Personalización de subtítulos. Si se omite o se envía vacío, se usan los valores por defecto del servicio de karaoke. |
| `styled_words` | array | No | Lista de `{ "word": string, "style": "highlight" \| "impact" \| "script" }` para aplicar estilos por palabra en los subtítulos (ASS). Si se omite (y también `script_marked`), el sistema **detecta automáticamente** palabras a resaltar (LLM si hay OPENAI_API_KEY, si no heurística). |
| `script_marked` | string | No | Guion con etiquetas de estilo. Si se envía, se parsea y se obtienen `script` (texto plano) y `styled_words` antes de TTS/karaoke. Etiquetas: `[highlight]...[/highlight]`, `[impact]...[/impact]`, `[script]...[/script]`. Si se usa, no es necesario enviar `script` ni `styled_words` por separado para esas palabras. |

**Música de fondo (Suno):** Si en el servidor está definida la variable de entorno `SUNO_API_KEY`, el pipeline genera automáticamente una pista instrumental con Suno y la mezcla al 7% con la voz en el video final. No hace falta enviar ningún campo extra en el request; la duración se deduce del guion/overlays.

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

Con solo `script` y `avatar_ids` el pipeline genera el video y **aplica estilos por palabra de forma automática** (detección de palabras clave/impacto/script). No hace falta enviar `styled_words` ni `script_marked`.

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

### Ejemplo con estilos por palabra (`styled_words`)

```json
{
  "script": "Bienvenidos al evento. Hoy hablaremos de impacto.",
  "avatar_ids": ["avatar-id-heygen"],
  "styled_words": [
    { "word": "Bienvenidos", "style": "highlight" },
    { "word": "impacto", "style": "impact" }
  ]
}
```

### Ejemplo con guion marcado (`script_marked`)

En lugar de enviar `script` + `styled_words` a mano, puedes enviar un único texto con etiquetas; el parser extrae el texto plano y la lista de palabras con estilo.

```json
{
  "script_marked": "Hola a todos. [highlight]Esto es importante.[/highlight] Y esto es [impact]clave.[/impact]",
  "avatar_ids": ["avatar-id-heygen"]
}
```

El resultado es equivalente a `script: "Hola a todos. Esto es importante. Y esto es clave."` con `styled_words` para "Esto", "es", "importante", "clave" con los estilos indicados.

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
| `payload_json` | object | Payload completo: `script`, `avatar_ids`, `style`, `subtitle_style`, `styled_words`, `script_marked`, `audio_url`, `overlays`, `timeline`, `asset_urls`, `base_video_url`, `result_url`, etc. |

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
