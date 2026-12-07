"""Transcription engine backed by whisper.cpp's CLI (`whisper-cli`), Metal-accelerated
on Apple Silicon. This is pipeline_v2's actual performance fix: v1's faster-whisper
fallback runs on `ctranslate2`, which has no Metal backend, so the GPU sits idle on
Apple Silicon no matter what `DTRANSCRIPT_WHISPER_DEVICE` is set to. `whisper.cpp` does
have one.

Install: `brew install whisper.cpp` (binary name is `whisper-cli`, the formula itself is
named `whisper.cpp` — `whisper-cpp` was its old, now-renamed name). Models are separate
`.bin` downloads, not bundled; see `model_path()`'s error message for the exact command.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from engine.youtube import Segment

WHISPER_CLI_BIN = os.getenv("DTRANSCRIPT_WHISPER_CPP_BIN") or shutil.which("whisper-cli")
MODEL_DIR = Path(os.getenv("DTRANSCRIPT_WHISPER_CPP_MODELS") or (Path.home() / ".cache" / "whisper-cpp-models"))

# Mirrors v1's WHISPER_SIZES choices (cli.py/app.py) so the same dropdown/flag values
# work for either engine.
MODEL_FILES = {
    "tiny": "ggml-tiny.bin",
    "base": "ggml-base.bin",
    "small": "ggml-small.bin",
    "medium": "ggml-medium.bin",
    "large-v3": "ggml-large-v3.bin",
}


class WhisperCppError(RuntimeError):
    pass


def is_available() -> bool:
    return WHISPER_CLI_BIN is not None


def model_path(size: str) -> Path:
    filename = MODEL_FILES.get(size)
    if not filename:
        raise WhisperCppError(f"Unknown whisper.cpp model size {size!r}; choices: {list(MODEL_FILES)}")
    path = MODEL_DIR / filename
    if not path.exists():
        url = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{filename}"
        raise WhisperCppError(
            f"whisper.cpp model missing: {path}\nDownload it with:\n"
            f"  mkdir -p {MODEL_DIR} && curl -fSL -o {path} {url}"
        )
    return path


def transcribe_wav(
    wav_path: Path,
    model_size: str,
    language: str = "auto",
    threads: int = 4,
    should_cancel=None,
) -> tuple[list[Segment], str | None]:
    """Runs whisper-cli on a single 16kHz mono WAV chunk. Returned `Segment.start`
    values are relative to the start of *this chunk* — callers (jobs.py) add the
    chunk's own offset to place them on the full video's timeline. Also returns the
    language whisper.cpp actually detected (`None` if auto-detection didn't run, e.g.
    a `language` other than "auto" was forced) — callers use this for the saved
    transcript's frontmatter instead of the video's metadata-declared language, which
    can be wrong (e.g. an uploader's channel-default language, not what's spoken).

    `should_cancel`, if given, is polled every 0.5s; when it returns True the
    subprocess is killed and `WhisperCppError` is raised — this is what makes a job's
    "Cancel" button actually stop in-flight work, instead of v1's cancel (client-side
    only, documented in `frontend/app/page.tsx` as unable to interrupt a running job).
    """
    if not WHISPER_CLI_BIN:
        raise WhisperCppError("whisper-cli not found on PATH. Install with `brew install whisper.cpp`.")
    model = model_path(model_size)

    with tempfile.TemporaryDirectory(prefix="dtranscript_wcpp_") as tmp:
        out_base = Path(tmp) / "out"
        cmd = [
            WHISPER_CLI_BIN,
            "-m", str(model),
            "-f", str(wav_path),
            "-l", language,
            "-t", str(threads),
            "-oj", "-of", str(out_base),
            "-np",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stdout, stderr = "", ""
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if should_cancel and should_cancel():
                    proc.kill()
                    proc.communicate()
                    raise WhisperCppError("cancelled")
        if proc.returncode != 0:
            raise WhisperCppError(f"whisper-cli failed: {(stderr or stdout).strip()}")

        json_path = out_base.with_suffix(".json")
        if not json_path.exists():
            raise WhisperCppError(f"whisper-cli did not produce {json_path}")
        data = json.loads(json_path.read_text())

    segments = []
    for item in data.get("transcription", []):
        text = item["text"].strip()
        if not text:
            continue
        start = item["offsets"]["from"] / 1000.0
        segments.append(Segment(start=start, text=text))
    detected_language = data.get("result", {}).get("language")
    return segments, detected_language
