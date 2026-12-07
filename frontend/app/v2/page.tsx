"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { outputFileUrl } from "@/lib/api";
import {
  ChunkStatus,
  CreateJobRequest,
  JobResult,
  ProgressEvent,
  V2Config,
  cancelJob,
  createJob,
  fetchV2Config,
  getJob,
  getJobResult,
  pauseJob,
  restartJob,
  resumeJob,
  subscribeJobStream,
} from "@/lib/api-v2";

const LAST_JOB_KEY = "dtranscript_v2_last_job";
const TERMINAL: ProgressEvent["state"][] = ["done", "error", "cancelled"];

function fmtSeconds(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return "—";
  const total = Math.max(0, Math.round(s));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = total % 60;
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}

export default function V2Page() {
  const [config, setConfig] = useState<V2Config | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  const [url, setUrl] = useState("");
  const [forceWhisper, setForceWhisper] = useState(false);
  const [modelSize, setModelSize] = useState("small");
  const [chunkSeconds, setChunkSeconds] = useState<number | "">("");
  const [maxWorkers, setMaxWorkers] = useState<number | "">("");

  const [jobId, setJobId] = useState<string | null>(null);
  const [progress, setProgress] = useState<ProgressEvent | null>(null);
  const [result, setResult] = useState<JobResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const unsubRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    fetchV2Config()
      .then((cfg) => {
        setConfig(cfg);
        setModelSize(cfg.model_sizes.includes("small") ? "small" : cfg.model_sizes[0] ?? "small");
      })
      .catch((err) => setConfigError(String(err)));

    const last = localStorage.getItem(LAST_JOB_KEY);
    if (last) attach(last, { silentlyDropIfMissing: true });
    return () => unsubRef.current?.();
  }, []);

  /** `silentlyDropIfMissing` is for the mount-time localStorage restore: that job may
   * have been cleaned up (dev server restart, manual .jobs/ cleanup, time passing) and
   * that's not a real error — just forget it and show the normal empty form, instead of
   * leaving a permanent "Error: No such job" on screen with no way to dismiss it. An
   * explicit action (Start/control buttons) still surfaces a real error if one occurs. */
  function attach(id: string, opts?: { silentlyDropIfMissing?: boolean }) {
    unsubRef.current?.();
    unsubRef.current = null;
    getJob(id)
      .then((p) => {
        setJobId(id);
        setError(null);
        setResult(null);
        setProgress(p);
        // A captions-based run (especially a short video) can finish in well under a
        // second — faster than the SSE stream below is guaranteed to connect and
        // deliver its one "done" event before closing. Handling an already-terminal
        // state here, synchronously, means the result never depends on that race —
        // this used to be the only place a finished job's result got fetched, which is
        // why a very fast run could render "stuck" until a full reload re-ran this
        // same getJob() call and happened to win the race the second time.
        if (TERMINAL.includes(p.state)) {
          if (p.state === "done") {
            getJobResult(id).then(setResult).catch((err) => setError(String(err)));
          }
          return;
        }
        unsubRef.current = subscribeJobStream(id, (ev) => {
          setProgress(ev);
          if (TERMINAL.includes(ev.state)) {
            unsubRef.current?.();
            unsubRef.current = null;
            if (ev.state === "done") {
              getJobResult(id).then(setResult).catch((err) => setError(String(err)));
            }
          }
        });
      })
      .catch((err) => {
        if (opts?.silentlyDropIfMissing) {
          localStorage.removeItem(LAST_JOB_KEY);
          return;
        }
        setJobId(id);
        setError(String(err));
      });
  }

  /** The explicit escape hatch: forget the current job entirely (even a still-running
   * one — this is a client-side reset, not a Cancel) so the UI can always be forced
   * back to a clean slate without a full page reload. */
  function clearRun() {
    unsubRef.current?.();
    unsubRef.current = null;
    localStorage.removeItem(LAST_JOB_KEY);
    setJobId(null);
    setProgress(null);
    setResult(null);
    setError(null);
  }

  async function start() {
    if (!url.trim()) {
      setError("Paste a YouTube URL first.");
      return;
    }
    setError(null);
    setResult(null);
    setProgress(null);
    const req: CreateJobRequest = {
      url,
      force_whisper: forceWhisper,
      model_size: modelSize,
      chunk_seconds: chunkSeconds === "" ? null : chunkSeconds,
      max_workers: maxWorkers === "" ? null : maxWorkers,
      languages: null,
    };
    try {
      const { job_id } = await createJob(req);
      localStorage.setItem(LAST_JOB_KEY, job_id);
      attach(job_id);
    } catch (err) {
      setError(String(err));
    }
  }

  async function doControl(fn: (id: string) => Promise<ProgressEvent | { job_id: string }>) {
    if (!jobId) return;
    try {
      const res = await fn(jobId);
      if ("job_id" in res) {
        localStorage.setItem(LAST_JOB_KEY, res.job_id);
        attach(res.job_id);
      } else {
        setProgress(res);
      }
    } catch (err) {
      setError(String(err));
    }
  }

  if (configError) {
    return (
      <main className="mx-auto max-w-2xl p-8 text-sm text-red-600">
        Could not reach the dtranscript API: {configError}
      </main>
    );
  }
  if (!config) {
    return <main className="mx-auto max-w-2xl p-8 text-sm opacity-60">Loading...</main>;
  }

  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-6 p-8">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">dtranscript v2</h1>
          <p className="text-sm opacity-70">
            Async, chunked, Metal-accelerated (whisper.cpp) extraction — see PIPELINE_V2.md.
          </p>
        </div>
        <Link href="/" className="shrink-0 text-sm underline opacity-70 hover:opacity-100">
          ← back to v1
        </Link>
      </div>

      {!config.whisper_cpp_available && (
        <p className="rounded-md border border-amber-600/30 bg-amber-600/10 p-3 text-sm">
          whisper-cli was not found on PATH. Install with <code>brew install whisper.cpp</code> and
          download a model (see PIPELINE_V2.md). Captions-only videos still work without it.
        </p>
      )}

      <div className="flex flex-col gap-3 rounded-md border border-black/10 p-4 dark:border-white/10">
        <div className="flex gap-2">
          <input
            className="flex-1 rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/15"
            placeholder="https://www.youtube.com/watch?v=..."
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && start()}
          />
          <button
            className="rounded-md bg-foreground px-4 py-2 text-sm font-medium text-background disabled:opacity-50"
            onClick={start}
            disabled={progress != null && !TERMINAL.includes(progress.state)}
          >
            Start job
          </button>
          {(jobId || progress || result || error) && (
            <button
              className="rounded-md border border-black/15 px-3 py-2 text-sm dark:border-white/15"
              onClick={clearRun}
              title="Forget the current job and reset the UI (does not cancel a running job server-side)"
            >
              Clear
            </button>
          )}
        </div>

        <div className="flex flex-wrap gap-4 text-xs">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={forceWhisper} onChange={(e) => setForceWhisper(e.target.checked)} />
            Skip captions, force whisper.cpp
          </label>
          <label className="flex flex-col gap-1 opacity-70">
            Model size
            <select
              className="rounded-md border border-black/15 bg-transparent px-2 py-1 dark:border-white/15"
              value={modelSize}
              onChange={(e) => setModelSize(e.target.value)}
            >
              {config.model_sizes.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 opacity-70">
            Chunk length (s)
            <input
              type="number"
              className="w-24 rounded-md border border-black/15 bg-transparent px-2 py-1 dark:border-white/15"
              placeholder="300"
              value={chunkSeconds}
              onChange={(e) => setChunkSeconds(e.target.value === "" ? "" : Number(e.target.value))}
            />
          </label>
          <label className="flex flex-col gap-1 opacity-70">
            Max workers
            <input
              type="number"
              className="w-24 rounded-md border border-black/15 bg-transparent px-2 py-1 dark:border-white/15"
              placeholder="auto"
              value={maxWorkers}
              onChange={(e) => setMaxWorkers(e.target.value === "" ? "" : Number(e.target.value))}
            />
          </label>
        </div>
      </div>

      {error && <p className="text-sm text-red-600">{error}</p>}

      {progress && (
        <JobView
          progress={progress}
          onPause={() => doControl(pauseJob)}
          onResume={() => doControl(resumeJob)}
          onCancel={() => doControl(cancelJob)}
          onRestart={() => doControl(restartJob)}
        />
      )}

      {result && (
        <div className="flex flex-col gap-2 rounded-md border border-black/10 p-4 dark:border-white/10">
          <h2 className="text-lg font-medium">{result.title ?? "Transcript"}</h2>
          {result.file_name && (
            <a
              className="text-sm underline opacity-70 hover:opacity-100"
              href={outputFileUrl(result.file_name)}
              download
            >
              Download {result.file_name}
            </a>
          )}
          <p className="text-xs opacity-60">
            {result.channel ? `${result.channel} — ` : ""}
            source: {result.source} · {result.segments.length} segments
          </p>
          {!result.file_name && (
            <p className="text-xs text-amber-600">
              No output file was recorded for this job (ran before this was wired up?) —
              nothing to download.
            </p>
          )}
        </div>
      )}
    </main>
  );
}

