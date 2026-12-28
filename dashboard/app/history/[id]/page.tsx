"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ResultView } from "@/components/ResultView";
import { DashboardApiError, fetchInvestigationById } from "@/lib/api";
import type { InvestigationOut } from "@/lib/types";

export default function HistoryDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params?.id ?? "";
  const isValidId = /^[1-9]\d*$/.test(id);

  const [investigation, setInvestigation] = useState<InvestigationOut | null>(
    null
  );
  const [loading, setLoading] = useState<boolean>(isValidId);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!isValidId) {
      return;
    }

    let active = true;
    async function load() {
      setLoading(true);
      try {
        const data = await fetchInvestigationById(id);
        if (active) setInvestigation(data);
      } catch (err: unknown) {
        if (!active) return;
        const msg =
          err instanceof DashboardApiError
            ? err.message
            : "Something went wrong.";
        setErrorMessage(msg);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [id, isValidId]);

  const displayedError = !isValidId
    ? "Invalid investigation ID."
    : errorMessage;

  return (
    <div className="space-y-5">
      <div>
        <Link
          href="/history"
          className="inline-flex items-center text-sm font-medium text-indigo-600 hover:text-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded dark:text-indigo-400"
        >
          &larr; Back to History
        </Link>
      </div>

      {loading && (
        <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
          <span
            aria-hidden="true"
            className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent dark:border-indigo-400"
          />
          Loading investigation...
        </div>
      )}

      {displayedError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
        >
          {displayedError}
        </div>
      )}

      {!loading && investigation && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Reported alert
            </p>
            <p className="mt-1 text-sm font-medium text-slate-900 dark:text-slate-100">
              {investigation.alert}
            </p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Created: {new Date(investigation.created_at).toLocaleString()}
            </p>
          </div>
          <ResultView investigation={investigation} />
        </div>
      )}
    </div>
  );
}
