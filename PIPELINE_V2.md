# Pipeline v2 — async, chunked, Metal-accelerated extraction

Status: **implemented**, see "Status: implemented" section below. Written 2026-12-04.

## Why

The current pipeline (`engine/youtube.py` + `engine/core.py`, "v1" from here on)
has one structural weak point: when a video has no usable captions, it falls back to
`faster-whisper` running **CPU-only, single-job-at-a-time**. Wall time scales ~linearly
with audio duration, and a long video (a 60-minute livestream VOD with captions disabled
is the case that surfaced this) can run past the web UI's hard subprocess timeout
(`viewer/lib/extract.ts` on the dmemory side, 10 minutes) before it finishes — not because
anything crashed, just because it's still working. Livestream VODs are the worst case:
they skew long, and auto-captions are less reliable on them than on regular uploads.

Three separate problems, previously diagnosed in conversation, are being fixed together here:

1. **Decoding is sequential over time.** `faster-whisper`'s CPU backend (`ctranslate2`)
   parallelizes the *math inside* one chunk (intra-op), not *across* chunks. More cores
   barely help past ~2-4 threads. The audio timeline itself is never split.
2. **No checkpointing.** One synchronous call, start to finish. A timeout or crash at
   minute 55 of 60 loses everything.
3. **No GPU use on Apple Silicon.** `ctranslate2` only accelerates via CPU or CUDA — it has
   no Metal backend, so on this machine (M1 Pro, 8 cores) the GPU sits idle the entire time.

## Scope for this round

- **dtranscript only.** dmemory's "Extract video" ritual (`scripts/extract-video.mjs`,
  `rituals.md`) keeps talking to the v1 `extract` CLI subcommand, untouched, until this is
  working the way it's meant to. dmemory gets wired to v2 in a later, separate round.
- **v1 pipeline is preserved, not replaced.** Everything in `engine/youtube.py` and
  `engine/core.py`'s `extract()`/`get_transcript()` stays exactly as it is and remains
  the default. v2 lives in its own new module and is opt-in (a flag/engine choice), so the
  existing CLI contract that dmemory depends on never changes under it.
- Free/open-source only — no paid transcription API. Everything proposed below is a local,
  free, OSS tool: `youtube_transcript_api`, `yt-dlp`, `whisper.cpp`, `PyAV`, `ffmpeg`-free
  chunking (see below), Python stdlib concurrency.

## Architecture

### New module: `engine/pipeline_v2/`

A new package, sitting next to `youtube.py`/`core.py`, not inside them:

```
engine/pipeline_v2/
  __init__.py
  preflight.py    # duration-aware planning, before any heavy work starts
  chunking.py     # splits audio into independent, silence-aligned segments
  engine.py       # whisper.cpp (Metal) wrapper, same Segment/Transcript shape as v1
  jobs.py         # JobManager: state machine, checkpointing, pause/resume/cancel
  progress.py     # the progress-event schema shared by jobs.py, app.py and the UI
```

`engine.py` reuses the existing `Segment`/`Transcript` dataclasses from `youtube.py`
(imported, not duplicated) so v2's output slots into `core.py`'s `render_markdown()`
unchanged.

### `preflight.py` — decide the strategy before committing to it

`yt-dlp` metadata (title, channel, **duration**) is already fetched for free before any
heavy work in v1 (`fetch_metadata()`). v2 reuses that and, if duration crosses a
threshold, returns a `Plan` instead of silently plowing ahead:

```python
@dataclass
class Plan:
    engine: Literal["captions", "whisper_cpp"]
    chunk_count: int          # 1 if no chunking needed
    model_size: str
    workers: int              # degree of parallelism
    estimated_seconds: float  # rough wall-time estimate
```

Chunk count and worker count are derived from duration and `os.cpu_count()` (default:
leave one core free for the OS/other work). The UI shows this plan and lets the user
confirm or override it (chunk size, model size) before the job actually starts — no more
finding out the hard way 10 minutes in.

### `chunking.py` — split without adding a new dependency

Constraint worth calling out: the README's current claim — "you don't need ffmpeg,
faster-whisper decodes through PyAV" — should stay true. So chunking is done by decoding
with **PyAV** (already a pinned dependency, `av<19`) and writing fixed-size or
silence-aligned 16kHz mono WAV segments directly, rather than shelling out to an `ffmpeg`
binary. `whisper.cpp`'s CLI expects exactly that format (16kHz, mono, 16-bit PCM WAV), so
this also does the format conversion `engine.py` needs as a side effect.