function JobView({
  progress,
  onPause,
  onResume,
  onCancel,
  onRestart,
}: {
  progress: ProgressEvent;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
  onRestart: () => void;
}) {
  const pct = progress.chunks_total > 0 ? Math.round((progress.chunks_done / progress.chunks_total) * 100) : progress.state === "done" ? 100 : 0;
  const isWhisper = progress.plan.engine === "whisper_cpp";

  return (
    <div className="flex flex-col gap-3 rounded-md border border-black/10 p-4 dark:border-white/10">
      <div className="flex items-center justify-between">
        <StateBadge state={progress.state} />
        <div className="flex gap-2">
          {progress.state === "running" && (
            <ControlButton onClick={onPause}>Pause</ControlButton>
          )}
          {progress.state === "paused" && (
            <ControlButton onClick={onResume}>Resume</ControlButton>
          )}
          {(progress.state === "running" || progress.state === "paused" || progress.state === "queued") && (
            <ControlButton onClick={onCancel}>Cancel</ControlButton>
          )}
          {(progress.state === "error" || progress.state === "cancelled" || progress.state === "done") && (
            <ControlButton onClick={onRestart}>Restart from scratch</ControlButton>
          )}
        </div>
      </div>

      <div className="h-2 w-full overflow-hidden rounded-full bg-black/10 dark:bg-white/10">
        <div className="h-full bg-foreground transition-all" style={{ width: `${pct}%` }} />
      </div>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs opacity-80 sm:grid-cols-3">
        <Info label="Engine / source" value={progress.resolved_source || progress.plan.engine} />
        <Info label="Elapsed" value={fmtSeconds(progress.elapsed_wall_seconds)} />
        {isWhisper && <Info label="Model" value={progress.plan.model_size || "—"} />}
        {isWhisper && <Info label="Workers active" value={`${progress.workers_active} / ${progress.plan.workers}`} />}
        {isWhisper && (
          <Info
            label="Chunks"
            value={`${progress.chunks_done} / ${progress.chunks_total} done` + (progress.chunks_failed.length ? `, ${progress.chunks_failed.length} failed` : "")}
          />
        )}
        {isWhisper && <Info label="Audio processed" value={`${fmtSeconds(progress.seconds_processed)} / ${fmtSeconds(progress.seconds_total)}`} />}
        {isWhisper && <Info label="Estimated remaining" value={fmtSeconds(progress.estimated_remaining_seconds)} />}
      </dl>

      {progress.error && <p className="text-xs text-red-600">{progress.error}</p>}

      {isWhisper && progress.chunks.length > 0 && <ChunkGrid chunks={progress.chunks} />}
    </div>
  );
}

