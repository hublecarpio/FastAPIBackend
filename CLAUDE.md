# CLAUDE.md

Guía de contexto para Claude Code. Este archivo describe la arquitectura, convenciones y estado actual del repo para que Claude Code pueda trabajar con autonomía.

---

## 1. Resumen del proyecto

**Video Generator API** — servicio FastAPI (Python 3.11) para generar y manipular videos MP4 de forma programática. Pensado como motor para pipelines de creación de video cortos (estilo Reels/TikTok) con subtítulos karaoke, overlays, avatares (HeyGen), voz (ElevenLabs), imágenes (Gemini) y composición dinámica con FFmpeg `filter_complex`.

- **Lenguaje:** Python 3.11
- **Framework:** FastAPI + Uvicorn (puerto `5000`)
- **Video/audio:** MoviePy, FFmpeg, ImageMagick, pydub
- **IA:** OpenAI Whisper (karaoke), Google Gemini (imágenes), ElevenLabs (TTS), HeyGen (avatares), Suno (música)
- **Almacenamiento:** MinIO (S3-compatible), PostgreSQL (opcional, con fallback a archivo)
- **Deploy:** Docker / Docker Compose / Docker Swarm
- **Remote:** `https://github.com/hublecarpio/FastAPIBackend.git`
- **Branch activa:** `feature/event-render-engine`

---

## 2. Estructura del repo

```
api_videos_v2/
├── app/
│   ├── main.py                # API principal (~1586 líneas). Endpoints originales + registro de routers de engines
│   └── core/                  # database.py (PostgreSQL, opcional)
├── event_render_engine/       # Motor de composición con filter_complex
│   ├── endpoint.py            # POST /event_render/render_event_video/
│   ├── timeline_models.py     # Pydantic: RenderRequest, Timeline, Event
│   ├── event_renderer.py      # Orquestador del render
│   ├── ffmpeg_graph_builder.py # Construye el filter_complex
│   └── EXAMPLES.md
├── planner_engine/            # Planner: karaoke -> timeline + asset_prompts
│   ├── endpoint.py
│   ├── planner_llm.py         # Llama a LLM para decidir eventos
│   ├── timeline_builder.py
│   ├── heuristics.py
│   └── prompts.py
├── asset_engine/              # Genera imágenes con Gemini desde asset_prompts
│   ├── endpoint.py            # POST /asset/generate, GET /asset/jobs/{id}
│   ├── gemini_client.py
│   └── models.py
├── orchestrator_engine/       # Pipeline end-to-end (orquesta los engines)
│   ├── endpoint.py            # POST /orchestrator/...
│   ├── workflow_runner.py     # Secuencia karaoke -> planner -> asset -> event_render
│   ├── job_manager.py         # Estado de jobs asíncronos
│   ├── models.py
│   ├── config.py              # Validación de ENV (MinIO, HeyGen, Eleven)
│   ├── db_models.py           # SQLAlchemy: ApiUsage, etc.
│   ├── heygen_client.py
│   ├── eleven_client.py
│   ├── suno_client.py
│   ├── script_style.py
│   ├── auto_style_words.py
│   └── storage.py             # MinIO upload
├── usage_tracking.py          # record_usage() -> Postgres con fallback a JSONL
├── Dockerfile
├── docker-compose.yml
├── docker-compose.event-render.yml
├── requirements.txt
├── INTEGRATION_GUIDE.md       # Integración del event_render_engine
├── replit.md                  # Overview original del proyecto
└── CLAUDE.md                  # (este archivo)
```

`output/` y `temp/` se crean en runtime (están en `.gitignore`).

---

## 3. Cómo se ensambla la app

`app/main.py` define la app FastAPI con los endpoints "clásicos" (ver §4) y al final registra los routers de los engines en un patrón try/except para que un engine roto no tumbe toda la API:

```python
# app/main.py (final del archivo)
try:
    from event_render_engine.endpoint import router as event_render_router
    app.include_router(event_render_router)
except Exception as e:
    print(f"Event Render Engine not loaded: {e}", flush=True)

try:
    from planner_engine.endpoint import router as planner_router
    app.include_router(planner_router)
except Exception as e:
    print(f"Planner API not loaded: {e}", flush=True)

try:
    from asset_engine.endpoint import router as asset_router
    app.include_router(asset_router)
except Exception as e:
    print(f"Asset Engine not loaded: {e}", flush=True)

try:
    from orchestrator_engine.endpoint import router as orchestrator_router
    app.include_router(orchestrator_router)
except Exception as e:
    print(f"Orchestrator not loaded: {e}", flush=True)
```

**IMPORTANTE:** Si un engine no carga, los logs lo dicen pero la API sigue arriba. Siempre revisar stdout al arrancar.

---

## 4. Endpoints principales

