import { NextRequest, NextResponse } from "next/server";
import { forwardToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

const INVESTIGATE_TIMEOUT_MS = 90_000;

export async function POST(request: NextRequest) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { detail: "Request body must be valid JSON." },
      { status: 422 }
    );
  }

  if (!body || typeof body !== "object") {
    return NextResponse.json(
      { detail: "Request body must be a JSON object." },
      { status: 422 }
    );
  }

  const record = body as Record<string, unknown>;
  if (typeof record.alert !== "string" || typeof record.scenario !== "string") {
    return NextResponse.json(
      { detail: "Both 'alert' and 'scenario' must be strings." },
      { status: 422 }
    );
  }

  return forwardToBackend("/investigate", {
    method: "POST",
    body: { alert: record.alert, scenario: record.scenario },
    timeoutMs: INVESTIGATE_TIMEOUT_MS,
  });
}
