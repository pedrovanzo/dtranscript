export type PhaseState = "idle" | "loading" | "done" | "error" | "cancelled";

/** Static, predetermined phases — there's no live progress signal from the backend
 * (one blocking request, no streaming), so this never claims to know which phase is
 * actually running. It pulses as a group while loading and checks off on success. */
export function phasesForMode(mode: string): string[] {
  const steps = ["Fetch transcript"];
  if (mode === "summary" || mode === "both") steps.push("Analyze with Claude");
  steps.push("Render & save markdown");
  return steps;
}

export function PhaseList({ phases, state }: { phases: string[]; state: PhaseState }) {
  return (
    <ol className="flex flex-col gap-1">
      {phases.map((phase, i) => (
        <li
          key={phase}
          className={`flex items-center gap-2 text-xs transition-opacity ${
            state === "loading" ? "animate-pulse opacity-90" : "opacity-50"
          } ${state === "error" || state === "cancelled" ? "opacity-30" : ""}`}
        >
          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-current text-[9px]">
            {state === "done" ? "✓" : i + 1}
          </span>
          {phase}
        </li>
      ))}
    </ol>
  );
}

export function Spinner() {
  return (
    <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
      />
    </svg>
  );
}
