"""Decides a transcription strategy — chunk count, worker count, model size, a rough
wall-time estimate — *before* committing to it, instead of v1's `get_transcript()`
silently falling back to one long, single-threaded Whisper pass with no idea how long
that will take.

Constants below (`ASSUMED_REALTIME_FACTOR`, `DEFAULT_WORKERS_FACTOR`) are not guesses —
see PIPELINE_V2.md's "Metal concurrency" note for the measurement they're based on:
whisper.cpp's Metal backend is a single shared GPU, so running N whisper-cli processes
at once does not get an N-times speedup; the real benefit of chunking is checkpointing
and progress granularity, with a smaller, real (not linear) concurrency bonus on top.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

DEFAULT_CHUNK_SECONDS = 300.0  # 5 minutes: fine-grained enough for progress/checkpointing

# Measured directly (M1 Pro, 8 cores, whisper.cpp small model, Metal, -t 4), two
# 300s synthetic-audio chunks, see PIPELINE_V2.md:
#   1 chunk alone:     26.96s wall  -> ~11.1x realtime
#   2 chunks together: 46.76s wall  -> throughput only ~1.15x one chunk's rate
# Metal is a single shared GPU: going from 1 to 2 concurrent whisper-cli processes
# bought ~15% more throughput, not the ~100% true parallelism would give. This is a
# real, measured bottleneck, not a conservative guess.
ASSUMED_REALTIME_FACTOR = 11.0
CONCURRENCY_EFFICIENCY = 0.15
# Only measured up to 2 concurrent workers — no data on whether 3+ helps, hurts, or
# plateaus, so the default is deliberately capped here rather than extrapolated.
# `max_workers` is still a free parameter if you want to test beyond this.
DEFAULT_MAX_WORKERS = 2


@dataclass
class Plan:
    engine: Literal["captions", "whisper_cpp"]
    chunk_count: int
    chunk_seconds: float
    model_size: str
    workers: int
    estimated_seconds: float


def plan_captions() -> Plan:
    return Plan(engine="captions", chunk_count=1, chunk_seconds=0.0, model_size="", workers=1, estimated_seconds=5.0)


def plan_whisper_cpp(
    duration_seconds: float,
    model_size: str = "small",
    chunk_seconds: float = DEFAULT_CHUNK_SECONDS,
    cpu_count: int | None = None,
    max_workers: int | None = None,
) -> Plan:
    cpu_count = cpu_count or os.cpu_count() or 4
    chunk_count = max(1, -(-int(duration_seconds) // int(chunk_seconds)))
    # Not cpu_count - 1: whisper.cpp's bottleneck here is the shared Metal GPU, not
    # CPU cores (see CONCURRENCY_EFFICIENCY above), so throwing more cores at it past
    # DEFAULT_MAX_WORKERS is unproven and was not observed to help.
    default_workers = min(DEFAULT_MAX_WORKERS, max(1, cpu_count - 1))
    workers = max(1, min(chunk_count, max_workers or default_workers))

    effective_workers = 1 + (workers - 1) * CONCURRENCY_EFFICIENCY
    estimated_seconds = (duration_seconds / ASSUMED_REALTIME_FACTOR) / effective_workers

    return Plan(
        engine="whisper_cpp",
        chunk_count=chunk_count,
        chunk_seconds=chunk_seconds,
        model_size=model_size,
        workers=workers,
        estimated_seconds=estimated_seconds,
    )
