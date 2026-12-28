"use client";

import { useState } from "react";
import type { StepOut } from "@/lib/types";

interface StepsTimelineProps {
  steps: StepOut[];
}

export function StepsTimeline({ steps }: StepsTimelineProps) {
  const [openIndices, setOpenIndices] = useState<Record<number, boolean>>({});

  if (steps.length === 0) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No tool calls were made during this investigation.
      </p>
    );
  }

  function toggleStep(index: number) {
    setOpenIndices((prev) => ({ ...prev, [index]: !prev[index] }));
  }

  return (
    <ol className="space-y-2">
      {steps.map((step, index) => {
        const isOpen = Boolean(openIndices[index]);
        const argsText = JSON.stringify(step.args);

        return (
          <li
            key={`${step.tool}-${index}`}
            className="rounded-lg border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/60"
          >
            <button
              type="button"
              aria-expanded={isOpen}
              onClick={() => toggleStep(index)}
              className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-sm font-medium text-slate-800 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded-lg dark:text-slate-100 dark:hover:bg-slate-800/80"
            >
              <span className="flex min-w-0 items-center gap-2">
                <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-xs font-semibold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                  {index + 1}
                </span>
                <span className="font-mono text-xs sm:text-sm">{step.tool}</span>
                <span className="truncate font-mono text-xs text-slate-500 dark:text-slate-400">
                  {argsText}
                </span>
              </span>
              <span className="shrink-0 text-xs text-slate-500 dark:text-slate-400">
                {isOpen ? "Hide" : "Show"}
              </span>
            </button>

            {isOpen && (
              <div className="border-t border-slate-200 px-3.5 py-3 text-xs space-y-2 dark:border-slate-800">
                <div>
                  <span className="font-semibold text-slate-700 dark:text-slate-300">
                    Arguments:
                  </span>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words rounded bg-white p-2 font-mono text-slate-800 border border-slate-200 dark:bg-slate-950 dark:text-slate-200 dark:border-slate-800">
                    {JSON.stringify(step.args, null, 2)}
                  </pre>
                </div>
                <div>
                  <span className="font-semibold text-slate-700 dark:text-slate-300">
                    Result preview:
                  </span>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words rounded bg-white p-2 font-mono text-slate-800 border border-slate-200 dark:bg-slate-950 dark:text-slate-200 dark:border-slate-800">
                    {step.result_preview}
                  </pre>
                </div>
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
