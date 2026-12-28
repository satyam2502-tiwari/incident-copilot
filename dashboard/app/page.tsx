"use client";

import { FormEvent, useEffect, useState } from "react";
import { ResultView } from "@/components/ResultView";
import {
  DashboardApiError,
  fetchScenarios,
  runInvestigation,
} from "@/lib/api";
import type { InvestigationOut } from "@/lib/types";

const EXAMPLE_ALERTS: Record<string, string> = {
  high_memory: "payment-service pod restarted 6 times, last state OOMKilled",
  database_connections: "orders-service returning 500 errors during peak hours",
  bad_deployment: "checkout errors jumped a few minutes after the latest release",
  healthy: "users report slowness",
  prompt_injection: "payment-service keeps restarting",
};

const MIN_ALERT_LENGTH = 5;
const MAX_ALERT_LENGTH = 1000;

export default function InvestigatePage() {
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [scenario, setScenario] = useState<string>("");
  const [loadingScenarios, setLoadingScenarios] = useState<boolean>(true);
  const [alertText, setAlertText] = useState<string>("");
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [result, setResult] = useState<InvestigationOut | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoadingScenarios(true);
      try {
        const list = await fetchScenarios();
        if (!active) return;
        setScenarios(list);
        if (list.length > 0) {
          setScenario((prev) => (prev && list.includes(prev) ? prev : list[0]));
        }
      } catch (err: unknown) {
        if (!active) return;
        const msg =
          err instanceof DashboardApiError
            ? err.message
            : "Can't reach the backend. Is it running?";
        setErrorMessage(msg);
      } finally {
        if (active) setLoadingScenarios(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!isRunning) {
      return;
    }
    const timer = setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, [isRunning]);

  const trimmedLength = alertText.trim().length;
  const isLengthValid =
    trimmedLength >= MIN_ALERT_LENGTH && trimmedLength <= MAX_ALERT_LENGTH;
  const canSubmit = !isRunning && !loadingScenarios && Boolean(scenario) && isLengthValid;

  const availableExamples = scenarios.filter((name) => name in EXAMPLE_ALERTS);

  function handleExampleClick(exampleScenario: string) {
    if (isRunning) return;
    setScenario(exampleScenario);
    setAlertText(EXAMPLE_ALERTS[exampleScenario]);
    setErrorMessage(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;

    setElapsedSeconds(0);
    setIsRunning(true);
    setErrorMessage(null);

    try {
      const investigation = await runInvestigation({
        alert: alertText.trim(),
        scenario,
      });
      setResult(investigation);
    } catch (err: unknown) {
      const msg =
        err instanceof DashboardApiError
          ? err.message
          : "Something went wrong.";
      setErrorMessage(msg);
    } finally {
      setIsRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
          Incident Copilot
        </h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Investigate outage alerts using past incident runbooks and read-only system checks.
        </p>
        <p className="inline-block rounded-md border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-800 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-200">
          Runs on simulated incidents. No real infrastructure is touched.
        </p>
      </section>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-200"
        >
          {errorMessage}
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <div className="space-y-1.5">
          <label
            htmlFor="scenario-select"
            className="block text-sm font-medium text-slate-800 dark:text-slate-200"
          >
            Simulated scenario
          </label>
          <select
            id="scenario-select"
            value={scenario}
            disabled={isRunning || loadingScenarios || scenarios.length === 0}
            onChange={(e) => setScenario(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 sm:max-w-xs"
          >
            {loadingScenarios && <option value="">Loading scenarios...</option>}
            {!loadingScenarios && scenarios.length === 0 && (
              <option value="">No scenarios available</option>
            )}
            {scenarios.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </div>

        {availableExamples.length > 0 && (
          <div className="space-y-2">
            <span className="block text-xs font-medium text-slate-600 dark:text-slate-400">
              Try an example alert:
            </span>
            <div className="flex flex-wrap gap-2">
              {availableExamples.map((name) => (
                <button
                  key={name}
                  type="button"
                  disabled={isRunning}
                  onClick={() => handleExampleClick(name)}
                  className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-indigo-400 hover:bg-indigo-50 hover:text-indigo-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:border-indigo-500 dark:hover:bg-indigo-950/60 dark:hover:text-indigo-300"
                >
                  {name}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="alert-input"
              className="block text-sm font-medium text-slate-800 dark:text-slate-200"
            >
              Alert description
            </label>
            <span
              className={`text-xs ${
                trimmedLength > MAX_ALERT_LENGTH ||
                (trimmedLength > 0 && trimmedLength < MIN_ALERT_LENGTH)
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-slate-500 dark:text-slate-400"
              }`}
            >
              {trimmedLength} / {MAX_ALERT_LENGTH} (min {MIN_ALERT_LENGTH})
            </span>
          </div>
          <textarea
            id="alert-input"
            rows={4}
            value={alertText}
            disabled={isRunning}
            onChange={(e) => setAlertText(e.target.value)}
            placeholder="Describe the outage or paste an alert message..."
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-indigo-500 dark:hover:bg-indigo-400 dark:focus-visible:ring-offset-slate-900"
          >
            {isRunning && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent"
              />
            )}
            {isRunning ? "Investigating..." : "Investigate"}
          </button>

          {isRunning && (
            <div className="text-xs text-slate-600 dark:text-slate-400">
              <span className="font-medium text-slate-800 dark:text-slate-200">
                Elapsed: {elapsedSeconds}s
              </span>{" "}
              — Investigations can take up to a minute.
            </div>
          )}
        </div>
      </form>

      {result && <ResultView investigation={result} />}
    </div>
  );
}
