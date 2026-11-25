# Roadmap

Planned refinements for dtranscript.

- [x] **Replace Gradio**: FastAPI backend (unchanged pipeline) + Next.js/Tailwind frontend, done 2026-11-25.
- [ ] **Sharpen the UI**: review UI responsiveness and improve it with the appropriate tools.
- [ ] **Transcripts page**: browse past transcribed files, grouped into useful categories (study, entertainment, etc.).
- [ ] **React shop app integration**: include dtranscript in the React shop app and its history.
- [ ] **Reference for the dasdk agents project**: dtranscript is a good example of an agent for dasdk agents (single-purpose pipeline, prompt templates in `prompts/`, LLM access through the `claude` CLI). Mention and link it there.
- [x] ~~**Memory Palace feeder agent**~~: superseded by dmemory's "Extract video" ritual, which shells out directly to `python -m dtranscript extract` — no intermediate feeder/watcher. See dmemory's `rituals.md`.
