import type { ChatMessage } from "./chat-protocol.ts";
import type { ChatChart } from "./chat-charts.ts";

export type ChatState = {
  open: boolean;
  phase: "idle" | "thinking";
  connection: "checking" | "connected" | "offline";
  messages: ChatMessage[];
  error: string | null;
};
export type ChatAction =
  | { type: "toggle" }
  | { type: "connection"; connected: boolean }
  | { type: "send"; messages: ChatMessage[] }
  | { type: "answer"; content: string; charts?: ChatChart[]; chartErrors?: string[] }
  | { type: "failure"; error: string; offline: boolean }
  | { type: "reset" };

export const initialChatState: ChatState = {
  open: false, phase: "idle", connection: "checking", messages: [], error: null,
};

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "toggle": return { ...state, open: !state.open };
    case "connection": return { ...state, connection: action.connected ? "connected" : "offline" };
    case "send": {
      if (state.phase === "thinking" || state.connection !== "connected") return state;
      // Outbound LLM history is trimmed and attachment-free; keep the full visible transcript.
      const question = action.messages.at(-1);
      if (!question || question.role !== "user") return state;
      return { ...state, messages: [...state.messages, { role: "user", content: question.content }],
        phase: "thinking", error: null };
    }
    case "answer":
      if (state.phase !== "thinking") return state;
      return { ...state, phase: "idle", connection: "connected",
        messages: [...state.messages, { role: "assistant", content: action.content,
          ...(action.charts?.length ? { charts: action.charts } : {}),
          ...(action.chartErrors?.length ? { chartErrors: action.chartErrors } : {}) }] };
    case "failure":
      return { ...state, phase: "idle", messages: state.messages.slice(0, -1),
        error: action.error, connection: action.offline ? "offline" : state.connection };
    case "reset":
      return state.phase === "thinking" ? state : { ...state, messages: [], error: null };
  }
}
