import { Usage } from "@/lib/api";

function formatTokenCount(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

/** Token/cost summary for the Claude call behind a summary. Raw-mode extractions never call Claude, so usage is null and this renders nothing. */
export function UsageLine({ usage }: { usage: Usage | null }) {
  if (!usage) return null;

  const total = usage.input_tokens + usage.output_tokens + usage.cache_read_input_tokens;
  const parts = [`${formatTokenCount(total)} tokens`];
  if (usage.cost_usd !== null) {
    parts.push(`$${usage.cost_usd < 0.01 ? usage.cost_usd.toFixed(4) : usage.cost_usd.toFixed(2)}`);
  }

  return (
    <details className="text-xs text-black/60 dark:text-white/60">
      <summary className="cursor-pointer underline-offset-2 hover:underline">
        {parts.join(" · ")}
      </summary>
      <div className="mt-1 flex flex-col gap-1 pl-3">
        <span>
          {formatTokenCount(usage.input_tokens)} in / {formatTokenCount(usage.output_tokens)} out
          {usage.cache_read_input_tokens ? ` / ${formatTokenCount(usage.cache_read_input_tokens)} cached` : ""}
        </span>
        {usage.cache_read_input_tokens > 0 && (
          <span>
            Cached tokens are mostly fixed overhead the Claude Code CLI loads on every call (its own
            tool/skill catalog, not anything dtranscript added) — billed at a steep discount vs. fresh
            ones, so a large number here barely affects real usage despite looking alarming.
          </span>
        )}
      </div>
    </details>
  );
}
