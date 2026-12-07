"""The one progress-event shape shared by jobs.py, the FastAPI v2 routes (polling +
SSE), and the frontend — "inform as much as possible of each transcript round" means
every field here answers a concrete question a user or an LLM reading job status would
otherwise have to guess at, rather than a bare percentage.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from engine.llm import Usage
from engine.pipeline_v2.preflight import Plan

JobState = Literal["queued", "running", "paused", "done", "error", "cancelled"]


@dataclass
class ProgressEvent:
    job_id: str
    state: JobState
    plan: Plan
    resolved_source: str  # e.g. "captions:pt", "whisper_cpp:small (Metal)"
    chunks_total: int
    chunks_done: int
    chunks_in_flight: list[int] = field(default_factory=list)
    chunks_failed: list[int] = field(default_factory=list)
    # Full per-chunk status, in index order — chunks can finish out of order under the
    # thread pool, so the UI needs this (not just the aggregate counts above) to render
    # an accurate per-chunk grid rather than guessing "done" means "first N".
    chunks: list[dict] = field(default_factory=list)
    seconds_processed: float = 0.0  # of source audio, not wall-clock
    seconds_total: float = 0.0
    elapsed_wall_seconds: float = 0.0
    estimated_remaining_seconds: float | None = None
    workers_active: int = 0
    claude_usage: Usage | None = None
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)
