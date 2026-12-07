"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  Config,
  ExtractResult,
  extract,
  fetchConfig,
  outputFileUrl,
} from "@/lib/api";
import { PhaseList, Spinner, phasesForMode, type PhaseState } from "@/components/phase-list";
import { TokenizationTeaser } from "@/components/tokenization-teaser";
import { UsageLine } from "@/components/usage-line";

export default function Home() {
  const [config, setConfig] = useState<Config | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  const [url, setUrl] = useState("");
  const [mode, setMode] = useState("both");
  const [template, setTemplate] = useState<string | null>(null);
  const [language, setLanguage] = useState<string | null>(null);
  const [model, setModel] = useState("cli-default");
  const [profile, setProfile] = useState("work");
  const [timestamps, setTimestamps] = useState(false);
  const [appendTranscript, setAppendTranscript] = useState(true);
  const [forceWhisper, setForceWhisper] = useState(false);
  const [whisperSize, setWhisperSize] = useState<string | null>(null);
  const [optionsOpen, setOptionsOpen] = useState(false);

  const [loading, setLoading] = useState(false);
  const [phaseState, setPhaseState] = useState<PhaseState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ExtractResult | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetchConfig()
      .then((cfg) => {
        setConfig(cfg);
        setMode(cfg.defaults.mode);
        setTemplate(cfg.defaults.template ?? cfg.templates[0] ?? null);
        setLanguage(cfg.defaults.language);
        setModel(cfg.defaults.model);
        setProfile(cfg.defaults.profile);
        setTimestamps(cfg.defaults.timestamps);
        setAppendTranscript(cfg.defaults.append_transcript);
        setForceWhisper(cfg.defaults.force_whisper);
        setWhisperSize(cfg.defaults.whisper_size);
      })
      .catch((err) => setConfigError(String(err)));
  }, []);

  async function run() {
    if (!url.trim()) {
      setError("Paste a YouTube URL first.");
      return;
    }
    const needsTemplate = mode === "summary" || mode === "both";
    if (needsTemplate && !template) {
      setError("No template selected. Add a .md file to prompts/.");
      return;
    }
    setLoading(true);
    setPhaseState("loading");
    setError(null);
    setResult(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const res = await extract(
        {
          url,
          mode,
          template: needsTemplate ? template : null,
          language: needsTemplate ? language : null,
          model,
          profile,
          timestamps,
          append_transcript: appendTranscript,
          force_whisper: forceWhisper,
          whisper_size: whisperSize,
        },
        controller.signal,
      );
      setResult(res);
      setPhaseState("done");
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setPhaseState("cancelled");
        setError(
          "Request cancelled — dismissed from this UI only. dtranscript's backend has no way to " +
            "interrupt an in-flight Claude call once started, so if the AI summary step had already " +
            "begun, it may keep running on the server and will still incur its usual token cost even " +
            "though you'll never see the result here.",
        );
      } else {
        setPhaseState("error");
        setError(String(err instanceof Error ? err.message : err));
      }
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  }

  function cancel() {
    abortRef.current?.abort();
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
          <h1 className="text-2xl font-semibold">dtranscript</h1>
          <p className="text-sm opacity-70">
            YouTube video or Short to Markdown transcript or AI summary.
          </p>
        </div>
        <Link
          href="/v2"
          className="shrink-0 rounded-md border border-black/15 px-3 py-2 text-sm font-medium opacity-80 hover:opacity-100 dark:border-white/15"
        >
          Try v2 (async, chunked) →
        </Link>
      </div>

      <div className="flex gap-2">
        <input
          className="flex-1 rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/15"
          placeholder="https://www.youtube.com/watch?v=... or /shorts/..."
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && run()}
        />
        <button
          className="flex items-center gap-2 rounded-md bg-foreground px-4 py-2 text-sm font-medium text-background disabled:opacity-50"
          onClick={run}
          disabled={loading}
        >
          {loading && <Spinner />}
          {loading ? "Running..." : "Run"}
        </button>
        {loading && (
          <button
            className="rounded-md border border-black/15 px-3 py-2 text-sm dark:border-white/15"
            onClick={cancel}
          >
            Cancel
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-start gap-4">
        <PhaseList phases={phasesForMode(mode)} state={phaseState} />
        {loading && <TokenizationTeaser />}
      </div>

      <div className="flex flex-wrap gap-4">
        <Field label="Mode">
          <select
            className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
          >
            {config.modes.map((m) => (
              <option key={m} value={m}>
                {m === "raw" ? "Raw transcript" : m === "summary" ? "AI summary" : "Raw + AI summary"}
              </option>
            ))}
          </select>
        </Field>

        {mode !== "raw" && (
          <>
            <Field label="Summary template">
              <select
                className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
                value={template ?? ""}
                onChange={(e) => setTemplate(e.target.value)}
              >
                {config.templates.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Output language">
              <select
                className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
                value={language ?? ""}
                onChange={(e) => setLanguage(e.target.value)}
              >
                {config.languages.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </Field>
          </>
        )}

        <Field label="Claude model">
          <select
            className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          >
            {config.models.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </Field>
      </div>

      <details
        open={optionsOpen}
        onToggle={(e) => setOptionsOpen((e.target as HTMLDetailsElement).open)}
        className="rounded-md border border-black/10 p-3 dark:border-white/10"
      >
        <summary className="cursor-pointer text-sm font-medium">Options</summary>
        <div className="mt-3 flex flex-wrap gap-4">
          <Checkbox label="Timestamps in transcript" checked={timestamps} onChange={setTimestamps} />
          {mode === "summary" && (
            <Checkbox
              label="Append full transcript to summary"
              checked={appendTranscript}
              onChange={setAppendTranscript}
            />
          )}
          <Checkbox label="Skip captions, force Whisper" checked={forceWhisper} onChange={setForceWhisper} />

          <Field label="Whisper model">
            <select
              className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
              value={whisperSize ?? ""}
              onChange={(e) => setWhisperSize(e.target.value)}
            >
              {config.whisper_sizes.map((w) => (
                <option key={w} value={w}>
                  {w}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Claude account">
            <select
              className="rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/15"
              value={profile}
              onChange={(e) => setProfile(e.target.value)}
            >
              {config.profiles.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </details>

      {error && <p className="text-sm text-red-600">{error}</p>}

      {result && (
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-medium">{result.title}</h2>
            <a
              className="text-sm underline opacity-70 hover:opacity-100"
              href={outputFileUrl(result.file_name)}
              download
            >
              Download {result.file_name}
            </a>
          </div>
          <div className="prose prose-sm dark:prose-invert max-w-none rounded-md border border-black/10 p-4 dark:border-white/10">
            <ReactMarkdown>{result.markdown}</ReactMarkdown>
          </div>
          <UsageLine usage={result.usage} />
        </div>
      )}
    </main>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs opacity-70">
      {label}
      {children}
    </label>
  );
}

function Checkbox({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}
