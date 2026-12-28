import type {
  InvestigateRequest,
  InvestigationOut,
  ScenariosResponse,
} from "./types";

export class DashboardApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "DashboardApiError";
    this.status = status;
  }
}

export function mapApiErrorMessage(status: number, detail?: string): string {
  if (status === 401 || status === 403) {
    return "The dashboard is not configured correctly (API key).";
  }
  if (status === 422) {
    return detail && detail.trim()
      ? detail
      : "Invalid input. Check your alert and scenario.";
  }
  if (status === 429) {
    return "Rate limit or daily limit reached. Try again later.";
  }
  if (status === 503) {
    return "The AI model is busy or out of quota, or another investigation is running. Try again shortly.";
  }
  if (status === 0 || status === 502 || status === 504) {
    return "Can't reach the backend. Is it running?";
  }
  if (status === 404) {
    return detail && detail.trim() ? detail : "Investigation not found.";
  }
  return "Something went wrong.";
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      cache: "no-store",
    });
  } catch {
    throw new DashboardApiError(mapApiErrorMessage(0), 0);
  }

  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const rawDetail =
      data &&
      typeof data === "object" &&
      "detail" in data &&
      typeof (data as { detail: unknown }).detail === "string"
        ? (data as { detail: string }).detail
        : undefined;
    throw new DashboardApiError(
      mapApiErrorMessage(response.status, rawDetail),
      response.status
    );
  }

  return data as T;
}

export async function fetchScenarios(): Promise<string[]> {
  const data = await requestJson<ScenariosResponse>("/api/scenarios");
  return data.scenarios;
}

export async function runInvestigation(
  payload: InvestigateRequest
): Promise<InvestigationOut> {
  return requestJson<InvestigationOut>("/api/investigate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchInvestigations(
  limit = 50
): Promise<InvestigationOut[]> {
  const clamped = Math.max(1, Math.min(100, Math.trunc(limit)));
  return requestJson<InvestigationOut[]>(`/api/investigations?limit=${clamped}`);
}

export async function fetchInvestigationById(
  id: string
): Promise<InvestigationOut> {
  return requestJson<InvestigationOut>(
    `/api/investigations/${encodeURIComponent(id)}`
  );
}
