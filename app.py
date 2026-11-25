"""dtranscript web API (FastAPI). Run: python app.py  ->  http://127.0.0.1:7860

Serves the JSON API the frontend/ (Next.js) app talks to. Gradio has been retired;
the extraction/Whisper/Claude-bridge pipeline in dtranscript/ is unchanged.
"""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from dtranscript.core import (
    LANG_INSTRUCTIONS,
    OUTPUT_DIR,
    default_template,
    extract,
    list_templates,
    preferred_language,
    save_markdown,
)
from dtranscript.llm import DEFAULT_PROFILE, PROFILE_CONFIG_DIRS

MODELS = ["cli-default", "sonnet", "opus", "haiku"]
WHISPER_SIZES = ["tiny", "base", "small", "medium", "large-v3"]

app = FastAPI(title="dtranscript")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ExtractRequest(BaseModel):
    url: str
    mode: str = "both"
    template: str | None = None
    language: str | None = None
    model: str = "cli-default"
    profile: str = DEFAULT_PROFILE
    timestamps: bool = False
    append_transcript: bool = True
    force_whisper: bool = False
    whisper_size: str | None = None


@app.get("/api/config")
def config():
    return {
        "modes": ["raw", "summary", "both"],
        "templates": list_templates(),
        "languages": list(LANG_INSTRUCTIONS),
        "models": MODELS,
        "profiles": list(PROFILE_CONFIG_DIRS),
        "whisper_sizes": WHISPER_SIZES,
        "defaults": {
            "mode": "both",
            "template": default_template(),
            "language": preferred_language(),
            "model": "cli-default",
            "profile": DEFAULT_PROFILE,
            "timestamps": False,
            "append_transcript": True,
            "force_whisper": False,
            "whisper_size": os.getenv("DTRANSCRIPT_WHISPER_MODEL", "small"),
        },
    }


@app.post("/api/extract")
def api_extract(req: ExtractRequest):
    if req.mode in ("summary", "both") and not req.template:
        raise HTTPException(400, f"template is required when mode={req.mode!r}")

    model = None if req.model == "cli-default" else req.model
    language = req.language or preferred_language()

    try:
        result = extract(
            req.url,
            req.mode,
            template=req.template,
            language=language,
            model=model,
            profile=req.profile,
            timestamps=req.timestamps,
            append_transcript=req.append_transcript,
            force_whisper=req.force_whisper,
            whisper_size=req.whisper_size,
        )
    except Exception as exc:
        raise HTTPException(500, f"{type(exc).__name__}: {exc}") from exc

    t = result["transcript"]
    path = save_markdown(t, result["markdown"], req.mode, req.template)
    usage = result["usage"]

    return {
        "title": t.title,
        "markdown": result["markdown"],
        "file_name": path.name,
        "usage": None if usage is None else {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_input_tokens": usage.cache_read_input_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens,
            "cost_usd": usage.cost_usd,
        },
    }


@app.get("/api/output/{filename}")
def get_output_file(filename: str):
    if "/" in filename or "\\" in filename or filename in (".", ".."):
        raise HTTPException(400, "invalid filename")
    path = OUTPUT_DIR / filename
    if not path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(path, filename=filename, media_type="text/markdown")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.getenv("DTRANSCRIPT_HOST", "127.0.0.1"),
        port=int(os.getenv("DTRANSCRIPT_PORT", "7860")),
    )
