"use client";

import { useEffect, useState } from "react";

/**
 * Quick Tailwind+JS MVP, not the final version — see ROADMAP.md "Tokenization loading
 * animation". Intent: a WebGL piece (dasdk-style) illustrating tokenization / embedding /
 * contextualization / generation / autoregression, inspired by
 * https://pedrovanzo.github.io/tokenviewer/visualize/. This is just a placeholder loop so
 * there's something to look at and react to before that gets built for real.
 */
const STAGES = [
  "Tokenization",
  "Embedding",
  "Contextualization",
  "Generation",
  "Autoregression",
] as const;

const STAGE_MS = 1800;
const SLOT_X = [20, 52, 84, 116, 148];
const SLOT_Y = 30;
const GEN_X = 180;

export function TokenizationTeaser() {
  const [stage, setStage] = useState(0);
  const [loop, setLoop] = useState(0);

  useEffect(() => {
    const id = setInterval(() => {
      setStage((s) => {
        const next = (s + 1) % STAGES.length;
        if (next === 0) setLoop((l) => l + 1);
        return next;
      });
    }, STAGE_MS);
    return () => clearInterval(id);
  }, []);

  const showTokens = stage >= 0;
  const asDots = stage >= 1;
  const showLines = stage >= 2;
  const showGenerated = stage >= 3;
  const showLoopArrow = stage >= 4;

  return (
    <div className="flex flex-col items-center gap-2 rounded-md border border-black/10 p-4 dark:border-white/10">
      <svg viewBox="0 0 200 60" className="h-16 w-full max-w-[220px]">
        {showLines && (
          <g key={`lines-${loop}`} className="tt-lines">
            {SLOT_X.slice(0, 3).flatMap((x1, i) =>
              SLOT_X.slice(0, 3)
                .slice(i + 1)
                .map((x2, j) => (
                  <line
                    key={`${i}-${j}`}
                    x1={x1}
                    y1={SLOT_Y}
                    x2={x2}
                    y2={SLOT_Y}
                    stroke="currentColor"
                    strokeWidth={1}
                    className="tt-line text-black/40 dark:text-white/40"
                  />
                )),
            )}
          </g>
        )}

        {showLoopArrow && (
          <path
            key={`arrow-${loop}`}
            d={`M ${GEN_X} ${SLOT_Y - 8} C ${GEN_X} ${SLOT_Y - 40}, ${SLOT_X[0]} ${SLOT_Y - 40}, ${SLOT_X[0]} ${SLOT_Y - 8}`}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.5}
            strokeDasharray="4 3"
            className="tt-arrow text-black/50 dark:text-white/50"
            markerEnd="url(#tt-arrowhead)"
          />
        )}
        <defs>
          <marker id="tt-arrowhead" markerWidth="6" markerHeight="6" refX="4" refY="3" orient="auto">
            <path d="M0,0 L6,3 L0,6 Z" className="fill-black/50 dark:fill-white/50" />
          </marker>
        </defs>

        {showTokens &&
          SLOT_X.map((x, i) => (
            <g key={`${i}-${loop}-${asDots}`} className="tt-pop" style={{ animationDelay: `${i * 90}ms` }}>
              {asDots ? (
                <circle cx={x} cy={SLOT_Y} r={6} className="fill-black dark:fill-white" />
              ) : (
                <rect x={x - 8} y={SLOT_Y - 7} width={16} height={14} rx={3} className="fill-black/70 dark:fill-white/70" />
              )}
            </g>
          ))}

        {showGenerated && (
          <circle
            key={`gen-${loop}`}
            cx={GEN_X}
            cy={SLOT_Y}
            r={6}
            className="tt-pop fill-blue-500 dark:fill-blue-400"
          />
        )}
      </svg>

      <span className="text-xs font-medium opacity-70">{STAGES[stage]}</span>
    </div>
  );
}
