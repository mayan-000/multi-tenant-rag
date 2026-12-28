import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Clock,
  Cpu,
  Database,
  HardDrive,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Zap,
} from "lucide-react";

import { ApiError, fetchMetrics } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { StageLatencyWaterfall } from "../lib/types";

interface WaterfallStage {
  key: keyof StageLatencyWaterfall;
  label: string;
  barClass: string;
}

const WATERFALL_STAGES: WaterfallStage[] = [
  { key: "embed_ms", label: "Query Embedding", barClass: "bg-sky-400" },
  { key: "search_ms", label: "Filtered Hybrid Search", barClass: "bg-indigo-400" },
  { key: "rerank_ms", label: "Cohere / RRF Rerank", barClass: "bg-violet-400" },
  { key: "llm_ms", label: "Gemini Answer Generation", barClass: "bg-emerald-400" },
];

function formatPct(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

function formatMs(ms: number): string {
  if (ms >= 1000) {
    return `${(ms / 1000).toFixed(2)} s`;
  }
  return `${ms.toFixed(1)} ms`;
}

export function MetricsPage() {
  const { token, me } = useAuth();

  const metricsQuery = useQuery({
    queryKey: ["metrics", me?.tenant.id],
    queryFn: ({ signal }) => fetchMetrics(token!, signal),
    enabled: Boolean(token),
  });

  const data = metricsQuery.data;
  const quotaPct =
    data && data.max_docs > 0
      ? Math.min(100, Math.round((data.active_documents / data.max_docs) * 100))
      : 0;
  const totalLatencyBase = Math.max(data?.avg_latency_ms.total_ms ?? 0, 1);

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-white">
              Tenant Observability &amp; Metrics
            </h1>
            <p className="text-xs sm:text-sm text-slate-400">
              Live RLS-scoped storage quota, Redis cache efficiency, reranker
              fallback rate, and average stage latency for{" "}
              <span className="text-slate-200 font-medium">
                {me?.tenant.name}
              </span>
              .
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              void metricsQuery.refetch();
            }}
            disabled={metricsQuery.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${metricsQuery.isFetching ? "animate-spin" : ""}`}
            />
            Refresh Metrics
          </button>
        </div>

        {metricsQuery.isLoading ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 flex items-center justify-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
            Loading telemetry...
          </div>
        ) : metricsQuery.isError || !data ? (
          <div className="rounded-xl border border-rose-800/60 bg-rose-950/50 p-6 text-sm text-rose-200">
            Failed to load metrics.{" "}
            {metricsQuery.error instanceof ApiError
              ? metricsQuery.error.detail
              : ""}
          </div>
        ) : (
          <>
            {/* Quota Card */}
            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <HardDrive className="h-4 w-4 text-indigo-400" />
                  <h2 className="text-sm font-semibold text-slate-100">
                    Storage Quota &amp; Index Footprint
                  </h2>
                </div>
                <span className="text-xs font-mono text-slate-300">
                  {data.active_documents} / {data.max_docs} documents ({quotaPct}
                  %)
                </span>
              </div>

              <div className="h-2.5 w-full rounded-full bg-slate-800 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    quotaPct >= 90
                      ? "bg-rose-500"
                      : quotaPct >= 70
                        ? "bg-amber-400"
                        : "bg-indigo-500"
                  }`}
                  style={{ width: `${quotaPct}%` }}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                  <div className="text-xs text-slate-400">Active Documents</div>
                  <div className="mt-1 text-xl font-semibold text-white tabular-nums">
                    {data.active_documents}
                    <span className="text-xs font-normal text-slate-500 ml-1">
                      / {data.max_docs} max
                    </span>
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                  <div className="text-xs text-slate-400 flex items-center gap-1.5">
                    <Database className="h-3.5 w-3.5 text-sky-400" />
                    Parent Sections
                  </div>
                  <div className="mt-1 text-xl font-semibold text-sky-300 tabular-nums">
                    {data.parent_chunks}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                  <div className="text-xs text-slate-400 flex items-center gap-1.5">
                    <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
                    Active Child Chunks
                  </div>
                  <div className="mt-1 text-xl font-semibold text-indigo-300 tabular-nums">
                    {data.active_child_chunks}
                  </div>
                </div>
              </div>
            </section>

            {/* Efficiency KPI Cards */}
            <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Total Queries</span>
                  <Activity className="h-4 w-4 text-indigo-400" />
                </div>
                <div className="text-2xl font-semibold text-white tabular-nums">
                  {data.total_queries}
                </div>
                <div className="text-[11px] text-slate-500">
                  In-memory telemetry since container start
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Cache Hit Rate</span>
                  <Zap className="h-4 w-4 text-sky-400" />
                </div>
                <div className="text-2xl font-semibold text-sky-300 tabular-nums">
                  {formatPct(data.cache_hit_rate)}
                </div>
                <div className="text-[11px] text-slate-500">
                  {data.cache_hits} Redis epoch hits
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Reranker Fallback Rate</span>
                  <ShieldAlert className="h-4 w-4 text-amber-400" />
                </div>
                <div className="text-2xl font-semibold text-amber-300 tabular-nums">
                  {formatPct(data.rerank_fallback_rate)}
                </div>
                <div className="text-[11px] text-slate-500">
                  {data.rerank_fallbacks} RRF fallbacks
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>Estimated Tokens</span>
                  <Cpu className="h-4 w-4 text-emerald-400" />
                </div>
                <div className="text-2xl font-semibold text-emerald-300 tabular-nums">
                  {(
                    data.estimated_prompt_tokens +
                    data.estimated_completion_tokens
                  ).toLocaleString()}
                </div>
                <div className="text-[11px] text-slate-500">
                  {data.estimated_prompt_tokens.toLocaleString()} prompt ·{" "}
                  {data.estimated_completion_tokens.toLocaleString()} completion
                </div>
              </div>
            </section>

            {/* Average Stage Latency Waterfall */}
            <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Clock className="h-4 w-4 text-indigo-400" />
                  <h2 className="text-sm font-semibold text-slate-100">
                    Average Stage Latency Waterfall
                  </h2>
                </div>
                <span className="rounded-full bg-slate-800 border border-slate-700 px-3 py-0.5 text-xs font-mono text-slate-200">
                  Avg Total: {formatMs(data.avg_latency_ms.total_ms)}
                </span>
              </div>

              <div className="space-y-3.5">
                {WATERFALL_STAGES.map((stage) => {
                  const val = data.avg_latency_ms[stage.key];
                  const widthPct = Math.min(
                    100,
                    val > 0 ? Math.max((val / totalLatencyBase) * 100, 2) : 0,
                  );
                  return (
                    <div key={stage.key} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-slate-300 font-medium">
                          {stage.label}
                        </span>
                        <span className="font-mono text-slate-300 tabular-nums">
                          {formatMs(val)}
                        </span>
                      </div>
                      <div className="h-2.5 w-full rounded-full bg-slate-800 overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all duration-300 ${stage.barClass}`}
                          style={{ width: `${widthPct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
