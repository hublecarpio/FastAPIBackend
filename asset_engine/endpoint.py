"""
Asset Engine: POST /asset/generate
Genera imagenes desde asset_prompts (Gemini) y guarda en output; devuelve asset_urls.
"""

import os
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .models import GenerateAssetsRequest, GenerateAssetsResponse
from .gemini_client import generate_image


router = APIRouter(prefix="/asset", tags=["Asset Engine"])

OUTPUT_DIR = Path(os.environ.get("ASSET_OUTPUT_DIR", "output"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


@router.post("/generate", response_model=GenerateAssetsResponse)
def generate_assets(request: GenerateAssetsRequest):
    """
    Por cada asset_prompt llama a Gemini para generar una imagen, la guarda en
    output con nombre unico (uuid) y devuelve asset_urls en el mismo orden
    (paths relativos /videos/{filename} para usar con event_render).

    Errores por imagen se manejan individualmente: las fallidas devuelven
    cadena vacia en ese indice y se incluyen en 'errors'.
    """
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="GEMINI_API_KEY o GOOGLE_API_KEY no configurado",
        )

    asset_urls = []
    errors = []

    for i, item in enumerate(request.asset_prompts):
        try:
            png_bytes = generate_image(item.prompt, api_key=api_key)
            if not png_bytes or len(png_bytes) < 100:
                raise RuntimeError("Imagen generada vacia o invalida")

            filename = f"asset_{uuid.uuid4().hex[:12]}.png"
            path = OUTPUT_DIR / filename
            path.write_bytes(png_bytes)

            asset_urls.append(f"/videos/{filename}")
        except Exception as e:
            asset_urls.append("")
            errors.append({
                "index": i,
                "prompt": item.prompt[:80],
                "error": str(e),
            })

    if not any(asset_urls):
        raise HTTPException(
            status_code=502,
            detail="No se pudo generar ninguna imagen",
        )

    return GenerateAssetsResponse(asset_urls=asset_urls, errors=errors)
