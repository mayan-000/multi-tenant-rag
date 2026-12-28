import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CloudOff, Loader2, RefreshCw, X } from "lucide-react";
import { useState } from "react";

import { checkHealth } from "../lib/api";

export function ColdStartBanner() {
  const [dismissedHealthy, setDismissedHealthy] = useState(false);

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => checkHealth(signal),
    retry: 6,
    retryDelay: (attemptIndex) => Math.min(2000 * 2 ** attemptIndex, 10000),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const isHealthy = healthQuery.data?.status === "ok" && !healthQuery.isError;
  const isWaking = healthQuery.isLoading || healthQuery.isFetching;

  if (isHealthy) {
    if (dismissedHealthy) {
      return null;
    }
    return (
      <div className="bg-emerald-950/70 border-b border-emerald-800/60 px-4 py-1.5 text-xs text-emerald-200 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
          <span>Backend API healthy and ready.</span>
        </div>
        <button
          type="button"
          onClick={() => setDismissedHealthy(true)}
          className="text-emerald-300/80 hover:text-emerald-100 p-0.5 rounded transition-colors"
          aria-label="Dismiss health status"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    );
  }

  return (
    <div
      role="status"
      className="bg-amber-950/90 border-b border-amber-700/70 px-4 py-2.5 text-xs sm:text-sm text-amber-100 flex flex-wrap items-center justify-between gap-3"
    >
      <div className="flex items-center gap-2.5 min-w-0">
        {isWaking ? (
          <Loader2 className="h-4 w-4 text-amber-400 animate-spin shrink-0" />
        ) : (
          <CloudOff className="h-4 w-4 text-amber-400 shrink-0" />
        )}
        <p className="leading-snug">
          <span className="font-medium text-amber-50">
            {isWaking
              ? "Waking up free-tier backend container (may take 30–50s on Render/Koyeb)..."
              : "Backend API is currently unreachable."}
          </span>
          {healthQuery.failureCount > 0 && isWaking ? (
            <span className="ml-2 text-amber-300/90">
              Retry attempt {healthQuery.failureCount}
            </span>
          ) : null}
          {healthQuery.isError && !isWaking ? (
            <span className="ml-2 text-amber-300/90">
              Ensure the FastAPI server is running or retry wakeup.
            </span>
          ) : null}
        </p>
      </div>
      <button
        type="button"
        onClick={() => {
          void healthQuery.refetch();
        }}
        disabled={healthQuery.isFetching}
        className="inline-flex items-center gap-1.5 rounded-md bg-amber-500/20 hover:bg-amber-500/30 disabled:opacity-50 border border-amber-500/40 px-2.5 py-1 text-xs font-medium text-amber-100 transition-colors shrink-0"
      >
        <RefreshCw
          className={`h-3.5 w-3.5 ${healthQuery.isFetching ? "animate-spin" : ""}`}
        />
        Retry
      </button>
    </div>
  );
}
