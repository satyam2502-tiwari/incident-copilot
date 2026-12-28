import { NextResponse } from "next/server";

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

function cleanEnvValue(raw: string | undefined): string {
  const trimmed = (raw ?? "").trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1).trim();
  }
  return trimmed;
}

function getBackendConfig(): { baseUrl: string; apiKey: string } {
  const rawUrl = cleanEnvValue(process.env.BACKEND_URL) || DEFAULT_BACKEND_URL;
  // Normalize localhost to 127.0.0.1 to avoid Windows IPv6 (::1) mismatches.
  const baseUrl = rawUrl
    .replace(/\/+$/, "")
    .replace(/^(https?:\/\/)localhost(?=[:/]|$)/i, "$1127.0.0.1");
  const apiKey = cleanEnvValue(process.env.BACKEND_API_KEY);
  return { baseUrl, apiKey };
}

function extractSafeDetail(status: number, body: unknown): string {
  if (status === 401 || status === 403) {
    return "The dashboard is not configured correctly (API key).";
  }
  if (status === 429) {
    return "Rate limit or daily limit reached. Try again later.";
  }
  if (status === 503) {
    return "The AI model is busy or out of quota, or another investigation is running. Try again shortly.";
  }
  if (status === 404) {
    return "Investigation not found.";
  }
  if (status === 422 && body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail.trim().slice(0, 300);
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const messages = detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as { msg: unknown }).msg);
          }
          return "";
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join("; ").slice(0, 300);
      }
    }
    return "Please check your alert and scenario inputs.";
  }
  return "Something went wrong.";
}

export async function forwardToBackend(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: unknown;
    timeoutMs?: number;
  } = {}
): Promise<NextResponse> {
  const { baseUrl, apiKey } = getBackendConfig();
  const method = options.method ?? "GET";
  const timeoutMs = options.timeoutMs ?? 15_000;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  const headers: Record<string, string> = {};
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  try {
    const upstream = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });

    const contentType = upstream.headers.get("content-type") || "";
    const parsed: unknown = contentType.includes("application/json")
      ? await upstream.json().catch(() => null)
      : null;

    if (!upstream.ok) {
      const safeDetail = extractSafeDetail(upstream.status, parsed);
      return NextResponse.json({ detail: safeDetail }, { status: upstream.status });
    }

    return NextResponse.json(parsed, { status: upstream.status });
  } catch (err: unknown) {
    const isTimeout =
      err instanceof Error && (err.name === "AbortError" || err.name === "TimeoutError");
    const status = isTimeout ? 504 : 502;
    return NextResponse.json(
      { detail: "Can't reach the backend. Is it running?" },
      { status }
    );
  } finally {
    clearTimeout(timer);
  }
}
