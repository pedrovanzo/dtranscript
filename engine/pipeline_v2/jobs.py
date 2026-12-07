"""The async job layer: this is what actually fixes v1's hard-timeout failure mode,
independent of which transcription engine is used — even a fast engine can run long on
a long enough video. One blocking request became a job with a state machine, on-disk
checkpoints per chunk, and pause/resume/cancel/restart.

State machine: queued -> running -> (paused <-> running) -> done | error | cancelled.

Persistence is a plain JSON manifest per job under JOBS_DIR (gitignored) — no database,
consistent with the rest of this project (`settings.md` is a markdown file; there's no
DB anywhere in dtranscript today). A crash or process restart can still resume a job:
`resume()` re-reads the manifest and only re-dispatches chunks not already marked done.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from engine.core import render_markdown, save_markdown
from engine.youtube import Segment, Transcript, canonical_url, fetch_captions, fetch_metadata, parse_video_id
from engine.pipeline_v2 import chunking, engine, preflight
from engine.pipeline_v2.progress import ProgressEvent

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
JOBS_DIR = Path(os.getenv("DTRANSCRIPT_JOBS_DIR") or (REPO_ROOT / ".jobs"))


class JobError(RuntimeError):
    pass


class JobCancelled(RuntimeError):
    """Raised (and caught in _run_job) to unwind out of whatever step was running —
    network call, decode, subprocess — when a job's cancel button is pressed. Every
    long-running step below (captions fetch is the one exception: that library has no
    cancellation hook, but it also resolves in well under a second, see PIPELINE_V2.md)
    takes a `checkpoint` callback so Cancel actually interrupts it, instead of v1's
    client-side-only cancel, which can't stop anything already running server-side."""


def _now() -> float:
    return time.time()


def _checkpoint(job: "Job"):
    """Call periodically from any long-running step. Blocks while paused, raises
    JobCancelled once cancelled. Pausing mid-network-download just idles the
    connection in place — fine for a short pause, but a long one may time out and
    need a resume/retry rather than a clean continuation."""
    def check():
        while job.pause_event.is_set() and not job.cancel_event.is_set():
            if job.state != "paused":
                job.state = "paused"
                job._save()
            time.sleep(0.2)
        if job.cancel_event.is_set():
            raise JobCancelled()
        if job.state == "paused":
            job.state = "running"
    return check