Splitting should align to silence/VAD boundaries where possible (reuse the same
`vad_filter` idea v1 already applies in `_run_whisper`) so chunks don't cut mid-word —
pure fixed-length splitting is the fallback if that's too slow to compute up front.

### `engine.py` — whisper.cpp with Metal

`whisper.cpp` (installable via `brew install whisper.cpp`, confirmed available, not yet
installed on this machine) has a Metal backend for Apple Silicon that `ctranslate2` lacks.
Two integration options, to decide during implementation rather than here:

- Shell out to the compiled `whisper-cli` binary per chunk (mirrors the existing
  subprocess style already used in `engine/llm.py` for the `claude` CLI — consistent
  with this project's existing conventions).
- Use `pywhispercpp` (Python bindings) for tighter in-process integration and
  per-segment callbacks instead of parsing CLI output.

Leaning CLI-binary-first since it matches `llm.py`'s existing pattern and is easiest to
swap out later if it doesn't perform well enough.

### `jobs.py` — the actual async/checkpoint/control layer

This is the part that fixes problems (2) and the UI's hard-timeout failure mode, and it
matters **independent of which transcription engine is used** — even a fast engine can run
long on a long enough video.

- **State machine**: `queued → running → (paused ⇄ running) → done | error | cancelled`.
- **Checkpointing**: each finished chunk's transcript is written to disk immediately
  (`.jobs/<job_id>/chunks/<n>.json`) plus a `manifest.json` with job params and per-chunk
  status. A crash, timeout, or explicit pause loses nothing already completed.
- **Pause**: a flag/event checked between chunk dispatches (and ideally checked inside
  `engine.py`'s per-chunk loop too, if whisper.cpp supports a cancellation hook) — in-flight
  chunks finish, no new ones start.
- **Resume**: re-reads `manifest.json`, re-dispatches only the chunks not yet marked done —
  works even after a full process restart, not just an in-memory pause.
- **Restart**: two distinct, separately-exposed actions worth keeping apart —
  "restart from scratch" (wipe the job dir, start over) vs. "resume" (above). Conflating
  them would throw away checkpointing's entire point.
- **Cancel**: stop dispatching, kill any in-flight worker processes, mark the job
  `cancelled`. (The v1 UI's current "Cancel" is client-side only and explicitly warns that
  the backend keeps running — `frontend/app/page.tsx`'s cancel message. v2's cancel is real.)
- Job store is a plain JSON file per job under a new, gitignored `.jobs/` directory — no
  database, consistent with this project's existing "no infra" simplicity
  (`settings.md` is a markdown file; there's no DB anywhere in this codebase today).

### `progress.py` — what the UI needs to show

A single event shape, emitted on every state change, that both the SSE stream and a
polled snapshot use:

```python
@dataclass
class ProgressEvent:
    job_id: str
    state: str                     # queued | running | paused | done | error | cancelled
    plan: Plan
    resolved_source: str            # "captions:pt" | "whisper_cpp:small (Metal)" | ...
    chunks_total: int
    chunks_done: int
    chunks_in_flight: list[int]
    chunks_failed: list[int]
    seconds_processed: float        # of audio, not wall-clock
    seconds_total: float
    elapsed_wall_seconds: float
    estimated_remaining_seconds: float | None
    workers_active: int
    claude_usage: Usage | None      # once/if the analysis phase starts
    error: str | None
```

This is deliberately "inform as much as possible" per the ask — every field here answers
a concrete question a user or an LLM reading job status would otherwise have to guess at.

### `app.py` (FastAPI) — new endpoints, additive

The existing `/api/extract` (blocking, v1) stays exactly as it is. New, separate routes:

| Route | Method | Purpose |
|---|---|---|
| `/api/v2/jobs` | POST | Create a job. Returns `{job_id, plan}` immediately (202) — work starts in the background, request does not block. |
| `/api/v2/jobs` | GET | List recent/active jobs. |
| `/api/v2/jobs/{id}` | GET | One-shot status snapshot (polling fallback). |
| `/api/v2/jobs/{id}/stream` | GET | Server-Sent Events stream of `ProgressEvent`s — push, not poll. |
| `/api/v2/jobs/{id}/pause` | POST | |
| `/api/v2/jobs/{id}/resume` | POST | |
| `/api/v2/jobs/{id}/cancel` | POST | |
| `/api/v2/jobs/{id}/restart` | POST | Restart from scratch (see jobs.py note above). |

SSE over WebSocket: this is one-way (server → client) progress reporting, nothing the
client needs to push back mid-stream beyond the separate control POSTs above, so SSE is
the simpler fit.

### Frontend

A separate v2 surface (e.g. a `/v2` route, or a pipeline toggle on the existing page) so
the current v1 UI isn't disturbed. Needs, concretely:

- **Real progress bar** driven by the SSE stream — overall %, not the current static
  three-phase pulse (`components/phase-list.tsx`, which explicitly only pulses as a group
  because "there's no live progress signal from the backend" — v2 removes that constraint).
- **Per-chunk view**: a grid/list, one cell per chunk, color-coded by status
  (pending/running/done/error), so it's visible at a glance which part of the video is
  processed and which isn't.
- **Info panel** surfacing every field in `ProgressEvent`: resolved source (captions vs.
  whisper.cpp), device/backend in use, model size, duration vs. seconds processed, elapsed
  time, estimated remaining time, active worker count, Claude token usage once that phase
  starts, and any per-chunk errors.
- **Controls**: Pause, Resume, Cancel, Restart-from-scratch — four distinct buttons, not
  one overloaded "stop" button, since pause/resume/restart are semantically different
  (see jobs.py).
- **Survives refresh**: since the job now lives server-side with an id (unlike v1's
  single blocking `fetch()`), the UI should persist the last job id (e.g. `localStorage`)
  and reconnect to its SSE stream on load — a real gap in v1 that v2 should not inherit.

## Rollout order

1. `preflight.py` + `chunking.py` + `engine.py`, CLI-testable in isolation (a throwaway
   script, no FastAPI/UI yet) — verified directly against the video that started this
   (`logo9XdRtkY`, captions disabled, ~60 min).
2. `jobs.py` + checkpointing + persistence, still driven from a script/CLI — verifies the
   state machine (pause/resume/restart/cancel) works before any HTTP layer sits on top.
3. `app.py` v2 endpoints (job CRUD + SSE).
4. Frontend v2 UI (progress, per-chunk view, info panel, controls).
5. **Out of scope for this round**: wiring dmemory's "Extract video" ritual to v2.

## Status: implemented

Stages 1-4 are built: `engine/pipeline_v2/{chunking,engine,preflight,jobs,progress}.py`,
the `/api/v2/...` routes in `app.py`, and the `/v2` frontend page. v1 is untouched.

### Decisions settled during implementation

- **`whisper.cpp` integration**: CLI binary (`whisper-cli`), not `pywhispercpp` —
  matches `llm.py`'s existing subprocess style, confirmed working with Metal
  (`ggml_metal_init` in its stderr output) against the real test video.
- **Metal concurrency — measured, not assumed.** Two 300s synthetic-audio chunks via
  `whisper-cli` (small model, Metal, `-t 4`, M1 Pro):
  - 1 chunk alone: 26.96s wall (~11.1x realtime)
  - 2 chunks concurrently: 46.76s wall for both — i.e. ~1.15x the throughput of one
    chunk alone, not ~2x. Metal is a single shared GPU; going from 1 to 2 concurrent
    whisper-cli processes buys only ~15% more throughput.

  Consequence: `preflight.py` caps default worker count at **2** regardless of CPU
  core count (`DEFAULT_MAX_WORKERS`), rather than `cpu_count() - 1` as originally
  guessed — there's no evidence more workers help, and this is a real bottleneck, not
  a conservative placeholder. `max_workers` is still a free override for further
  experimentation (3+ workers is untested, not disproven). The real value of chunking
  here is checkpointing and progress granularity more than parallelism — a smaller,
  real concurrency bonus rides on top, not the primary win.
- Default chunk length: 5 minutes (`DEFAULT_CHUNK_SECONDS`) — fine-grained enough for
  progress/checkpointing without excessive per-chunk process-spawn overhead.
- `.jobs/` retention: no auto-prune yet — left as manual cleanup for now.

## Testing

Mirror `tests/test_youtube.py`'s style (plain `pytest`, no mocking framework beyond
stdlib): unit tests for chunk-boundary math in `chunking.py`, threshold logic in
`preflight.py`, and the job state machine's legal/illegal transitions in `jobs.py`
(e.g. resuming a `done` job should be a no-op or explicit error, not silently re-running).
