"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { UserButton, authHeaders, useAuth } from "@/lib/auth";
import { isAxiosError } from "axios";
import { Loader2, MessageSquarePlus, Send, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { API_BASE_URL } from "@/lib/config";

type Citation = {
  chunk_id: string;
  document: string;
  page: number | null;
  section: string;
  quote: string;
};
type Message = {
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  mode: string | null;
  first_token_ms: number | null;
  total_ms: number | null;
};
type Session = { id: string; title: string; updated_at: string };

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

/** Parse a server-sent-events stream from a fetch response. */
async function* readEvents(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<[string, Record<string, unknown>]> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) yield [event, JSON.parse(data)];
    }
  }
}

export default function ChatPage() {
  const api = useApi();
  const { getToken } = useAuth();
  const [sessions, setSessions] = useState<Session[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const loadSessions = useCallback(() => {
    api
      .get<Session[]>("/chat/sessions")
      .then((r) => setSessions(r.data))
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(loadSessions, [loadSessions]);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView, and React would call it as a cleanup.
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  async function open(id: string) {
    setError(null);
    try {
      const { data } = await api.get<{ messages: Message[] }>(
        `/chat/sessions/${id}`,
      );
      setCurrent(id);
      setMessages(data.messages);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function remove(id: string) {
    try {
      await api.delete(`/chat/sessions/${id}`);
      if (id === current) {
        setCurrent(null);
        setMessages([]);
      }
      loadSessions();
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    const question = input.trim();
    if (question.length < 2 || streaming) return;
    setError(null);
    setStreaming(true);
    setInput("");
    try {
      let id = current;
      if (!id) {
        const { data } = await api.post<Session>("/chat/sessions", {});
        id = data.id;
        setCurrent(id);
      }
      setMessages((m) => [
        ...m,
        {
          role: "user",
          content: question,
          citations: [],
          mode: null,
          first_token_ms: null,
          total_ms: null,
        },
        {
          role: "assistant",
          content: "",
          citations: [],
          mode: null,
          first_token_ms: null,
          total_ms: null,
        },
      ]);
      const token = await getToken();
      const response = await fetch(
        `${API_BASE_URL}/chat/sessions/${id}/messages`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...authHeaders(token),
          },
          body: JSON.stringify({ content: question }),
        },
      );
      if (!response.ok || !response.body) {
        const body = await response.json().catch(() => ({}));
        throw new Error(
          typeof body.detail === "string"
            ? body.detail
            : "The answer could not be loaded.",
        );
      }
      for await (const [name, data] of readEvents(response.body)) {
        setMessages((m) => {
          const last = { ...m[m.length - 1] };
          if (name === "citations")
            last.citations = data.citations as Citation[];
          else if (name === "token") last.content += data.text as string;
          else if (name === "done") {
            last.mode = data.mode as string;
            last.first_token_ms = data.first_token_ms as number;
            last.total_ms = data.total_ms as number;
          }
          return [...m.slice(0, -1), last];
        });
      }
      loadSessions();
    } catch (e) {
      setError(e instanceof Error ? e.message : errorText(e));
    } finally {
      setStreaming(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Ask your policies</h1>
        <UserButton />
      </header>
      <div className="mx-auto grid w-full max-w-6xl flex-1 gap-6 px-6 py-6 md:grid-cols-[16rem_1fr]">
        <aside className="space-y-2">
          <Button
            size="sm"
            variant="outline"
            className="w-full"
            onClick={() => {
              setCurrent(null);
              setMessages([]);
            }}
          >
            <MessageSquarePlus className="mr-2 h-4 w-4" />
            New chat
          </Button>
          <ul className="space-y-1 text-sm">
            {sessions.map((s) => (
              <li
                key={s.id}
                className={`flex items-center gap-1 rounded px-2 py-1 ${s.id === current ? "bg-slate-200" : "hover:bg-slate-100"}`}
              >
                <button
                  className="flex-1 truncate text-left"
                  onClick={() => open(s.id)}
                >
                  {s.title}
                </button>
                <button
                  aria-label={`Delete ${s.title}`}
                  className="text-slate-400 hover:text-red-600"
                  onClick={() => remove(s.id)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </li>
            ))}
          </ul>
          <p className="text-xs text-slate-500">
            Chats are private to you and stored encrypted.
          </p>
        </aside>

        <section className="flex flex-col rounded-lg border bg-white">
          <div className="flex-1 space-y-4 overflow-y-auto p-5 text-sm">
            {messages.length === 0 && (
              <p className="text-slate-500">
                Ask a question about your uploaded policies, for example
                &ldquo;How often are access rights reviewed?&rdquo; Answers cite
                the passages they come from.
              </p>
            )}
            {messages.map((m, i) => (
              <div
                key={i}
                className={m.role === "user" ? "text-right" : "space-y-2"}
              >
                <p
                  className={`inline-block whitespace-pre-wrap rounded-lg px-3 py-2 text-left ${m.role === "user" ? "bg-slate-900 text-white" : "bg-slate-100"}`}
                >
                  {m.content ||
                    (streaming && i === messages.length - 1 ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      ""
                    ))}
                </p>
                {m.role === "assistant" && m.citations.length > 0 && (
                  <ol className="list-decimal space-y-1 pl-5 text-xs text-slate-600">
                    {m.citations.map((c) => (
                      <li key={c.chunk_id}>
                        {c.document}
                        {c.section ? `, ${c.section}` : ""}
                        {c.page ? `, p. ${c.page}` : ""}: “{c.quote}”
                      </li>
                    ))}
                  </ol>
                )}
                {m.role === "assistant" && m.total_ms !== null && (
                  <p className="text-xs text-slate-400">
                    {m.mode === "llm"
                      ? "Local model"
                      : m.mode === "extractive"
                        ? "Quoted passages"
                        : "No match"}{" "}
                    · first words in {Math.round(m.first_token_ms ?? 0)} ms
                  </p>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>
          {error && (
            <p role="alert" className="mx-5 mb-2 text-sm text-red-700">
              {error}
            </p>
          )}
          <form onSubmit={send} className="flex gap-2 border-t p-3">
            <input
              aria-label="Question"
              className="flex-1 rounded border px-3 py-2 text-sm"
              placeholder="Ask about your policies…"
              maxLength={1000}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={streaming}
            />
            <Button
              type="submit"
              disabled={streaming || input.trim().length < 2}
            >
              {streaming ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
            </Button>
          </form>
        </section>
      </div>
    </div>
  );
}