class Job:
    """In-memory view of one job, backed by `<JOBS_DIR>/<job_id>/manifest.json`."""

    def __init__(self, job_id: str, params: dict):
        self.job_id = job_id
        self.params = params
        self.dir = JOBS_DIR / job_id
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "chunks").mkdir(exist_ok=True)
        (self.dir / "audio").mkdir(exist_ok=True)

        self.lock = threading.RLock()
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()
        self.thread: threading.Thread | None = None

        self.state = "queued"
        self.plan: preflight.Plan | None = None
        self.resolved_source = ""
        self.video_meta: dict = {}
        self.chunks: list[dict] = []  # [{index, start, end, status, error}]
        self.claude_usage = None
        self.output_file: str | None = None
        self.error: str | None = None
        self.created_at = _now()
        self.started_at: float | None = None
        self.finished_at: float | None = None

        self._save()

    # --- persistence ---------------------------------------------------

    def _manifest_path(self) -> Path:
        return self.dir / "manifest.json"

    def _save(self) -> None:
        # Multiple chunk-worker threads call this concurrently (jobs.py's do_chunk
        # updates status then saves); without the lock they'd race on the same tmp
        # path and could corrupt or drop an update.
        with self.lock:
            manifest = {
                "job_id": self.job_id,
                "params": self.params,
                "state": self.state,
                "plan": asdict(self.plan) if self.plan else None,
                "resolved_source": self.resolved_source,
                "video_meta": self.video_meta,
                "chunks": self.chunks,
                "output_file": self.output_file,
                "error": self.error,
                "created_at": self.created_at,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
            }
            tmp = self._manifest_path().with_suffix(".json.tmp")
            tmp.write_text(json.dumps(manifest, indent=2))
            tmp.replace(self._manifest_path())

    @classmethod
    def load(cls, job_id: str) -> "Job":
        manifest_path = JOBS_DIR / job_id / "manifest.json"
        if not manifest_path.exists():
            raise JobError(f"No such job: {job_id}")
        data = json.loads(manifest_path.read_text())
        job = cls.__new__(cls)
        job.job_id = data["job_id"]
        job.params = data["params"]
        job.dir = JOBS_DIR / job_id
        job.lock = threading.RLock()
        job.pause_event = threading.Event()
        job.cancel_event = threading.Event()
        job.thread = None
        job.state = data["state"]
        job.plan = preflight.Plan(**data["plan"]) if data["plan"] else None
        job.resolved_source = data["resolved_source"]
        job.video_meta = data["video_meta"]
        job.chunks = data["chunks"]
        job.claude_usage = None
        job.output_file = data.get("output_file")
        job.error = data["error"]
        job.created_at = data["created_at"]
        job.started_at = data["started_at"]
        job.finished_at = data["finished_at"]
        return job

    # --- progress --------------------------------------------------------

    def progress(self) -> ProgressEvent:
        with self.lock:
            done = [c for c in self.chunks if c["status"] == "done"]
            failed = [c["index"] for c in self.chunks if c["status"] == "error"]
            in_flight = [c["index"] for c in self.chunks if c["status"] == "running"]
            seconds_processed = sum(c["end"] - c["start"] for c in done)
            seconds_total = self.plan.chunk_seconds * self.plan.chunk_count if self.plan else 0.0
            if self.chunks:
                seconds_total = self.chunks[-1]["end"]
            elapsed = (self.finished_at or _now()) - (self.started_at or _now())
            remaining = None
            if self.plan and len(done) > 0 and seconds_total > 0:
                rate = elapsed / max(seconds_processed, 1e-6)
                remaining = max(0.0, (seconds_total - seconds_processed) * rate)
            return ProgressEvent(
                job_id=self.job_id,
                state=self.state,  # type: ignore[arg-type]
                plan=self.plan or preflight.plan_captions(),
                resolved_source=self.resolved_source,
                chunks_total=len(self.chunks),
                chunks_done=len(done),
                chunks_in_flight=in_flight,
                chunks_failed=failed,
                chunks=list(self.chunks),
                seconds_processed=seconds_processed,
                seconds_total=seconds_total,
                elapsed_wall_seconds=elapsed,
                estimated_remaining_seconds=remaining,
                workers_active=len(in_flight),
                claude_usage=self.claude_usage,
                error=self.error,
            )


class JobManager:
    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        JOBS_DIR.mkdir(exist_ok=True)

    def create(self, params: dict) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(job_id, params)
        with self._lock:
            self._jobs[job_id] = job
        self._spawn(job)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job:
            return job
        job = Job.load(job_id)  # survives a process restart
        with self._lock:
            self._jobs[job_id] = job
        return job

    def list(self) -> list[Job]:
        ids = {p.name for p in JOBS_DIR.iterdir() if p.is_dir()} if JOBS_DIR.exists() else set()
        with self._lock:
            ids |= set(self._jobs)
        return sorted((self.get(i) for i in ids), key=lambda j: j.created_at, reverse=True)

    def pause(self, job_id: str) -> Job:
        job = self.get(job_id)
        job.pause_event.set()
        return job

    def resume(self, job_id: str) -> Job:
        job = self.get(job_id)
        job.pause_event.clear()
        job.cancel_event.clear()
        if job.state in ("done", "cancelled"):
            raise JobError(f"Job {job_id} is {job.state}; use restart instead of resume.")
        if not (job.thread and job.thread.is_alive()):
            self._spawn(job)
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        job.cancel_event.set()
        job.pause_event.clear()
        return job

    def restart(self, job_id: str) -> Job:
        """Restart from scratch: a brand-new job id with the same params. Deliberately
        distinct from resume() — this throws away any already-transcribed chunks,
        which is the whole point checkpointing exists to avoid doing by accident."""
        old = self.get(job_id)
        return self.create(dict(old.params))

    def _spawn(self, job: Job) -> None:
        thread = threading.Thread(target=_run_job, args=(job,), daemon=True)
        job.thread = thread
        thread.start()


