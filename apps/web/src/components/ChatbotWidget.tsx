"use client";

import { useEffect, useReducer, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { buildChatMessages, MAX_QUESTION_LENGTH } from "@/lib/chat-protocol";
import { chatReducer, initialChatState } from "@/lib/chat-state";
import styles from "./ChatbotWidget.module.css";
import ChatChart from "./ChatChart";

function ChatIcon() {
  return <svg width="23" height="23" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M20 11.5a8 8 0 0 1-8 8H5l-3 2v-10a10 10 0 0 1 18 0Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
    <path d="M7 11h10M7 15h6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
  </svg>;
}

const allowedMarkdown = ["p", "strong", "em", "del", "ul", "ol", "li", "h1", "h2", "h3",
  "h4", "blockquote", "table", "thead", "tbody", "tr", "th", "td", "code", "pre", "br", "hr", "a"];

export default function ChatbotWidget() {
  const [state, dispatch] = useReducer(chatReducer, initialChatState);
  const [draft, setDraft] = useState("");
  const panel = useRef<HTMLElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const sending = useRef(false);
  const activeRequest = useRef<AbortController | null>(null);
  const busy = state.phase === "thinking";
  const connected = state.connection === "connected";
  const connectionText = { checking: "Connecting…", connected: "Connected", offline: "Offline" }[state.connection];

  useEffect(() => () => activeRequest.current?.abort(), []);

  useEffect(() => {
    if (!state.open) return;
    panel.current?.focus();
    const lifetime = new AbortController();
    async function check() {
      try {
        const response = await fetch("/api/chat/status", { cache: "no-store",
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(6000)]) });
        const body = await response.json();
        if (!lifetime.signal.aborted) {
          dispatch({ type: "connection", connected: response.ok && body.connected === true });
        }
      } catch {
        if (!lifetime.signal.aborted) dispatch({ type: "connection", connected: false });
      }
    }
    void check();
    const interval = setInterval(() => void check(), 30000);
    return () => { lifetime.abort(); clearInterval(interval); };
  }, [state.open]);

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [state.messages, state.phase, state.error, state.open]);

  useEffect(() => {
    if (state.open && connected && !busy) input.current?.focus();
  }, [state.open, connected, busy]);

  function toggle() {
    if (state.open) launcher.current?.focus();
    dispatch({ type: "toggle" });
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const question = draft.trim();
    if (!question || !connected || sending.current) return;
    const messages = buildChatMessages(state.messages, question);
    sending.current = true;
    const controller = new AbortController();
    activeRequest.current = controller;
    dispatch({ type: "send", messages });
    setDraft("");
    let offline = false;
    try {
      const response = await fetch("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(165000)]),
      });
      offline = response.status === 503;
      const body = await response.json().catch(() => ({}));
      if (!response.ok || typeof body.message !== "string") {
        throw new Error(typeof body.error === "string" ? body.error.slice(0, 400)
          : "The assistant could not answer. Please try again.");
      }
      dispatch({ type: "answer", content: body.message, charts: body.charts, chartErrors: body.chartErrors });
    } catch (error) {
      if (controller.signal.aborted) return;
      const timeout = error instanceof DOMException && error.name === "TimeoutError";
      dispatch({ type: "failure", offline: offline || error instanceof TypeError,
        error: timeout ? "This is taking too long. Try a shorter question or period."
          : error instanceof Error ? error.message : "The assistant is unavailable. Please try again." });
      setDraft(question);
    } finally {
      sending.current = false;
      activeRequest.current = null;
    }
  }

  return <div className={styles.widget}>
    {state.open && <section ref={panel} id="earth-chat-panel" role="dialog" aria-modal="false"
      aria-labelledby="earth-chat-title" aria-describedby="earth-chat-note" tabIndex={-1}
      className={styles.panel} onKeyDown={(event) => {
        if (event.key === "Escape") { event.stopPropagation(); toggle(); }
      }}>
      <header className={styles.panelHeader}>
        <div className={styles.identity}><ChatIcon /><div>
          <div className={styles.titleRow}><h2 id="earth-chat-title">Earth assistant</h2><span className={styles.beta}>Beta</span></div>
          <p className={styles.connection} role="status">
            <span className={`${styles.dot} ${styles[state.connection]}`} aria-hidden="true" />{connectionText}
          </p>
        </div></div>
        <button type="button" className={styles.iconButton} onClick={toggle} aria-label="Close assistant">×</button>
      </header>

      <div ref={transcript} className={styles.transcript} role="log" aria-label="Conversation"
        aria-live="polite" aria-relevant="additions" aria-busy={busy}>
        {!state.messages.length && <div className={styles.welcome}>
          <p className={styles.welcomeTitle}>Start with a question.</p>
          <p>Explore precipitation, temperature and their relationship using this project’s NASA backend.</p>
          <p className={styles.scope}>Ask for a time-series chart or a climograph. Charts use backend data, not generated images.</p>
          <div className={styles.suggestions}>
            {["What data is available?", "How can I plot temperature and rain?"].map((question) =>
              <button type="button" key={question} disabled={busy} onClick={() => {
                setDraft(question); input.current?.focus();
              }}>{question}</button>)}
          </div>
        </div>}
        {state.messages.map((message, index) => <article key={index}
          className={`${styles.message} ${message.role === "user" ? styles.user : styles.assistant}`}
          aria-label={message.role === "user" ? "You" : "Earth assistant"}>
          <span className={styles.speaker}>{message.role === "user" ? "You" : "Earth assistant"}</span>
          {message.role === "user" ? <p>{message.content}</p> : <div className={styles.markdown}>
            <Markdown remarkPlugins={[remarkGfm]} skipHtml allowedElements={allowedMarkdown} unwrapDisallowed
              components={{
                a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
                table: ({ children }) => <div className={styles.tableScroll}><table>{children}</table></div>,
              }}>{message.content}</Markdown>
          </div>}
          {message.charts?.map((chart, chartIndex) => <ChatChart key={`${chart.id}-${chartIndex}`} chart={chart} />)}
          {message.chartErrors?.map((error, errorIndex) => <p className={styles.chartFailure} key={errorIndex} role="status">{error}</p>)}
        </article>)}
        {busy && <div className={styles.thinking} role="status" aria-live="polite">
          <span className={styles.thinkingDots} aria-hidden="true"><i /><i /><i /></span>
          <span>Thinking…<small>Consulting the NASA backend. This may take a moment.</small></span>
        </div>}
      </div>
      {state.error && <p className={styles.error} role="alert">{state.error}</p>}
      {state.connection === "offline" && <p className={styles.offlineNote}>
        The assistant is unavailable. Your workspace still works; connection checks resume automatically.
      </p>}
      <form className={styles.composer} onSubmit={send}>
        <label className={styles.inputLabel} htmlFor="earth-chat-input">Your question</label>
        <textarea ref={input} id="earth-chat-input" rows={2} value={draft}
          placeholder="Ask about rain, temperature or a chart…" maxLength={MAX_QUESTION_LENGTH}
          disabled={busy || !connected} onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault(); event.currentTarget.form?.requestSubmit();
            }
          }} />
        <div className={styles.composerActions}>
          <button type="button" className={styles.clearButton} disabled={busy || !state.messages.length}
            onClick={() => { dispatch({ type: "reset" }); setDraft(""); input.current?.focus(); }}>New chat</button>
          <button type="submit" className={styles.sendButton} disabled={busy || !connected || !draft.trim()}>
            {busy ? "Thinking…" : "Send"}
            <span aria-hidden="true">↑</span>
          </button>
        </div>
        <p id="earth-chat-note" className={styles.note}>Beta answers can be wrong. Check sources, dates and data limitations.</p>
      </form>
    </section>}
    <button ref={launcher} type="button" className={styles.launcher} onClick={toggle}
      aria-controls="earth-chat-panel" aria-expanded={state.open}
      aria-label={state.open ? "Minimize Earth assistant" : "Open Earth assistant (beta)"}>
      <ChatIcon /><span>Ask Earth</span><span className={styles.launcherBeta}>Beta</span>
      <span className={`${styles.dot} ${styles[state.connection]}`} aria-hidden="true" />
    </button>
  </div>;
}
