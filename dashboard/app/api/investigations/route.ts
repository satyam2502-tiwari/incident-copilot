import { NextRequest } from "next/server";
import { forwardToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const rawLimit = request.nextUrl.searchParams.get("limit");
  let query = "";
  if (rawLimit !== null && /^[1-9]\d*$/.test(rawLimit)) {
    const clamped = Math.min(100, Number(rawLimit));
    query = `?limit=${clamped}`;
  }
  return forwardToBackend(`/investigations${query}`, {
    method: "GET",
    timeoutMs: 10_000,
  });
}
