import {
  Activity,
  ArrowRight,
  Clock,
  Database,
  Layers,
  Sparkles,
  X,
  Zap,
} from "lucide-react";

import type { PipelineTrace, RetrievedChunk } from "../lib/types";

interface PipelineInspectorProps {
  trace: PipelineTrace | null;
  citations: RetrievedChunk[];
  rawQuery?: string;
  isOpen: boolean;
  onClose: () => void;
}

interface StageSpec {
  key: "embed_ms" | "search_ms" | "rerank_ms" | "llm_ms";
  label: string;
  barClass: string;
}

const STAGES: StageSpec[] = [
  { key: "embed_ms", label: "Embed", barClass: "bg-sky-400" },
  { key: "search_ms", label: "Hybrid Search", barClass: "bg-indigo-400" },
  { key: "rerank_ms", label: "Rerank", barClass: "bg-violet-400" },
  { key: "llm_ms", label: "LLM Stream", barClass: "bg-emerald-400" },
];

function formatMs(value: number | undefined): string {
  if (value === undefined || Number.isNaN(value)) {
    return "0 ms";
  }
  if (value >= 1000) {
    return `${(value / 1000).toFixed(2)} s`;
  }
  return `${value.toFixed(1)} ms`;
}

function formatScore(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return value.toFixed(digits);
}

function RerankerBadge({ status }: { status: PipelineTrace["rerank_status"] }) {
  if (status === "cohere") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
        <Sparkles className="h-3 w-3" />
        Reranker: Cohere
      </span>
    );
  }
  if (status === "cache") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/15 border border-sky-500/40 px-2.5 py-0.5 text-xs font-medium text-sky-300">
        <Zap className="h-3 w-3" />
        Cache Hit (Redis Epoch)
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 border border-amber-500/40 px-2.5 py-0.5 text-xs font-medium text-amber-300">
      <Activity className="h-3 w-3" />
      Reranker: Fallback (RRF)
    </span>
  );
}

