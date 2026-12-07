"""Splits a local audio file into independent segments for parallel, checkpointed
transcription (pipeline_v2's fix for v1's single-shot, sequential Whisper fallback).

Uses PyAV + numpy only, never an `ffmpeg` binary — same constraint v1 already lives
under (README: "You don't need ffmpeg: faster-whisper decodes audio through PyAV"),
kept true here too. Output WAVs are 16kHz mono s16, the exact format whisper.cpp's
CLI expects, so this also does the format conversion `engine.py` needs.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np

SAMPLE_RATE = 16000


def probe_duration(path: str | Path) -> float:
    """Container-metadata duration in seconds — instant, no decoding. Used to sanity
    check a download against the video's reported duration (see jobs.py) before
    spending minutes decoding/chunking/transcribing audio that silently got cut short
    (observed: a slow/unstable connection can make yt-dlp return a truncated file
    without raising an error — 769s downloaded for a video reporting 3606s)."""
    container = av.open(str(path))
    try:
        if container.duration:
            return container.duration / 1_000_000  # av's container duration is in µs
        stream = container.streams.audio[0]
        if stream.duration:
            return float(stream.duration * stream.time_base)
        return 0.0
    finally:
        container.close()


@dataclass
class Chunk:
    index: int
    start: float  # seconds, in the source audio's own timeline
    end: float
    path: Path


def decode_mono16k(path: str | Path, check=None) -> np.ndarray:
    """Decodes any audio file PyAV can open into a single int16 mono array at 16kHz.

    `check`, if given, is called every ~200 frames (decoding a full-length video can
    take a while) — it can raise to abort, giving a job's pause/cancel controls a
    chance to take effect during this step too, not just during transcription."""
    container = av.open(str(path))
    stream = container.streams.audio[0]
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    frames = []
    for i, frame in enumerate(container.decode(stream)):
        if check and i % 200 == 0:
            check()
        for resampled in resampler.resample(frame):
            frames.append(resampled.to_ndarray())
    container.close()
    if not frames:
        return np.zeros(0, dtype=np.int16)
    return np.concatenate(frames, axis=1).reshape(-1)


def plan_boundaries(
    total_samples: int,
    target_chunk_seconds: float,
    samples: np.ndarray | None = None,
    search_window_seconds: float = 5.0,
) -> list[int]:
    """Sample-index cut points near each fixed-length boundary, snapped to the
    quietest point found within `search_window_seconds` either side — so a chunk
    split doesn't land mid-word. Falls back to the unsnapped boundary when `samples`
    isn't supplied, or when a video is short enough to need only one chunk at all
    (empty list back)."""
    target_samples = int(target_chunk_seconds * SAMPLE_RATE)
    if target_samples <= 0 or total_samples <= target_samples:
        return []
    ideal = list(range(target_samples, total_samples, target_samples))
    if samples is None:
        return ideal

    window = int(search_window_seconds * SAMPLE_RATE)
    frame = 400  # 25ms energy-analysis frame, arbitrary but fine-grained enough
    boundaries = []
    for cut in ideal:
        lo, hi = max(0, cut - window), min(total_samples, cut + window)
        segment = samples[lo:hi]
        n_frames = segment.size // frame
        if n_frames == 0:
            boundaries.append(cut)
            continue
        usable = segment[: n_frames * frame].reshape(n_frames, frame)
        energy = np.abs(usable.astype(np.int64)).mean(axis=1)
        quietest = int(np.argmin(energy))
        boundaries.append(lo + quietest * frame)
    return boundaries


def _write_wav(samples: np.ndarray, path: Path) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(samples.tobytes())


def chunk_audio(src_path: str | Path, out_dir: Path, target_chunk_seconds: float = 300.0, check=None) -> list[Chunk]:
    """Decodes `src_path` once and writes it back out as one or more 16kHz mono WAV
    `Chunk`s under `out_dir`. A video shorter than `target_chunk_seconds` comes back
    as a single chunk covering the whole thing (index 0). See `decode_mono16k` for
    what `check` is for."""
    out_dir.mkdir(parents=True, exist_ok=True)
    samples = decode_mono16k(src_path, check=check)
    total = samples.shape[0]
    cuts = plan_boundaries(total, target_chunk_seconds, samples)
    bounds = [0, *cuts, total]

    chunks = []
    for i in range(len(bounds) - 1):
        start_sample, end_sample = bounds[i], bounds[i + 1]
        path = out_dir / f"chunk_{i:04d}.wav"
        _write_wav(samples[start_sample:end_sample], path)
        chunks.append(Chunk(index=i, start=start_sample / SAMPLE_RATE, end=end_sample / SAMPLE_RATE, path=path))
    return chunks
