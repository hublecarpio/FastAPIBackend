FROM python:3.11-slim

WORKDIR /app

# Evitar fallos silenciosos: salida sin buffer para ver logs y tracebacks
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    imagemagick \
    fonts-dejavu-core \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN sed -i 's/rights="none" pattern="@\*"/rights="read|write" pattern="@*"/' /etc/ImageMagick-6/policy.xml 2>/dev/null || true

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir google-genai

COPY app/ ./app/
COPY event_render_engine/ ./event_render_engine/
COPY planner_engine/ ./planner_engine/
COPY asset_engine/ ./asset_engine/
COPY orchestrator_engine/ ./orchestrator_engine/

RUN mkdir -p output temp

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:5000/ || exit 1

# -u = unbuffered; ver traceback completo si falla al importar
CMD ["python", "-u", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "5000"]
