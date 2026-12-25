"use client";

import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Wrench,
} from "lucide-react";
import type { ToolCallTrace } from "@/lib/types";

interface ToolCallTraceCardProps {
  trace: ToolCallTrace;
}

export function ToolCallTraceCard({ trace }: ToolCallTraceCardProps) {
  const [open, setOpen] = useState(false);

  const isError = trace.status === "error";
  const isRunning = trace.status === "running";

  return (
    <div
      className={`rounded-xl border text-xs transition-colors ${
        isError
          ? "border-red-200 bg-red-50/70"
          : isRunning
            ? "border-orange-200 bg-orange-50/70"
            : "border-[#e6e0d6] bg-[#faf8f5]"
      }`}
    >
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left"
      >
        {isRunning ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-orange-600" />
        ) : isError ? (
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-red-600" />
        ) : (
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
        )}

        <Wrench className="h-3 w-3 shrink-0 text-[#64615b]" />
        <span className="font-mono-code font-semibold text-[#18181b]">
          {trace.name}
        </span>

        <span
          className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
            trace.source === "mcp"
              ? "bg-orange-100 text-orange-800"
              : "bg-stone-200 text-stone-700"
          }`}
        >
          {trace.source}
        </span>

        <span
          className={`ml-auto text-[10px] font-medium uppercase tracking-wide ${
            isError
              ? "text-red-700"
              : isRunning
                ? "text-orange-700"
                : "text-emerald-700"
          }`}
        >
          {trace.status}
        </span>

        {open ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[#64615b]" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-[#64615b]" />
        )}
      </button>

      {open && (
        <div className="space-y-2 border-t border-[#e6e0d6]/80 px-3 py-2.5">
          <div>
            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-[#64615b]">
              Arguments
            </div>
            <pre className="font-mono-code soft-scroll max-h-36 overflow-auto rounded-lg bg-[#18181b] p-2.5 text-[11px] leading-relaxed text-stone-100">
              {JSON.stringify(trace.args ?? {}, null, 2)}
            </pre>
          </div>

          {trace.result !== undefined && (
            <div>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-[#64615b]">
                Response
              </div>
              <pre className="font-mono-code soft-scroll max-h-48 overflow-auto rounded-lg bg-[#18181b] p-2.5 text-[11px] leading-relaxed text-emerald-200">
                {JSON.stringify(trace.result, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
