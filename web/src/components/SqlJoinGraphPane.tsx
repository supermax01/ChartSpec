"use client";

import { useState } from "react";
import { Check, Copy, GitBranch, ShieldAlert } from "lucide-react";
import type { JoinGraphNode, QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
}

function schemaBadgeClasses(schema: string): string {
  if (schema === "fhir_r4") {
    return "border-violet-200 bg-violet-50 text-violet-800";
  }
  if (schema === "mimiciv_icu") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  return "border-sky-200 bg-sky-50 text-sky-800";
}

export function SqlJoinGraphPane({ session }: Props) {
  const [copied, setCopied] = useState(false);
  const [selectedNode, setSelectedNode] = useState<JoinGraphNode | null>(
    session.join_graph.nodes[0] ?? null,
  );

  const handleCopy = async () => {
    await navigator.clipboard.writeText(session.sql_code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-emerald-600" />
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              2. Verified SQL & Join Path Graph
            </h2>
            <p className="text-xs text-slate-500">
              {session.join_graph.nodes.length} tables • {session.join_graph.edges.length} semantic
              joins
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? "Copied" : "Copy SQL"}
        </button>
      </div>

      {session.silent_trap_avoided && (
        <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700" />
          <div>
            <span className="font-semibold">Silent Clinical Trap Avoided: </span>
            {session.silent_trap_avoided}
          </div>
        </div>
      )}

      <div className="border-b border-slate-100 p-4">
        <div className="mb-2 flex items-center justify-between text-xs text-slate-600">
          <span className="font-medium">Semantic Join Path & Grain Map</span>
          <div className="flex items-center gap-2 text-[10px]">
            <span className="rounded bg-sky-50 px-1.5 py-0.5 text-sky-700">mimiciv_hosp</span>
            <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-700">mimiciv_icu</span>
            <span className="rounded bg-violet-50 px-1.5 py-0.5 text-violet-700">fhir_r4</span>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {session.join_graph.nodes.map((node) => {
            const isSelected = selectedNode?.id === node.id;
            return (
              <button
                key={node.id}
                type="button"
                onClick={() => setSelectedNode(node)}
                className={`rounded-lg border p-2.5 text-left transition ${schemaBadgeClasses(
                  node.schema,
                )} ${isSelected ? "ring-2 ring-slate-900/20" : ""}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold">
                    {node.schema}.{node.table}
                  </span>
                  <span className="rounded bg-white/80 px-1.5 py-0.5 text-[10px] font-medium">
                    {node.role}
                  </span>
                </div>
                <p className="mt-1 text-[11px] opacity-85">Grain: {node.grain}</p>
              </button>
            );
          })}
        </div>

        {session.join_graph.edges.length > 0 && (
          <div className="mt-3 space-y-1.5">
            {session.join_graph.edges.map((edge, idx) => (
              <div
                key={idx}
                className={`flex items-center justify-between rounded-md border px-2.5 py-1.5 text-[11px] ${
                  edge.crossSchema
                    ? "border-dashed border-violet-300 bg-violet-50/60 text-violet-900"
                    : "border-slate-200 bg-slate-50 text-slate-700"
                }`}
              >
                <span className="font-mono">
                  {edge.from} → {edge.to}
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="font-mono text-[10px] text-slate-500">ON {edge.on}</span>
                  <span className="rounded bg-white px-1.5 py-0.5 font-semibold text-slate-800 shadow-2xs">
                    {edge.cardinality}
                  </span>
                  {edge.crossSchema && (
                    <span className="rounded bg-violet-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                      FHIR Bridge
                    </span>
                  )}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex-1 p-4">
        <p className="mb-2 text-xs font-medium text-slate-600">Executed PostgreSQL Query</p>
        <pre className="max-h-72 overflow-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-100">
          <code>{session.sql_code}</code>
        </pre>
      </div>
    </section>
  );
}