function ChunkGrid({ chunks }: { chunks: ChunkStatus[] }) {
  const color: Record<ChunkStatus["status"], string> = {
    pending: "bg-black/10 dark:bg-white/10",
    running: "animate-pulse bg-blue-500",
    done: "bg-green-600",
    error: "bg-red-600",
  };
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs opacity-60">Chunks (hover for time range)</span>
      <div className="flex flex-wrap gap-1">
        {chunks.map((c) => (
          <div
            key={c.index}
            title={`#${c.index}: ${fmtSeconds(c.start)}–${fmtSeconds(c.end)} (${c.status}${c.error ? `: ${c.error}` : ""})`}
            className={`h-4 w-4 rounded-sm ${color[c.status]}`}
          />
        ))}
      </div>
    </div>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="opacity-60">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function StateBadge({ state }: { state: ProgressEvent["state"] }) {
  const color: Record<ProgressEvent["state"], string> = {
    queued: "bg-black/10 dark:bg-white/10",
    running: "bg-blue-500/20 text-blue-700 dark:text-blue-300",
    paused: "bg-amber-500/20 text-amber-700 dark:text-amber-300",
    done: "bg-green-600/20 text-green-700 dark:text-green-300",
    error: "bg-red-600/20 text-red-700 dark:text-red-300",
    cancelled: "bg-black/10 dark:bg-white/10",
  };
  return <span className={`rounded-full px-3 py-1 text-xs font-medium ${color[state]}`}>{state}</span>;
}

function ControlButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      className="rounded-md border border-black/15 px-3 py-1.5 text-xs font-medium dark:border-white/15"
      onClick={onClick}
    >
      {children}
    </button>
  );
}