### Core (`app/main.py`)
- `GET  /` — health check
- `GET  /videos/{filename}` — servir videos generados
- `POST /generate_video/` — combina imágenes + audio en un MP4
- `POST /concat_videos/` — concatena varios MP4 (async, job queue)
- `GET  /jobs/{job_id}` — estado de jobs del core
- `POST /split_audio/` — split inteligente por silencios
- `GET  /audios/{filename}` — servir audios
- `POST /generate_karaoke_subtitles/` — Whisper → overlays karaoke (modos `word` / `highlight`)

### Event Render (`/event_render/*`)
- `POST /event_render/render_event_video/` — composición dinámica con `filter_complex` (subtitles, image_overlay, blur_effect, color_filter)
- `GET  /event_render/jobs/{job_id}`
- `GET  /event_render/example_timeline/`
- `GET  /event_render/capabilities/`

### Asset (`/asset/*`)
- `POST /asset/generate` — genera imágenes con Gemini desde `asset_prompts`, sube a MinIO (async)
- `GET  /asset/jobs/{job_id}`

### Planner y Orchestrator
- Los routers `planner_engine` y `orchestrator_engine` exponen endpoints para la pipeline completa. Ver `planner_engine/endpoint.py` y `orchestrator_engine/endpoint.py`.

---

## 5. Pipeline end-to-end (mental model)

```
audio + script
   │
   ▼
/generate_karaoke_subtitles/   → palabras con timestamps + styled_words
   │
   ▼
planner_engine                 → timeline + asset_prompts (qué imagen por evento)
   │
   ▼
asset_engine                   → genera PNGs con Gemini, sube a MinIO, devuelve asset_urls
   │
   ▼
event_render_engine            → compone video final con filter_complex (avatar/base + overlays + subtítulos)
```

El **orchestrator** (pipeline end-to-end con HeyGen avatar + ElevenLabs TTS + Suno music + todo lo anterior) vive en `orchestrator_engine/workflow_runner.py`.

---

## 6. Variables de entorno

### Obligatorias para Orchestrator (`orchestrator_engine/config.py`):
- `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET`, `MINIO_PUBLIC_BASE_URL`
- `ELEVEN_API_KEY`, `HEYGEN_API_KEY`

### Opcionales:
- `MINIO_PUBLIC_INCLUDE_BUCKET` (default: `true`)
- `API_BASE_URL`
- `OPENAI_API_KEY` (Whisper karaoke + fallback en asset)
- `GEMINI_API_KEY` o `GOOGLE_API_KEY` (asset_engine)
- `ELEVEN_VOICE_ID`
- `EVENT_RENDER_FFMPEG_TIMEOUT` (default 1200s)
- `USAGE_LOG_DIR` (default `output`)
- `ASSET_OUTPUT_DIR` (default `output`)
- `DATABASE_URL` (Postgres opcional para `usage_tracking` y jobs; si no hay, fallback a JSONL)

El orchestrator **falla al arrancar** si faltan las obligatorias (lanza `OrchestratorConfigError`). Los demás engines degradan con mensaje.

---

## 7. Docker / ejecución local

### Local sin Docker
```bash
pip install -r requirements.txt
pip install google-genai  # no está en requirements.txt, se instala aparte en el Dockerfile
# exportar ENV vars (ver §6)
python -m uvicorn app.main:app --host 0.0.0.0 --port 5000
```

### Docker (básico)
```bash
docker compose up --build
# → http://localhost:5000
```

### Docker (event-render, en puerto 5001)
```bash
docker compose -f docker-compose.event-render.yml up
# → http://localhost:5001
```

La imagen se publica como `iamhuble/video-generator-api:latest` y tags como `:event-render`, `:v3-orchestrator-gemini-v2`.

**Dependencias del sistema (ya en el Dockerfile):** `ffmpeg`, `imagemagick`, `fonts-dejavu-core`, `libsm6`, `libxext6`, `libxrender-dev`, `libglib2.0-0`, `curl`.

---

## 8. Convenciones del proyecto

- **Idioma:** comentarios, docstrings y logs en español.
- **Arquitectura:** iterativa. Antes de cambios arquitecturales grandes, pedir confirmación al usuario.
- **Paradigma:** preferir funciones puras cuando tenga sentido.
- **Jobs asíncronos:** patrón consistente `POST` devuelve `job_id` → `GET /.../jobs/{job_id}` con estados `queued | downloading | processing | completed | failed`.
- **Archivos temporales:** siempre bajo `temp/<uuid>/` y limpiar al terminar.
- **Outputs:** siempre en `output/`, servidos vía `/videos/{filename}` o `/audios/{filename}`.
- **UUIDs:** para job_id y para sesiones temporales.
- **Error handling:** endpoints devuelven `HTTPException` con detalle claro; engines no deben tumbar la app al importarse (try/except en `main.py`).
- **Logging:** `print(..., flush=True)` en puntos críticos (startup) y `logging` estándar en el resto. `PYTHONUNBUFFERED=1` en Docker.
- **Commits:** estilo **Conventional Commits en español** (`feat:`, `fix:`, `feat(orchestrator):`, etc.). Ver `git log` para ejemplos.

