# Roadmap

Planned refinements for dtranscript.

- [x] **Replace Gradio**: FastAPI backend (unchanged pipeline) + Next.js/Tailwind frontend, done 2026-11-25.
- [ ] **Sharpen the UI**: review UI responsiveness and improve it with the appropriate tools.
- [x] **Pipeline v2**: async job model, chunked/parallel + Metal-accelerated (`whisper.cpp`) transcription, pause/resume/restart, live per-chunk progress UI. Fixes the CPU-bound, single-shot, hard-timeout-prone fallback path for long/caption-less videos (livestream VODs especially) — verified against the real 60-minute livestream VOD that motivated this, 3:10 wall time end to end. Spec and status in `PIPELINE_V2.md`, v1 pipeline untouched and preserved alongside it.
- [x] **Rename the inner Python package**: `dtranscript/dtranscript/` (package sharing a name with the repo itself, confusing) renamed to `dtranscript/engine/`. `python -m dtranscript extract` is now `python -m engine extract` — **dmemory's `scripts/extract-video.mjs` still calls the old `-m dtranscript` form and needs updating to match**, see README's CLI subcommand section.
- [ ] **Transcripts page**: browse past transcribed files, grouped into useful categories (study, entertainment, etc.).
- [ ] **React shop app integration**: include dtranscript in the React shop app and its history.
- [ ] **Reference for the dasdk agents project**: dtranscript is a good example of an agent for dasdk agents (single-purpose pipeline, prompt templates in `prompts/`, LLM access through the `claude` CLI). Mention and link it there.
- [x] ~~**Memory Palace feeder agent**~~: superseded by dmemory's "Extract video" ritual, which shells out directly to `python -m engine extract` (was `-m dtranscript` before the package rename above) — no intermediate feeder/watcher. See dmemory's `rituals.md`.
- [ ] **Tokenization loading animation**: replace `frontend/components/tokenization-teaser.tsx` (a quick Tailwind+JS MVP placeholder, added 2026-11-25) with a real WebGL piece, same spirit as dasdk's big animations. Covers all 5 stages — tokenization, embedding, contextualization, generation, autoregression — each with a label and its own small animation that morphs into the next, looping (autoregression feeds back into tokenization). Inspired by https://pedrovanzo.github.io/tokenviewer/visualize/. Purely decorative — not an explanation of the stages, just a cool loop to watch while the request is in flight. Shown next to the phase checklist on the main page.
