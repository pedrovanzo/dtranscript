const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:7860";

export type V2Config = {
  whisper_cpp_available: boolean;
  model_sizes: string[];
};

export type Plan = {
  engine: "captions" | "whisper_cpp";
  chunk_count: number;
  chunk_seconds: number;
  model_size: string;
  workers: number;
  estimated_seconds: number;
};

export type JobState = "queued" | "running" | "paused" | "done" | "error" | "cancelled";

export type ChunkStatus = {
  index: number;
  start: number;
  end: number;
  status: "pending" | "running" | "done" | "error";
  error: string | null;
};

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
  cost_usd: number | null;
};

export type ProgressEvent = {
  job_id: string;
  state: JobState;
  plan: Plan;
  resolved_source: string;
  chunks_total: number;
  chunks_done: number;
  chunks_in_flight: number[];
  chunks_failed: number[];
  chunks: ChunkStatus[];
  seconds_processed: number;
  seconds_total: number;
  elapsed_wall_seconds: number;
  estimated_remaining_seconds: number | null;
  workers_active: number;
  claude_usage: Usage | null;
  error: string | null;
};

export type CreateJobRequest = {
  url: string;
  force_whisper: boolean;
  model_size: string;
  chunk_seconds: number | null;
  max_workers: number | null;
  languages: string[] | null;
};

export type JobResult = {
  title: string | null;
  channel: string | null;
  source: string;
  segments: { start: number; text: string }[];
  file_name: string | null;
};

async function asJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail ?? `Request failed (${res.status})`);
  }
  return res.json();
}

export async function fetchV2Config(): Promise<V2Config> {
  return asJson(await fetch(`${API_BASE}/api/v2/config`));
}

export async function createJob(req: CreateJobRequest): Promise<{ job_id: string }> {
  return asJson(
    await fetch(`${API_BASE}/api/v2/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    }),
  );
}

export async function getJob(jobId: string): Promise<ProgressEvent> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}`));
}

export async function pauseJob(jobId: string): Promise<ProgressEvent> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}/pause`, { method: "POST" }));
}

export async function resumeJob(jobId: string): Promise<ProgressEvent> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}/resume`, { method: "POST" }));
}

export async function cancelJob(jobId: string): Promise<ProgressEvent> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}/cancel`, { method: "POST" }));
}

export async function restartJob(jobId: string): Promise<{ job_id: string }> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}/restart`, { method: "POST" }));
}

export async function getJobResult(jobId: string): Promise<JobResult> {
  return asJson(await fetch(`${API_BASE}/api/v2/jobs/${jobId}/result`));
}

/** Opens the job's SSE stream; returns an unsubscribe function. Falls back to nothing
 * special on error — the caller's own polling (if any) or a page refresh recovers. */
export function subscribeJobStream(jobId: string, onEvent: (e: ProgressEvent) => void): () => void {
  const es = new EventSource(`${API_BASE}/api/v2/jobs/${jobId}/stream`);
  es.onmessage = (ev) => {
    try {
      onEvent(JSON.parse(ev.data));
    } catch {
      // ignore malformed/partial events
    }
  };
  return () => es.close();
}
