const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:7860";

export type Config = {
  modes: string[];
  templates: string[];
  languages: string[];
  models: string[];
  profiles: string[];
  whisper_sizes: string[];
  defaults: {
    mode: string;
    template: string | null;
    language: string;
    model: string;
    profile: string;
    timestamps: boolean;
    append_transcript: boolean;
    force_whisper: boolean;
    whisper_size: string;
  };
};

export type ExtractRequest = {
  url: string;
  mode: string;
  template: string | null;
  language: string | null;
  model: string;
  profile: string;
  timestamps: boolean;
  append_transcript: boolean;
  force_whisper: boolean;
  whisper_size: string | null;
};

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
  cost_usd: number | null;
};

export type ExtractResult = {
  title: string;
  markdown: string;
  file_name: string;
  usage: Usage | null;
};

export async function fetchConfig(): Promise<Config> {
  const res = await fetch(`${API_BASE}/api/config`);
  if (!res.ok) throw new Error(`Failed to load config (${res.status})`);
  return res.json();
}

export async function extract(req: ExtractRequest, signal?: AbortSignal): Promise<ExtractResult> {
  const res = await fetch(`${API_BASE}/api/extract`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail ?? `Extraction failed (${res.status})`);
  }
  return res.json();
}

export function outputFileUrl(fileName: string): string {
  return `${API_BASE}/api/output/${encodeURIComponent(fileName)}`;
}
