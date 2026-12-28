import { forwardToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET() {
  return forwardToBackend("/scenarios", { method: "GET", timeoutMs: 10_000 });
}
