import {
  Activity,
  BookOpen,
  Bot,
  ChevronDown,
  ChevronUp,
  FileText,
  Send,
  Sparkles,
  Square,
  Trash2,
  User,
  Zap,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { PipelineInspector } from "../components/PipelineInspector";
import { ApiError, streamChat } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { ChatMessage, PipelineTrace, RetrievedChunk } from "../lib/types";

interface UiChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  rawQuery?: string;
  citations: RetrievedChunk[];
  trace: PipelineTrace | null;
  isStreaming?: boolean;
  error?: string;
}

const STARTER_PROMPTS_BY_TENANT: Record<string, string[]> = {
  "acme-fintech": [
    "What is Acme's quarterly revenue guidance and liquidity policy?",
    "Summarize the executive compensation and board approval thresholds.",
    "What are the general onboarding and expense reimbursement rules?",
  ],
  "nova-healthtech": [
    "What are Nova's clinical trial data governance and HIPAA safeguards?",
    "Summarize the compliance audit cadence and incident reporting SLA.",
    "What are the general employee handbook and remote work policies?",
  ],
};

const DEFAULT_STARTER_PROMPTS: string[] = [
  "Summarize the key policies in our uploaded workspace documents.",
  "What compliance or security controls are documented here?",
  "List the main milestones and owners mentioned in our documents.",
];

function createId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function renderInlineCitations(
  text: string,
  citationCount: number,
  onCitationClick: (index: number) => void,
) {
  const parts = text.split(/(\[\d+\])/g);
  return parts.map((part, idx) => {
    const match = /^\[(\d+)\]$/.exec(part);
    if (match) {
      const num = Number(match[1]);
      if (num >= 1 && num <= citationCount) {
        return (
          <button
            key={`${idx}-${part}`}
            type="button"
            onClick={() => onCitationClick(num - 1)}
            className="inline-flex items-center mx-0.5 rounded bg-indigo-500/20 hover:bg-indigo-500/35 border border-indigo-400/40 px-1.5 py-0.2 text-[11px] font-semibold font-mono text-indigo-300 align-baseline transition-colors"
            title={`Inspect source [${num}]`}
          >
            {part}
          </button>
        );
      }
    }
    return <span key={idx}>{part}</span>;
  });
}