export function PipelineInspector({
  trace,
  citations,
  rawQuery,
  isOpen,
  onClose,
}: PipelineInspectorProps) {
  if (!isOpen) {
    return null;
  }

  const timings = trace?.timings_ms ?? {};
  const totalMs =
    timings["total_ms"] ??
    (timings["embed_ms"] ?? 0) +
      (timings["search_ms"] ?? 0) +
      (timings["rerank_ms"] ?? 0) +
      (timings["llm_ms"] ?? 0);
  const scaleBase = Math.max(totalMs, 1);

  const isRewritten =
    Boolean(trace?.rewritten_query) &&
    Boolean(rawQuery) &&
    trace!.rewritten_query.trim().toLowerCase() !== rawQuery!.trim().toLowerCase();

  return (
    <aside
      aria-label="Pipeline Inspector"
      className="w-full xl:w-[390px] xl:min-w-[390px] border-t xl:border-t-0 xl:border-l border-slate-800 bg-slate-900/95 flex flex-col max-h-[60vh] xl:max-h-none overflow-hidden"
    >
      <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Pipeline Inspector
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-md p-1 text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition-colors"
          aria-label="Close Pipeline Inspector"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {!trace ? (
        <div className="p-6 text-center text-xs text-slate-400 space-y-2">
          <Activity className="h-6 w-6 text-slate-600 mx-auto" />
          <p>
            Select an assistant response to inspect its retrieval funnel,
            reranker status, and latency waterfall.
          </p>
        </div>
      ) : (
        <div className="p-4 space-y-5 overflow-y-auto text-xs">
          {/* Status & Cache Key */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <RerankerBadge status={trace.rerank_status} />
              <span className="inline-flex items-center gap-1 rounded-full bg-slate-800 border border-slate-700 px-2.5 py-0.5 text-slate-300 font-mono">
                <Clock className="h-3 w-3 text-slate-400" />
                {formatMs(totalMs)}
              </span>
            </div>
            {trace.cache_key ? (
              <div className="rounded-md bg-slate-950/80 border border-slate-800 px-2.5 py-1.5 font-mono text-[11px] text-slate-400 break-all">
                <span className="text-slate-500">key: </span>
                {trace.cache_key}
              </div>
            ) : null}
          </div>

          {/* Rewritten Query */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Search Query
              </span>
              {isRewritten ? (
                <span className="rounded bg-indigo-500/20 border border-indigo-500/40 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                  Rewritten from history
                </span>
              ) : (
                <span className="text-[10px] text-slate-500">Original</span>
              )}
            </div>
            <div
              className={`rounded-lg border p-2.5 leading-relaxed ${
                isRewritten
                  ? "bg-indigo-950/40 border-indigo-500/40 text-indigo-100"
                  : "bg-slate-950/60 border-slate-800 text-slate-200"
              }`}
            >
              {trace.rewritten_query}
            </div>
          </div>

          {/* Candidate Funnel */}
          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <Database className="h-3.5 w-3.5 text-slate-500" />
              Candidate Funnel
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg bg-slate-950/70 border border-slate-800 p-2.5">
                <div className="text-[10px] text-slate-400">Dense (halfvec)</div>
                <div className="mt-0.5 text-base font-semibold text-sky-300 tabular-nums">
                  {trace.dense_candidates}
                </div>
              </div>
              <div className="rounded-lg bg-slate-950/70 border border-slate-800 p-2.5">
                <div className="text-[10px] text-slate-400">Sparse (tsvector)</div>
                <div className="mt-0.5 text-base font-semibold text-indigo-300 tabular-nums">
                  {trace.sparse_candidates}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <div className="flex-1 rounded-lg bg-slate-950/70 border border-slate-800 p-2.5">
                <div className="text-[10px] text-slate-400">RRF Merged</div>
                <div className="mt-0.5 text-base font-semibold text-violet-300 tabular-nums">
                  {trace.rrf_candidates}
                </div>
              </div>
              <ArrowRight className="h-4 w-4 text-slate-600 shrink-0" />
              <div className="flex-1 rounded-lg bg-slate-950/70 border border-slate-800 p-2.5">
                <div className="text-[10px] text-slate-400">Top-K Citations</div>
                <div className="mt-0.5 text-base font-semibold text-emerald-300 tabular-nums">
                  {citations.length}
                </div>
              </div>
            </div>
          </div>

          {/* Latency Waterfall */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Stage Latency Waterfall</span>
              <span className="font-mono text-slate-300">
                Total: {formatMs(totalMs)}
              </span>
            </div>
            <div className="rounded-lg bg-slate-950/70 border border-slate-800 p-3 space-y-2.5">
              {STAGES.map((stage) => {
                const value = timings[stage.key] ?? 0;
                const widthPct = Math.min(
                  100,
                  value > 0 ? Math.max((value / scaleBase) * 100, 3) : 0,
                );
                return (
                  <div key={stage.key} className="space-y-1">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="text-slate-300">{stage.label}</span>
                      <span className="font-mono text-slate-400 tabular-nums">
                        {formatMs(value)}
                      </span>
                    </div>
                    <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${stage.barClass}`}
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Citation Ranking Table */}
          <div className="space-y-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Citation Ranking ({citations.length})
            </div>
            {citations.length === 0 ? (
              <div className="rounded-lg bg-slate-950/60 border border-slate-800 p-3 text-slate-500">
                No authorized chunks matched this query.
              </div>
            ) : (
              <div className="rounded-lg border border-slate-800 overflow-x-auto bg-slate-950/60">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
                      <th className="py-2 px-2.5 font-medium">#</th>
                      <th className="py-2 px-2 font-medium text-right">Dense</th>
                      <th className="py-2 px-2 font-medium text-right">Sparse</th>
                      <th className="py-2 px-2 font-medium text-right">RRF</th>
                      <th className="py-2 px-2.5 font-medium text-right">Rerank</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80 font-mono text-[11px]">
                    {citations.map((chunk, idx) => (
                      <tr key={chunk.chunk_id} className="hover:bg-slate-900/60">
                        <td className="py-2 px-2.5">
                          <span className="inline-flex items-center justify-center rounded bg-indigo-500/20 text-indigo-300 px-1.5 py-0.5 font-semibold">
                            [{idx + 1}]
                          </span>
                        </td>
                        <td className="py-2 px-2 text-right text-slate-300">
                          {chunk.dense_rank ?? "—"}
                        </td>
                        <td className="py-2 px-2 text-right text-slate-300">
                          {chunk.sparse_rank ?? "—"}
                        </td>
                        <td className="py-2 px-2 text-right text-violet-300">
                          {formatScore(chunk.rrf_score, 4)}
                        </td>
                        <td className="py-2 px-2.5 text-right text-emerald-300">
                          {formatScore(chunk.rerank_score, 3)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
