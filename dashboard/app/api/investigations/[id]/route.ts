import { NextRequest, NextResponse } from "next/server";
import { forwardToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

const POSITIVE_INT_RE = /^[1-9]\d*$/;

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  if (!POSITIVE_INT_RE.test(id)) {
    return NextResponse.json(
      { detail: "Investigation ID must be a positive integer." },
      { status: 400 }
    );
  }

  return forwardToBackend(`/investigations/${id}`, {
    method: "GET",
    timeoutMs: 10_000,
  });
}
