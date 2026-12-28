"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CauseBadge } from "@/components/CauseBadge";
import { DashboardApiError, fetchInvestigations } from "@/lib/api";
import type { InvestigationOut } from "@/lib/types";

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString();
}

function truncateAlert(text: string, maxLength = 80): string {
  if (text.length <= maxLength) return text;
  return `${text.slice(0, maxLength - 3)}...`;
}

export default function HistoryPage() {
  const [items, setItems] = useState<InvestigationOut[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const data = await fetchInvestigations(50);
        if (active) setItems(data);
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
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
            Investigation History
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Past investigations saved by the backend.
          </p>
        </div>
        <Link
          href="/"
          className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:bg-indigo-500 dark:hover:bg-indigo-400"
        >
          New Investigation
        </Link>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
        >
          {errorMessage}
        </div>
      )}

      {loading && (
        <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
          <span
            aria-hidden="true"
            className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent dark:border-indigo-400"
          />
          Loading investigation history...
        </div>
      )}

      {!loading && !errorMessage && items.length === 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
          No investigations yet. Run one from the{" "}
          <Link
            href="/"
            className="font-medium text-indigo-600 underline hover:text-indigo-500 dark:text-indigo-400"
          >
            Investigate
          </Link>{" "}
          page.
        </div>
      )}

      {!loading && items.length > 0 && (
        <>
          <div className="hidden overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:block">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-600 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
                <tr>
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">Scenario</th>
                  <th className="px-4 py-3">Alert</th>
                  <th className="px-4 py-3">Cause</th>
                  <th className="px-4 py-3 text-right">Duration</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {items.map((item) => (
                  <tr
                    key={item.id}
                    className="hover:bg-slate-50 dark:hover:bg-slate-800/50"
                  >
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-600 dark:text-slate-400">
                      <Link
                        href={`/history/${item.id}`}
                        className="font-medium text-indigo-600 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded dark:text-indigo-400"
                      >
                        {formatTimestamp(item.created_at)}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-xs text-slate-700 dark:text-slate-300">
                      {item.scenario}
                    </td>
                    <td className="px-4 py-3 text-slate-800 dark:text-slate-200">
                      <Link
                        href={`/history/${item.id}`}
                        className="hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded"
                      >
                        {truncateAlert(item.alert)}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <CauseBadge category={item.cause_category} />
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-xs text-slate-600 dark:text-slate-400">
                      {item.seconds.toFixed(2)}s
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="space-y-3 sm:hidden">
            {items.map((item) => (
              <Link
                key={item.id}
                href={`/history/${item.id}`}
                className="block rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-indigo-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between gap-2">
                  <CauseBadge category={item.cause_category} />
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    {item.seconds.toFixed(2)}s
                  </span>
                </div>
                <p className="mt-2 text-sm font-medium text-slate-900 dark:text-slate-100">
                  {truncateAlert(item.alert, 100)}
                </p>
                <div className="mt-2 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                  <span className="font-mono">{item.scenario}</span>
                  <span>{formatTimestamp(item.created_at)}</span>
                </div>
              </Link>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