def _run_job(job: Job) -> None:
    try:
        job.started_at = job.started_at or _now()
        job.state = "running"
        job._save()

        video_id = parse_video_id(job.params["url"])
        if not job.video_meta:
            job.video_meta = fetch_metadata(video_id) or {}
            job.video_meta["video_id"] = video_id
            job._save()

        checkpoint = _checkpoint(job)
        checkpoint()

        if not job.params.get("force_whisper") and not job.chunks:
            try:
                segments, lang = fetch_captions(video_id, job.params.get("languages") or ["pt", "pt-BR", "en"])
                _finish_with_transcript(job, segments, f"captions:{lang}", language=lang)
                return
            except JobCancelled:
                raise
            except Exception:
                pass  # fall through to whisper_cpp

        _run_whisper_cpp(job, video_id, checkpoint)
    except JobCancelled:
        job.state = "cancelled"
        job.finished_at = _now()
        job._save()
    except Exception as exc:
        job.state = "error"
        job.error = f"{type(exc).__name__}: {exc}"
        job.finished_at = _now()
        job._save()


class DownloadIntegrityError(RuntimeError):
    pass


def _check_download_integrity(job: Job, src_path: Path) -> None:
    """A slow/unstable connection can make yt-dlp return a short file without raising
    an error — observed directly against this project's own motivating video: 769s
    downloaded for a video whose metadata reported 3606s. Nothing upstream catches
    this, so without this check the job would silently transcribe 1/5 of the audio
    and report success. Tolerance is generous (5%, 15s floor) since container-reported
    durations can legitimately differ slightly from metadata (rounding, muxer overhead)."""
    expected = job.video_meta.get("duration")
    if not expected:
        return  # nothing to compare against
    actual = chunking.probe_duration(src_path)
    tolerance = max(15.0, 0.05 * expected)
    if actual < expected - tolerance:
        # Delete it — otherwise a plain Resume (not blocked for an "error" state) would
        # just find this same truncated file still sitting there and fail identically
        # forever, never re-downloading.
        src_path.unlink(missing_ok=True)
        raise DownloadIntegrityError(
            f"Downloaded audio is only {actual:.0f}s but the video reports {expected:.0f}s — "
            f"looks like an interrupted/truncated download, not a real transcript. "
            f"Use Restart to try again."
        )


