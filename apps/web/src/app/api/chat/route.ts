import { handleChat } from "@/lib/chat-server";

export const runtime = "nodejs";

export async function POST(request: Request) {
  return handleChat(request);
}