---

## 9. Estado actual del repo (Abr 2026)

Branch: `feature/event-render-engine`.

**Commits locales por delante del remoto** (`origin/feature/event-render-engine` está en `a260e2c`). Los siguientes commits locales **NO están pusheados** al remoto:

- `11a97c6` fix(B-roll): timing al decir palabra clave + prompts por concepto
- `cc3956c` feat: integración Suno API para música de fondo al 7%
- `b784fa9` feat(orchestrator): fallback auto styled_words
- `3ea4e3a` feat: estilos por palabra (styled_words/script_marked) + Docker v3-orchestrator-gemini-v2
- `621d303` feat: plan assets-prompts-db-overlay
- `c751829` feat: primer frame con subtítulo
- `b45d93d` feat(orchestrator): subtitle personalization
- `7687cd8` fix: 12 transiciones (10s), event_render timeout 2h
- `f9bf285` feat: assets 1s, subtítulos centrados

**Para sincronizar en otra máquina:** primero hay que `git push` desde aquí, luego `git clone` / `git pull` en la otra.

### Working tree "sucio" (tracked)
Hay 17 archivos marcados como **`deleted`** en `git status` que **todavía son referenciados por el código** (`event_render_engine/endpoint.py` importa `timeline_models` y `event_renderer`; `app/main.py` importa `orchestrator_engine.endpoint`, etc.). **NO committearlos sin restaurar primero** o la app no levantará.

Para restaurar:
```bash
git checkout -- app/core/database.py docker-stack.yml \
  event_render_engine/event_renderer.py event_render_engine/ffmpeg_graph_builder.py event_render_engine/timeline_models.py \
  orchestrator_engine/ORCHESTRATOR_API.md orchestrator_engine/auto_style_words.py orchestrator_engine/endpoint.py \
  orchestrator_engine/job_manager.py orchestrator_engine/models.py orchestrator_engine/script_style.py \
  orchestrator_engine/suno_client.py orchestrator_engine/workflow_runner.py \
  planner_engine/endpoint.py planner_engine/models.py planner_engine/planner_llm.py planner_engine/timeline_builder.py
```

### Archivos untracked
- `usage_tracking.py` — nuevo, válido (ver §10).
- `udo systemctl status docker` — **basura** (typo de `sudo`, redirección accidental). Ignorar/borrar.

---

## 10. Archivos clave que Claude Code debería leer primero

Para ubicarse rápido:
1. `app/main.py` (endpoints core, registro de routers)
2. `event_render_engine/endpoint.py` + `timeline_models.py` (contrato de entrada del render)
3. `orchestrator_engine/workflow_runner.py` (pipeline end-to-end real)
4. `orchestrator_engine/config.py` (qué ENV hace falta)
5. `INTEGRATION_GUIDE.md` + `event_render_engine/EXAMPLES.md` (ejemplos JSON)
6. `Dockerfile` + `docker-compose*.yml` (runtime)

---

## 11. Gotchas / cosas que romper NO

- **No modificar `Dockerfile` sin avisar** si hay imágenes publicadas en producción.
- **No cambiar el contrato JSON** de `/generate_video/`, `/concat_videos/`, `/generate_karaoke_subtitles/` — hay workflows externos (n8n) dependiendo.
- **No tocar el patrón try/except** de registro de routers en `main.py`: es intencional para que un engine roto no tumbe el core.
- **MoviePy 1.0.3** es la versión fijada. Subir a 2.x rompe imports (`moviepy.editor`).
- **`av<13.0`** está fijado por compatibilidad con `imageio[pyav]`.
- **ImageMagick policy**: el Dockerfile parchea `/etc/ImageMagick-6/policy.xml` para permitir lectura/escritura de `@*`. Sin eso, MoviePy no puede generar `TextClip`.
- **FFmpeg timeout**: `EVENT_RENDER_FFMPEG_TIMEOUT` hay que subirlo (1200-7200s) para videos largos con muchos overlays.
- **Rutas**: MinIO, `output/`, `temp/`, `attached_assets/` son todas relativas al WORKDIR (`/app` en Docker).

---

## 12. Workflow sugerido para cambios

1. Leer `CLAUDE.md`, `replit.md` e `INTEGRATION_GUIDE.md`.
2. Identificar el engine afectado (core / event_render / planner / asset / orchestrator).
3. Cambios aislados dentro de su carpeta; evitar acoplar engines.
4. Probar local con `uvicorn` o `docker compose`.
5. Commit con Conventional Commits en español.
6. Avisar si hay cambios que requieran rebuild de imagen Docker.
