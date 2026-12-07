"""dtranscript web API (FastAPI). Run: python app.py  ->  http://127.0.0.1:7860

Serves the JSON API the frontend/ (Next.js) app talks to. Gradio has been retired;
the extraction/Whisper/Claude-bridge pipeline in dtranscript/ is unchanged.
"""

from __future__ import annotations

import asyncio
import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from engine.core import (
    LANG_INSTRUCTIONS,
    OUTPUT_DIR,
    default_template,
    extract,
    list_templates,
    preferred_language,
    save_markdown,
)
from engine.llm import DEFAULT_PROFILE, PROFILE_CONFIG_DIRS
from engine.pipeline_v2 import engine as v2_engine
from engine.pipeline_v2.jobs import JobError, manager as v2_jobs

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





# --------------------------------------------------------------------------- #
# Pipeline v2: async, chunked, Metal-accelerated (whisper.cpp) jobs.
# Additive only — /api/extract above is untouched, v1's contract never changes under
# it. See PIPELINE_V2.md.
# --------------------------------------------------------------------------- #

class CreateJobRequest(BaseModel):
    url: str
    force_whisper: bool = False
    model_size: str = "small"
    chunk_seconds: float | None = None
    max_workers: int | None = None
    languages: list[str] | None = None


@app.get("/api/v2/config")
def v2_config():
    return {
        "whisper_cpp_available": v2_engine.is_available(),
        "model_sizes": list(v2_engine.MODEL_FILES),
    }


@app.post("/api/v2/jobs")
def v2_create_job(req: CreateJobRequest):
    job = v2_jobs.create(req.model_dump())
    return {"job_id": job.job_id}


@app.get("/api/v2/jobs")
def v2_list_jobs():
    return [job.progress().to_dict() for job in v2_jobs.list()]


@app.get("/api/v2/jobs/{job_id}")
def v2_get_job(job_id: str):
    try:
        return v2_jobs.get(job_id).progress().to_dict()
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/v2/jobs/{job_id}/stream")
async def v2_stream_job(job_id: str):
    try:
        job = v2_jobs.get(job_id)
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc

    async def events():
        last = None
        while True:
            snapshot = json.dumps(job.progress().to_dict())
            if snapshot != last:
                yield f"data: {snapshot}\n\n"
                last = snapshot
            if job.state in ("done", "error", "cancelled"):
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/v2/jobs/{job_id}/pause")
def v2_pause_job(job_id: str):
    try:
        return v2_jobs.pause(job_id).progress().to_dict()
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/v2/jobs/{job_id}/resume")
def v2_resume_job(job_id: str):
    try:
        return v2_jobs.resume(job_id).progress().to_dict()
    except JobError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/v2/jobs/{job_id}/cancel")
def v2_cancel_job(job_id: str):
    try:
        return v2_jobs.cancel(job_id).progress().to_dict()
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/v2/jobs/{job_id}/restart")
def v2_restart_job(job_id: str):
    try:
        job = v2_jobs.restart(job_id)
        return {"job_id": job.job_id}
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/v2/jobs/{job_id}/result")
def v2_job_result(job_id: str):
    try:
        job = v2_jobs.get(job_id)
    except JobError as exc:
        raise HTTPException(404, str(exc)) from exc
    transcript_path = job.dir / "transcript.json"
    if job.state != "done" or not transcript_path.exists():
        raise HTTPException(409, f"Job {job_id} is not done yet (state={job.state}).")
    data = json.loads(transcript_path.read_text())
    return {
        "title": job.video_meta.get("title"),
        "channel": job.video_meta.get("channel"),
        "source": data["source"],
        "segments": data["segments"],
        "file_name": job.output_file,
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
