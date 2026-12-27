import React, { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, Wrench, XCircle } from "lucide-react";
import type { ToolTraceItem } from "../types";

interface ToolTraceCardProps {
  trace: ToolTraceItem;
}

export const ToolTraceCard: React.FC<ToolTraceCardProps> = ({ trace }) => {
  const [expanded, setExpanded] = useState(false);

  const badge =
    trace.status === "running" ? (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-amber-100 text-amber-800">
        <Loader2 className="w-3 h-3 animate-spin" />
        Running
      </span>
    ) : trace.status === "error" ? (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-rose-100 text-rose-800">
        <XCircle className="w-3 h-3" />
        Blocked / Error
      </span>
    ) : (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-100 text-emerald-800">
        <CheckCircle2 className="w-3 h-3" />
        OK
      </span>
    );

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/90 text-xs overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="w-full px-3 py-2 flex items-center justify-between gap-2 hover:bg-slate-100/80 transition text-left"
      >
        <div className="flex items-center gap-2 min-w-0">
          {expanded ? (
            <ChevronDown className="w-3.5 h-3.5 text-slate-500 shrink-0" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5 text-slate-500 shrink-0" />
          )}
          <Wrench className="w-3.5 h-3.5 text-orange-500 shrink-0" />
          <span className="font-mono font-semibold text-slate-800 truncate">{trace.tool}</span>
        </div>
        {badge}
      </button>

      {expanded && (
        <div className="px-3 pb-3 pt-1 border-t border-slate-200/80 space-y-2 bg-white">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
              Arguments
            </div>
            <pre className="text-[11px] font-mono bg-slate-50 p-2 rounded-lg overflow-x-auto text-slate-700">
              {JSON.stringify(trace.input ?? {}, null, 2)}
            </pre>
          </div>
          {trace.output !== undefined && (
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
                Result
              </div>
              <pre className="text-[11px] font-mono bg-slate-50 p-2 rounded-lg overflow-x-auto max-h-48 text-slate-700">
                {typeof trace.output === "string"
                  ? trace.output
                  : JSON.stringify(trace.output, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
