import type { ChatChart } from "./chat-charts.ts";
export type ChatMessage = { role: "user" | "assistant"; content: string; charts?: ChatChart[]; chartErrors?: string[] };
export const MAX_QUESTION_LENGTH = 4000;

export function validateChatRequest(body: unknown): ChatMessage[] {
  if (!body || typeof body !== "object" || Array.isArray(body)
    || Object.keys(body).length !== 1 || !("messages" in body)) {
    throw new Error("Only conversation messages are accepted.");
  }
  const messages = body.messages;
  if (!Array.isArray(messages) || !messages.length || messages.length > 23) {
    throw new Error("Start a new conversation or shorten the history.");
  }
  let length = 0;
  for (const [index, row] of messages.entries()) {
    if (!row || typeof row !== "object" || Array.isArray(row)
      || Object.keys(row).sort().join(",") !== "content,role"
      || row.role !== (index % 2 === 0 ? "user" : "assistant")
      || typeof row.content !== "string" || !row.content.trim()
      || (row.role === "user" && row.content.length > MAX_QUESTION_LENGTH)) {
      throw new Error("Send alternating user/assistant text; questions are limited to 4,000 characters.");
    }
    length += row.content.length;
  }
  if (messages.at(-1)?.role !== "user" || length > 20000) {
    throw new Error("Conversation too long or missing a final question.");
  }
  return messages.map(({ role, content }) => ({ role, content }));
}

export function buildChatMessages(history: ChatMessage[], question: string): ChatMessage[] {
  const messages: ChatMessage[] = [...history.map(({ role, content }) => ({ role, content })),
    { role: "user", content: question.trim() }];
  while (messages.length > 1
    && (messages.length > 23 || messages.reduce((n, row) => n + row.content.length, 0) > 20000)) {
    messages.splice(0, 2);
  }
  return validateChatRequest({ messages });
}
