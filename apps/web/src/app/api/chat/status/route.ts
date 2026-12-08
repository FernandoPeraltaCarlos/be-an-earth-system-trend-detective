import { handleStatus } from "@/lib/chat-server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  return handleStatus();
}
