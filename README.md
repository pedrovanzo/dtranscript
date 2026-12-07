# dtranscript

Paste a YouTube video or Short URL into a local web page and get a Markdown file with either:

- the **raw transcript** (with or without timestamps), or
- an **AI analysis/summary** in a shape you define with a plain Markdown template.

Everything runs locally. The AI step uses the [Claude Code](https://docs.claude.com/en/docs/claude-code) CLI you are already logged in to, so **this project stores and reads no API keys**.

```
URL ─► YouTube captions (youtube-transcript-api)      fast, free
        └─ fallback: yt-dlp audio ─► faster-whisper   local speech-to-text
     ─► [raw]     Markdown transcript
     ─► [summary] claude -p + prompts/<template>.md ─► Markdown summary
     ─► output/YYYY-MM-DD_<title>_<id>_<mode>.md (with YAML frontmatter)
```

## Requirements

| Tool | Why | Check |
|---|---|---|
| Python 3.11+ | runs the backend (FastAPI) and the pipeline | `python --version` |
| Node.js 20+ | runs the frontend (Next.js) | `node --version` |
| Claude Code CLI, logged in | AI summaries (raw mode works without it) | `claude -p "hello"` |

You don't need ffmpeg: faster-whisper decodes audio through PyAV.

### Claude authentication (one-time)

1. Install Claude Code: `npm install -g @anthropic-ai/claude-code`, or see the official docs.
2. Run `claude` once and log in. The credentials are kept by the CLI in your OS credential store.
3. Verify: `claude -p "hello"` should print a reply.

If you use API-key billing instead of a subscription, set `ANTHROPIC_API_KEY` in your environment. The CLI picks it up by itself, and this app never reads it.

## Install

Run these from **inside** the `dtranscript` folder (the one with `app.py` and `requirements.txt`) — not its parent. A venv created in the wrong directory still "works" enough to confuse you (`pip install` succeeds), but `python app.py` won't find it unless you also activate it from that same wrong directory every time.

**macOS / Linux** (bash/zsh):
```bash
git clone https://github.com/pedrovanzo/dtranscript.git
cd dtranscript
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm install && cd ..
```

**Windows** (PowerShell):
```powershell
git clone https://github.com/pedrovanzo/dtranscript.git
cd dtranscript
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cd frontend; npm install; cd ..
```

Don't mix the two: `.venv\Scripts\activate` is a Windows path and does nothing on macOS/Linux (and vice versa for `source .venv/bin/activate`).

## Run the app

The app is two processes: a FastAPI backend (the pipeline) and a Next.js frontend (the UI). `scripts/dev.sh` starts both:

```bash
./scripts/dev.sh
```

In VS Code, the same thing is bound to the default build task — **Cmd+Shift+B** (macOS) / **Ctrl+Shift+B** (Windows/Linux) — via `.vscode/tasks.json`.

Open **http://localhost:3000** in your browser (the frontend calls the backend at `http://127.0.0.1:7860`). Stop both with `Ctrl+C`.

To run them separately instead:
```bash
source .venv/bin/activate   # .venv\Scripts\activate on Windows
python app.py                # backend, http://127.0.0.1:7860
```
```bash
cd frontend && npm run dev   # frontend, http://localhost:3000
```

To use another backend port: `DTRANSCRIPT_PORT=8080 python app.py` (bash/zsh) or `$env:DTRANSCRIPT_PORT=8080; python app.py` (PowerShell) — then also set `NEXT_PUBLIC_API_URL=http://127.0.0.1:8080` for the frontend.

The backend binds only to `127.0.0.1`, so it is not reachable from other machines.

If you ever need to start over, delete the `.venv` folder and recreate it — never move an existing `.venv` to a new location; the scripts inside it (`pip`, `pytest`, ...) hardcode the absolute path they were created at and break if the folder moves.

## Use

1. Paste a URL. Supported formats: `watch?v=`, `youtu.be/`, `/shorts/`, `/live/`, `/embed/`, or a bare 11-character video ID.
2. Pick a **Mode**:
   - **Raw transcript** (default): no AI involved. Template/language are hidden — they don't apply.
   - **AI summary**: pick a **template**, an **output language** and a **Claude model** (`CLI default`, `sonnet`, `opus`, `haiku`).
3. Click **Run** (blocking — no live progress log, just a spinner). The preview shows the result, and the `.md` file is saved in `output/` and offered for download.

**Options** (collapsed panel):
- timestamps on or off (default: **off**);
- append the full transcript to the summary, inside a collapsible `<details>` block (default: **on**);
- skip captions and force Whisper, for example when the auto-captions are bad;
- Whisper model size: `tiny` is fastest, `large-v3` is the most accurate. The model downloads on first use;
- Claude account/profile — which `CLAUDE_CONFIG_DIR` the `claude` subprocess runs with (mirrors `claude-work`/`claude-personal` shell functions).

Defaults for mode, timestamps and append-transcript were chosen to favor a complete, unadorned transcript — the common case when feeding output elsewhere (see dmemory's "Extract video" ritual, below) rather than a quick human read.

## Default output language

`settings.md` (repo root) holds a single preference, read at startup:
```
preferred_language: English
```
This is the **default** value of the Output language dropdown (and the `extract` CLI subcommand's `--language`, see below) — change the file to change the default; it's not read per-request.

## Custom summary shapes

Each `.md` file in `prompts/` becomes a template in the dropdown. The file content describes the output structure you want. See `prompts/summary.md` and `prompts/news-brief.md`.

To add a template, create `prompts/my-shape.md` and refresh the page — no restart needed.

The app always prepends base rules: use only the transcript, never invent facts, quote verbatim with `[mm:ss]` timestamps, and output Markdown only.

## Pipeline v2 (async, chunked, Metal-accelerated) — optional

A second, opt-in pipeline for long/caption-less videos (livestream VODs especially),
where v1's single-threaded, CPU-only Whisper fallback can run past the UI's timeout.
See `PIPELINE_V2.md` for the full design. v1 above is untouched and remains the default.

Try it at **http://localhost:3000/v2** (the "Try v2" link on the main page). Extra,
optional setup (only needed to transcribe videos without captions via this pipeline —
captions-only videos work with no extra setup):

```bash
brew install whisper.cpp   # provides the `whisper-cli` binary, Metal-accelerated on Apple Silicon
mkdir -p ~/.cache/whisper-cpp-models
curl -fSL -o ~/.cache/whisper-cpp-models/ggml-small.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
```

Other model sizes (`tiny`, `base`, `medium`, `large-v3`) follow the same URL pattern
(`ggml-<size>.bin`) — download whichever sizes you plan to use.

| Variable | Default | Purpose |
|---|---|---|
| `DTRANSCRIPT_WHISPER_CPP_BIN` | `whisper-cli` on PATH | Full path to the binary |
| `DTRANSCRIPT_WHISPER_CPP_MODELS` | `~/.cache/whisper-cpp-models` | Where `ggml-*.bin` files are looked up |
| `DTRANSCRIPT_JOBS_DIR` | `./.jobs` | Per-job checkpoints (audio, chunk WAVs, manifest) — gitignored |

## `extract` CLI subcommand

For scripted/automated use (e.g. dmemory's "Extract video" ritual) rather than the browser UI:

```bash
python -m engine extract <url> [flags]
```

Note for dmemory: this used to be `python -m dtranscript extract` — the inner Python
package was renamed from `dtranscript/` to `engine/` (it shared its name with the repo
itself, which was confusing). `scripts/extract-video.mjs` on the dmemory side still
invokes the old `-m dtranscript` form and needs updating to match.

| Flag | Choices | Default |
|---|---|---|
| `--mode` | `raw`, `summary` | `raw` |
| `--template` | any file under `prompts/` (no extension) | — (required if `--mode=summary`) |
| `--language` | `Same as video`, `Português`, `English` | `settings.md`'s `preferred_language` |
| `--model` | `cli-default`, `sonnet`, `opus`, `haiku` | `cli-default` |
| `--profile` | `work`, `personal`, `regular` | `work` |
| `--timestamps` / `--no-timestamps` | — | `--no-timestamps` |
| `--append-full-transcript` / `--no-append-full-transcript` | — | `--append-full-transcript` |
| `--force-whisper` | — | off |
| `--whisper-size` | `tiny`, `base`, `small`, `medium`, `large-v3` | `$DTRANSCRIPT_WHISPER_MODEL` or `small` |

Unlike the web UI, `extract` writes **nothing to `output/`** — it prints one JSON object to stdout and exits:

```json
{
  "title": "...", "video_id": "...", "url": "...", "channel": "...",
  "upload_date": "...", "duration": "12:34", "transcript_source": "captions:en",
  "mode": "raw", "template": null, "model": null, "language": "English",
  "profile": "work", "timestamps": false, "generated_at": "2026-11-25T13:00:00",
  "content": "...", "full_transcript": null
}
```
`content` is the summary text (`mode=summary`) or the transcript body (`mode=raw`). `full_transcript` is populated only when `mode=summary` and `--append-full-transcript` was used. On failure, it prints `{"error": "..."}` to stdout and exits non-zero.

## How the Claude call works

`dtranscript/llm.py` shells out to the CLI:

```
claude -p --output-format text --tools "" --setting-sources "" --no-session-persistence \
       [--model <m>] --system-prompt-file <tmp>   < transcript on stdin
```

- **stdin for the transcript**: long videos would exceed the Windows command-line length limit.
- **system prompt in a temp file**: avoids `cmd.exe` quoting problems with the `claude.cmd` shim.
- **`--tools ""`**: the model only reads text. It cannot run commands or edit files.
- **`--setting-sources ""`**: your personal Claude Code hooks, plugins and output styles don't leak into summaries.
- `--bare` is **not** used, because it skips the OS credential store and would break subscription login.

## Configuration (environment variables, all optional)

| Variable | Default | Purpose |
|---|---|---|
| `DTRANSCRIPT_PORT` | `7860` | UI port |
| `DTRANSCRIPT_HOST` | `127.0.0.1` | Bind address |
| `DTRANSCRIPT_MODEL` | CLI default | Claude model when the UI shows "CLI default" |
| `DTRANSCRIPT_CLAUDE_BIN` | `claude` on PATH | Full path to the CLI |
| `DTRANSCRIPT_CLAUDE_PROFILE` | `work` | `work`, `personal` or `regular` — fallback account when a caller doesn't pass `profile` explicitly |
| `DTRANSCRIPT_WHISPER_MODEL` | `small` | Default Whisper size |
| `DTRANSCRIPT_WHISPER_DEVICE` | `auto` | `auto`, `cpu` or `cuda`. `auto` falls back to CPU if the CUDA libraries are missing |
| `DTRANSCRIPT_WHISPER_COMPUTE` | `int8` on CPU | CTranslate2 compute type |
| `DTRANSCRIPT_OUTPUT_DIR` | `./output` | Where `.md` files go |
| `DTRANSCRIPT_PROMPTS_DIR` | `./prompts` | Template folder |
| `DTRANSCRIPT_SETTINGS_FILE` | `./settings.md` | Preferences file (currently just `preferred_language`) |

Frontend-only (set in `frontend/.env.local`, not needed for the default setup):

| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://127.0.0.1:7860` | Backend base URL the frontend calls |

## Tests

With the venv activated (see above, either OS):
```
python -m pytest -q
```

## Troubleshooting

- **Captions fail on every video**: YouTube blocks caption requests from cloud and datacenter IPs. Run from a home or office connection. Whisper is used automatically as the fallback.
- **Download errors**: YouTube changes often. Update with `pip install -U yt-dlp`.
- **`claude CLI not found`**: make sure `claude` is on PATH in the same terminal, or set `DTRANSCRIPT_CLAUDE_BIN`.
- **`cublas64_12.dll` / CUDA errors**: handled automatically by retrying on CPU. To force CPU, set `DTRANSCRIPT_WHISPER_DEVICE=cpu`.
- **Symlink warning from Hugging Face on Windows**: harmless. The model cache just uses more disk space.

## Responsible use

- AI summaries can be wrong or incomplete. Check facts and quotes against the transcript before any reuse or publication. Every summary file is marked with `ai_generated: true`.
- Transcripts of third-party videos are for personal or research use. Respect copyright and YouTube's Terms of Service. `output/` is git-ignored so third-party content is not committed.