export function ChatPage() {
  const { token, me } = useAuth();
  const [messages, setMessages] = useState<UiChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(
    null,
  );
  const [expandedSources, setExpandedSources] = useState<
    Record<string, boolean>
  >({});

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const tenantSlug = me?.tenant.slug ?? "";
  const starterPrompts =
    STARTER_PROMPTS_BY_TENANT[tenantSlug] ?? DEFAULT_STARTER_PROMPTS;

  // Reset conversation when tenant/user switches
  useEffect(() => {
    abortRef.current?.abort();
    setMessages([]);
    setSelectedMessageId(null);
    setExpandedSources({});
    setIsStreaming(false);
  }, [me?.tenant.id, me?.user.id]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const selectedMessage =
    messages.find(
      (m) => m.id === selectedMessageId && m.role === "assistant",
    ) ??
    [...messages].reverse().find((m) => m.role === "assistant") ??
    null;

  const toggleSourceCard = (messageId: string, chunkIdx: number) => {
    const key = `${messageId}:${chunkIdx}`;
    setExpandedSources((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const openSourceCard = (messageId: string, chunkIdx: number) => {
    const key = `${messageId}:${chunkIdx}`;
    setExpandedSources((prev) => ({ ...prev, [key]: true }));
    const el = document.getElementById(`source-${messageId}-${chunkIdx}`);
    el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleClear = () => {
    abortRef.current?.abort();
    setMessages([]);
    setSelectedMessageId(null);
    setExpandedSources({});
    setIsStreaming(false);
  };

  const sendQuery = async (queryText: string) => {
    const trimmed = queryText.trim();
    if (!trimmed || !token || isStreaming) {
      return;
    }

    const history: ChatMessage[] = messages
      .filter((m) => !m.error && m.content.trim().length > 0)
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsgId = createId();
    const assistantMsgId = createId();

    setMessages((prev) => [
      ...prev,
      {
        id: userMsgId,
        role: "user",
        content: trimmed,
        citations: [],
        trace: null,
      },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        rawQuery: trimmed,
        citations: [],
        trace: null,
        isStreaming: true,
      },
    ]);
    setSelectedMessageId(assistantMsgId);
    setInput("");
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        { query: trimmed, history, top_k: 4 },
        token,
        {
          onTrace: (ev) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, trace: ev.trace, citations: ev.citations }
                  : m,
              ),
            );
          },
          onToken: (ev) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, content: m.content + ev.text }
                  : m,
              ),
            );
          },
          onDone: (ev) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      content: ev.answer || m.content,
                      trace: ev.trace,
                      isStreaming: false,
                    }
                  : m,
              ),
            );
          },
          onError: (ev) => {
            const detail =
              ev.detail || ev.message || "Streaming error occurred.";
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, error: detail, isStreaming: false }
                  : m,
              ),
            );
          },
        },
        controller.signal,
      );
    } catch (err: unknown) {
      if (controller.signal.aborted) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, isStreaming: false } : m,
          ),
        );
      } else {
        const detail =
          err instanceof ApiError
            ? err.detail
            : "Failed to stream answer from backend.";
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? { ...m, error: detail, isStreaming: false }
              : m,
          ),
        );
      }
    } finally {
      setIsStreaming(false);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId ? { ...m, isStreaming: false } : m,
        ),
      );
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  };

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void sendQuery(input);
  };

  return (
    <div className="flex-1 flex flex-col xl:flex-row min-h-0 overflow-hidden">
      {/* Main Chat Pane */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0">
        {/* Chat Subheader */}
        <div className="px-4 sm:px-6 py-3 border-b border-slate-800 bg-slate-900/40 flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" />
            <h1 className="text-sm font-semibold text-slate-100">
              Grounded RAG Chat
            </h1>
            <span className="hidden sm:inline text-xs text-slate-500">
              · Hybrid Dense + Sparse · ACL-Filtered
            </span>
          </div>
          <div className="flex items-center gap-2">
            {messages.length > 0 ? (
              <button
                type="button"
                onClick={handleClear}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2.5 py-1 text-xs text-slate-300 transition-colors"
                title="Clear chat (single-turn queries use Redis epoch cache)"
              >
                <Trash2 className="h-3.5 w-3.5" />
                New Chat
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setInspectorOpen((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                inspectorOpen
                  ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-300"
                  : "border-slate-700 bg-slate-900 text-slate-300 hover:bg-slate-800"
              }`}
            >
              <Activity className="h-3.5 w-3.5" />
              Inspector
            </button>
          </div>
        </div>

        {/* Message List */}
        <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-6">
          {messages.length === 0 ? (
            <div className="max-w-2xl mx-auto pt-6 sm:pt-12 space-y-6">
              <div className="text-center space-y-2">
                <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-400">
                  <Bot className="h-5 w-5" />
                </div>
                <h2 className="text-lg font-semibold text-white">
                  Ask {me?.tenant.name ?? "your workspace"} documents
                </h2>
                <p className="text-xs sm:text-sm text-slate-400">
                  Click a starter prompt below to run live hybrid retrieval.
                  Click <span className="text-slate-200 font-medium">New Chat</span>{" "}
                  and run the same prompt again to see a{" "}
                  <span className="text-sky-300 font-medium">
                    Redis Epoch Cache Hit
                  </span>{" "}
                  in the Pipeline Inspector.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-2.5">
                {starterPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    disabled={isStreaming}
                    onClick={() => {
                      void sendQuery(prompt);
                    }}
                    className="text-left rounded-xl border border-slate-800 bg-slate-900/70 hover:bg-slate-800/80 hover:border-indigo-500/50 px-4 py-3 text-sm text-slate-200 transition-all flex items-center justify-between gap-3 group"
                  >
                    <span>{prompt}</span>
                    <Send className="h-3.5 w-3.5 text-slate-500 group-hover:text-indigo-400 shrink-0 transition-colors" />
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="max-w-3xl mx-auto space-y-6">
              {messages.map((msg) => {
                const isSelected = selectedMessage?.id === msg.id;
                if (msg.role === "user") {
                  return (
                    <div key={msg.id} className="flex justify-end">
                      <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-indigo-600 px-4 py-2.5 text-sm text-white shadow-sm flex items-start gap-2.5">
                        <User className="h-4 w-4 text-indigo-200 shrink-0 mt-0.5" />
                        <p className="whitespace-pre-wrap leading-relaxed">
                          {msg.content}
                        </p>
                      </div>
                    </div>
                  );
                }

                return (
                  <div key={msg.id} className="flex items-start gap-3">
                    <div className="h-7 w-7 rounded-lg bg-slate-800 border border-slate-700 flex items-center justify-center shrink-0 mt-0.5">
                      <Bot className="h-4 w-4 text-indigo-400" />
                    </div>
                    <div className="flex-1 min-w-0 space-y-3">
                      <div
                        className={`rounded-2xl rounded-tl-sm border p-4 space-y-3 ${
                          isSelected && inspectorOpen
                            ? "border-indigo-500/50 bg-slate-900/90"
                            : "border-slate-800 bg-slate-900/60"
                        }`}
                      >
                        {/* Answer Body */}
                        {msg.error ? (
                          <div className="text-sm text-rose-300">
                            {msg.error}
                          </div>
                        ) : msg.content ? (
                          <div className="text-sm text-slate-100 whitespace-pre-wrap leading-relaxed">
                            {renderInlineCitations(
                              msg.content,
                              msg.citations.length,
                              (idx) => openSourceCard(msg.id, idx),
                            )}
                            {msg.isStreaming ? (
                              <span className="inline-block w-1.5 h-4 ml-1 bg-indigo-400 animate-pulse align-middle" />
                            ) : null}
                          </div>
                        ) : msg.isStreaming ? (
                          <div className="flex items-center gap-2 text-xs text-slate-400">
                            <span className="h-2 w-2 rounded-full bg-indigo-400 animate-ping" />
                            Retrieving authorized chunks &amp; streaming answer...
                          </div>
                        ) : null}

                        {/* Footer controls: citation chips + inspect trace toggle */}
                        <div className="pt-2 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {msg.citations.map((chunk, idx) => (
                              <button
                                key={chunk.chunk_id}
                                type="button"
                                onClick={() => toggleSourceCard(msg.id, idx)}
                                className="inline-flex items-center gap-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 px-2 py-0.5 text-[11px] font-mono text-indigo-300 transition-colors"
                              >
                                <BookOpen className="h-3 w-3" />[{idx + 1}]
                                {chunk.section_title ? (
                                  <span className="max-w-[140px] truncate font-sans text-slate-300">
                                    {chunk.section_title}
                                  </span>
                                ) : null}
                              </button>
                            ))}
                          </div>

                          {msg.trace ? (
                            <button
                              type="button"
                              onClick={() => {
                                setSelectedMessageId(msg.id);
                                setInspectorOpen(true);
                              }}
                              className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                                isSelected && inspectorOpen
                                  ? "border-indigo-500/50 bg-indigo-500/20 text-indigo-200"
                                  : "border-slate-700 bg-slate-950/70 text-slate-300 hover:border-indigo-500/40"
                              }`}
                            >
                              {msg.trace.cache_hit ? (
                                <Zap className="h-3 w-3 text-sky-400" />
                              ) : (
                                <Activity className="h-3 w-3 text-indigo-400" />
                              )}
                              {msg.trace.cache_hit
                                ? "Cache Hit"
                                : msg.trace.rerank_status === "cohere"
                                  ? "Cohere"
                                  : "RRF Fallback"}
                              {msg.trace.timings_ms["total_ms"] !== undefined
                                ? ` · ${msg.trace.timings_ms["total_ms"].toFixed(0)}ms`
                                : ""}
                            </button>
                          ) : null}
                        </div>
                      </div>

                      {/* Expandable Source Preview Cards */}
                      {msg.citations.length > 0 ? (
                        <div className="space-y-2">
                          {msg.citations.map((chunk, idx) => {
                            const key = `${msg.id}:${idx}`;
                            const isExpanded = Boolean(expandedSources[key]);
                            return (
                              <div
                                id={`source-${msg.id}-${idx}`}
                                key={chunk.chunk_id}
                                className="rounded-lg border border-slate-800 bg-slate-950/70 overflow-hidden"
                              >
                                <button
                                  type="button"
                                  onClick={() => toggleSourceCard(msg.id, idx)}
                                  className="w-full px-3 py-2 flex items-center justify-between gap-2 text-left hover:bg-slate-900/70 transition-colors"
                                >
                                  <div className="flex items-center gap-2 min-w-0">
                                    <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[11px] font-mono font-semibold text-indigo-300 shrink-0">
                                      [{idx + 1}]
                                    </span>
                                    <FileText className="h-3.5 w-3.5 text-slate-500 shrink-0" />
                                    <span className="text-xs font-medium text-slate-200 truncate">
                                      {chunk.section_title || "Document Excerpt"}
                                    </span>
                                    {chunk.page_number !== null ? (
                                      <span className="text-[11px] text-slate-500 shrink-0">
                                        p. {chunk.page_number}
                                      </span>
                                    ) : null}
                                  </div>
                                  {isExpanded ? (
                                    <ChevronUp className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                                  ) : (
                                    <ChevronDown className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                                  )}
                                </button>
                                {isExpanded ? (
                                  <div className="px-3 pb-3 pt-1 border-t border-slate-800/80 text-xs text-slate-300 whitespace-pre-wrap leading-relaxed max-h-60 overflow-y-auto">
                                    {chunk.parent_content || chunk.content}
                                  </div>
                                ) : null}
                              </div>
                            );
                          })}
                        </div>
                      ) : null}
                    </div>
                  </div>
                );
              })}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        {/* Composer */}
        <form
          onSubmit={handleSubmit}
          className="border-t border-slate-800 bg-slate-900/60 px-4 sm:px-6 py-3.5 shrink-0"
        >
          <div className="max-w-3xl mx-auto flex items-end gap-2.5">
            <textarea
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendQuery(input);
                }
              }}
              placeholder="Ask a question grounded in your authorized tenant documents..."
              disabled={isStreaming}
              className="flex-1 resize-none rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-60"
            />
            {isStreaming ? (
              <button
                type="button"
                onClick={handleStop}
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 px-4 py-2.5 text-sm font-semibold text-white transition-colors shrink-0"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 px-4 py-2.5 text-sm font-semibold text-white transition-colors shrink-0"
              >
                <Send className="h-4 w-4" />
                Send
              </button>
            )}
          </div>
        </form>
      </div>

      {/* Collapsible Pipeline Inspector */}
      <PipelineInspector
        trace={selectedMessage?.trace ?? null}
        citations={selectedMessage?.citations ?? []}
        rawQuery={selectedMessage?.rawQuery}
        isOpen={inspectorOpen}
        onClose={() => setInspectorOpen(false)}
      />
    </div>
  );
}
