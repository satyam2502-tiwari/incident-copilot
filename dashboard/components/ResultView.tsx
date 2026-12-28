import ReactMarkdown from "react-markdown";
import type { InvestigationOut } from "@/lib/types";
import { CauseBadge } from "./CauseBadge";
import { StepsTimeline } from "./StepsTimeline";

interface ResultViewProps {
  investigation: InvestigationOut;
}

export function ResultView({ investigation }: ResultViewProps) {
  const isPartial = investigation.stopped_reason === "llm_unavailable";
  const showStoppedWarning =
    investigation.stopped_reason !== "answered" && !isPartial;
  const displayedCategory = isPartial ? "unknown" : investigation.cause_category;

  return (
    <section
      aria-label="Investigation result"
      className="space-y-6 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:p-6"
    >
      {isPartial && (
        <div
          role="status"
          className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
        >
          Incomplete: the AI model became unavailable. Showing the evidence
          collected so far. No diagnosis was produced.
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-2.5">
          <CauseBadge category={displayedCategory} />
          <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
            {investigation.scenario}
          </span>
          {showStoppedWarning && (
            <span className="rounded-md border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
              Stopped: {investigation.stopped_reason}
            </span>
          )}
        </div>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          ID #{investigation.id}
        </span>
      </div>

      <div className="space-y-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
          Steps taken ({investigation.steps.length})
        </h2>
        <StepsTimeline steps={investigation.steps} />
      </div>

      <div className="space-y-3 border-t border-slate-200 pt-5 dark:border-slate-800">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
          {isPartial ? "Collected evidence" : "Diagnosis"}
        </h2>
        <div className="space-y-3 text-sm leading-6 text-slate-800 dark:text-slate-200">
          <ReactMarkdown
            components={{
              h1: ({ children }) => (
                <h3 className="mt-4 text-lg font-semibold text-slate-900 dark:text-slate-100">
                  {children}
                </h3>
              ),
              h2: ({ children }) => (
                <h3 className="mt-4 text-base font-semibold text-slate-900 dark:text-slate-100">
                  {children}
                </h3>
              ),
              h3: ({ children }) => (
                <h4 className="mt-3 text-sm font-semibold text-slate-900 dark:text-slate-100">
                  {children}
                </h4>
              ),
              p: ({ children }) => <p className="leading-relaxed">{children}</p>,
              ul: ({ children }) => (
                <ul className="list-disc space-y-1 pl-5">{children}</ul>
              ),
              ol: ({ children }) => (
                <ol className="list-decimal space-y-1 pl-5">{children}</ol>
              ),
              li: ({ children }) => <li>{children}</li>,
              code: ({ children }) => (
                <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-xs text-slate-900 dark:bg-slate-800 dark:text-slate-100">
                  {children}
                </code>
              ),
              pre: ({ children }) => (
                <pre className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs dark:border-slate-800 dark:bg-slate-950">
                  {children}
                </pre>
              ),
              a: ({ href, children }) => (
                <a
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-indigo-600 underline hover:text-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded dark:text-indigo-400 dark:hover:text-indigo-300"
                >
                  {children}
                </a>
              ),
            }}
          >
            {investigation.final_answer}
          </ReactMarkdown>
        </div>
      </div>

      <footer className="flex flex-wrap items-center gap-x-6 gap-y-1 border-t border-slate-200 pt-4 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
        <span>Duration: {investigation.seconds.toFixed(2)}s</span>
        <span>
          LLM calls:{" "}
          {investigation.llm_calls !== null ? investigation.llm_calls : "n/a"}
        </span>
        <span>
          Total tokens:{" "}
          {investigation.total_tokens !== null
            ? investigation.total_tokens
            : "n/a"}
        </span>
      </footer>
    </section>
  );
}
