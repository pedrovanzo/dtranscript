"""`python -m dtranscript extract <url> [flags]` — JSON-to-stdout extraction, no files written.

Separate from the web app's own output/*.md convention: this subcommand exists for
callers (e.g. dmemory's "Extract video" ritual) that want structured data back, not a
file on disk. dtranscript itself stays unaware of any caller's folder structure.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

from .core import (
    LANG_INSTRUCTIONS,
    analyze,
    default_template,
    list_templates,
    preferred_language,
    raw_body,
)
from .llm import DEFAULT_PROFILE, PROFILE_CONFIG_DIRS
from .youtube import fmt_ts, get_transcript

MODELS = ["cli-default", "sonnet", "opus", "haiku"]
WHISPER_SIZES = ["tiny", "base", "small", "medium", "large-v3"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dtranscript")
    sub = parser.add_subparsers(dest="command", required=True)

    extract_p = sub.add_parser("extract", help="Extract a YouTube video to JSON on stdout.")
    extract_p.add_argument("url")
    extract_p.add_argument("--mode", choices=["raw", "summary", "both"], default="both")
    extract_p.add_argument("--template", default=None,
                            help="Required when --mode=summary|both. Defaults to 'summary' template if present.")
    extract_p.add_argument("--language", choices=list(LANG_INSTRUCTIONS), default=None,
                            help="Defaults to settings.md's preferred_language.")
    extract_p.add_argument("--model", choices=MODELS, default="cli-default")
    extract_p.add_argument("--profile", choices=list(PROFILE_CONFIG_DIRS), default=DEFAULT_PROFILE)
    extract_p.add_argument("--timestamps", dest="timestamps", action="store_true", default=False)
    extract_p.add_argument("--no-timestamps", dest="timestamps", action="store_false")
    extract_p.add_argument("--append-full-transcript", dest="append_transcript",
                            action="store_true", default=True)
    extract_p.add_argument("--no-append-full-transcript", dest="append_transcript",
                            action="store_false")
    extract_p.add_argument("--force-whisper", action="store_true", default=False)
    extract_p.add_argument("--whisper-size", choices=WHISPER_SIZES,
                            default=os.getenv("DTRANSCRIPT_WHISPER_MODEL", "small"))

    return parser


def _run_extract(args: argparse.Namespace) -> dict:
    needs_template = args.mode in ("summary", "both")
    if needs_template and not args.template:
        args.template = default_template()
    if needs_template and not args.template:
        raise SystemExit(f"--template is required when --mode={args.mode}; no templates found in prompts/")
    if args.template and args.template not in list_templates():
        raise SystemExit(f"Unknown template {args.template!r}; available: {list_templates()}")

    language = args.language or preferred_language()
    model = None if args.model == "cli-default" else args.model

    t = get_transcript(args.url, force_whisper=args.force_whisper,
                        whisper_model=args.whisper_size, log=lambda _msg: None)

    analysis = None
    usage = None
    if needs_template:
        result = analyze(t, args.template, language=language, model=model, profile=args.profile)
        analysis, usage = result.text, result.usage

    content = analysis if needs_template else raw_body(t, args.timestamps)
    full_transcript = None
    if args.mode == "both" or (args.mode == "summary" and args.append_transcript):
        full_transcript = raw_body(t, args.timestamps)

    return {
        "title": t.title,
        "video_id": t.video_id,
        "url": t.url,
        "channel": t.meta.get("channel"),
        "upload_date": t.meta.get("upload_date"),
        "duration": fmt_ts(t.meta["duration"]) if t.meta.get("duration") else None,
        "transcript_source": t.source,
        "mode": args.mode,
        "template": args.template,
        "model": model,
        "language": language,
        "profile": args.profile,
        "timestamps": args.timestamps,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "content": content,
        "full_transcript": full_transcript,
        "usage": None if usage is None else {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_input_tokens": usage.cache_read_input_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens,
            "cost_usd": usage.cost_usd,
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "extract":
        try:
            result = _run_extract(args)
        except Exception as exc:  # surface failures as JSON too, not a stack trace
            json.dump({"error": f"{type(exc).__name__}: {exc}"}, sys.stdout)
            sys.stdout.write("\n")
            sys.exit(1)
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