def _run_whisper_cpp(job: Job, video_id: str, checkpoint) -> None:
    from yt_dlp import YoutubeDL

    audio_dir = job.dir / "audio"
    existing = list(audio_dir.glob("source.*"))
    if existing:
        src_path = existing[0]
    else:
        def progress_hook(_d):
            checkpoint()

        opts = {
            "quiet": True, "no_warnings": True, "noprogress": True,
            "format": "bestaudio/best", "outtmpl": str(audio_dir / "source.%(ext)s"),
            "progress_hooks": [progress_hook],
        }
        with YoutubeDL(opts) as ydl:
            ydl.download([canonical_url(video_id)])
        src_path = next(audio_dir.glob("source.*"))

    checkpoint()
    _check_download_integrity(job, src_path)

    if not job.plan:
        duration = job.video_meta.get("duration") or 0
        job.plan = preflight.plan_whisper_cpp(
            duration_seconds=duration,
            model_size=job.params.get("model_size") or "small",
            chunk_seconds=job.params.get("chunk_seconds") or preflight.DEFAULT_CHUNK_SECONDS,
            max_workers=job.params.get("max_workers"),
        )
        job.resolved_source = f"whisper_cpp:{job.plan.model_size} (Metal)"
        job._save()

    chunks_dir = job.dir / "chunks"
    wav_chunks = sorted(chunks_dir.glob("chunk_*.wav"))
    if not wav_chunks:
        wav_chunks = chunking.chunk_audio(
            src_path, chunks_dir, target_chunk_seconds=job.plan.chunk_seconds, check=checkpoint,
        )
        job.chunks = [
            {"index": c.index, "start": c.start, "end": c.end, "status": "pending", "error": None}
            for c in wav_chunks
        ]
        job._save()
    else:
        wav_chunks = [
            chunking.Chunk(index=c["index"], start=c["start"], end=c["end"], path=chunks_dir / f"chunk_{c['index']:04d}.wav")
            for c in job.chunks
        ]

    pending = [c for c in wav_chunks if job.chunks[c.index]["status"] not in ("done",)]
    threads_per_worker = max(1, (os.cpu_count() or 4) // max(1, job.plan.workers))

    def do_chunk(chunk: chunking.Chunk):
        if job.pause_event.is_set() and not job.cancel_event.is_set():
            job.state = "paused"
            job._save()
        while job.pause_event.is_set() and not job.cancel_event.is_set():
            time.sleep(0.2)
        if job.cancel_event.is_set():
            return chunk.index, None, "cancelled"
        if job.state == "paused":
            job.state = "running"
        job.chunks[chunk.index]["status"] = "running"
        job._save()
        try:
            segments, detected_language = engine.transcribe_wav(
                chunk.path, job.plan.model_size, threads=threads_per_worker,
                should_cancel=job.cancel_event.is_set,
            )
            (job.dir / "chunks" / f"chunk_{chunk.index:04d}.json").write_text(
                json.dumps({
                    "language": detected_language,
                    "segments": [{"start": s.start, "text": s.text} for s in segments],
                })
            )
            return chunk.index, segments, None
        except engine.WhisperCppError as exc:
            if str(exc) == "cancelled":
                return chunk.index, None, "cancelled"
            return chunk.index, None, f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            return chunk.index, None, f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=job.plan.workers) as pool:
        futures = {pool.submit(do_chunk, c): c for c in pending}
        for future in as_completed(futures):
            index, _segments, err = future.result()
            with job.lock:
                if err == "cancelled":
                    job.chunks[index]["status"] = "pending"
                elif err:
                    job.chunks[index]["status"] = "error"
                    job.chunks[index]["error"] = err
                else:
                    job.chunks[index]["status"] = "done"
                job._save()

    if job.cancel_event.is_set():
        job.state = "cancelled"
        job.finished_at = _now()
        job._save()
        return

    if any(c["status"] == "error" for c in job.chunks):
        job.state = "error"
        job.error = "One or more chunks failed; resume to retry just those."
        job._save()
        return

    all_segments: list[Segment] = []
    detected_language = None
    for c in sorted(job.chunks, key=lambda c: c["index"]):
        data = json.loads((job.dir / "chunks" / f"chunk_{c['index']:04d}.json").read_text())
        detected_language = detected_language or data.get("language")
        for item in data["segments"]:
            all_segments.append(Segment(start=item["start"] + c["start"], text=item["text"]))

    _finish_with_transcript(job, all_segments, job.resolved_source, language=detected_language)


def _finish_with_transcript(job: Job, segments: list[Segment], source: str, language: str | None = None) -> None:
    transcript = Transcript(
        video_id=job.video_meta.get("video_id", ""),
        url=canonical_url(job.video_meta.get("video_id", "")),
        segments=segments,
        source=source,
        # The actually-resolved language (caption track's own language, or what
        # whisper.cpp detected) — not job.video_meta's declared language, which can be
        # wrong (e.g. an uploader's channel-default setting, not what's spoken).
        language=language,
        meta=job.video_meta,
    )
    (job.dir / "transcript.json").write_text(
        json.dumps({"source": source, "segments": [{"start": s.start, "text": s.text} for s in segments]})
    )
    # Reuses v1's own render_markdown/save_markdown — identical file shape/frontmatter
    # to v1's output/*.md, same OUTPUT_DIR, same /api/output/{filename} download route.
    # v2 produces transcripts only (no Claude summary step yet), so mode is always "raw".
    markdown = render_markdown(transcript, mode="raw", timestamps=False)
    output_path = save_markdown(transcript, markdown, mode="raw")
    job.output_file = output_path.name
    job.resolved_source = source
    job.state = "done"
    job.finished_at = _now()
    job._save()


manager = JobManager()
