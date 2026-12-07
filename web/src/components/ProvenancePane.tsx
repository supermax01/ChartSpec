"use client";

import { useState } from "react";
import { Award, CheckCircle2, FileCheck2, ShieldCheck } from "lucide-react";
import type { QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
}

async function sha256Hex(text: string): Promise<string> {
  const data = new TextEncoder().encode(text);
  const hashBuffer = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function ProvenancePane({ session }: Props) {
  const [downloading, setDownloading] = useState(false);
  const [lastHash, setLastHash] = useState<string | null>(null);

  const handleAttestation = async () => {
    setDownloading(true);
    try {
      const resultHash = await sha256Hex(JSON.stringify(session.rows));
      const receipt = {
        schema_version: "chartspec-attestation-v1",
        attested_at: new Date().toISOString(),
        mode: session.mode,
        question: session.question,
        ontology_sha256: session.ontology_sha256,
        sql_code: session.sql_code,
        row_count: session.rows.length,
        result_sha256: resultHash,
        definitions_used: session.definitions_used.map((d) => ({
          kind: d.kind,
          name: d.name,
          table: d.table,
          grain: d.grain,
          certified: d.certified,
        })),
      };
      setLastHash(resultHash.slice(0, 12));

      const blob = new Blob([JSON.stringify(receipt, null, 2) + "\n"], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `chartspec-attestation-${resultHash.slice(0, 8)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-violet-600" />
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              3. Certified Clinical Definitions
            </h2>
            <p className="text-xs text-slate-500">
              Ontology provenance & clinician attestation
            </p>
          </div>
        </div>
        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
          Certified Pack
        </span>
      </div>

      <div className="flex-1 space-y-2.5 overflow-auto p-4">
        {session.definitions_used.map((def, idx) => (
          <div
            key={`${def.name}-${idx}`}
            className="rounded-lg border border-slate-200 bg-slate-50/70 p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex items-center gap-1.5">
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    def.kind === "SQL Attribute"
                      ? "bg-violet-100 text-violet-800"
                      : "bg-sky-100 text-sky-800"
                  }`}
                >
                  {def.kind}
                </span>
                <span className="text-xs font-semibold text-slate-900">{def.name}</span>
              </div>
              {def.certified && (
                <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Certified
                </span>
              )}
            </div>

            <div className="mt-1.5 flex flex-wrap gap-2 font-mono text-[10px] text-slate-600">
              <span className="rounded bg-white px-1.5 py-0.5 border border-slate-200">
                {def.table}
              </span>
              <span className="rounded bg-white px-1.5 py-0.5 border border-slate-200">
                Grain: {def.grain}
              </span>
            </div>

            <p className="mt-2 text-xs leading-relaxed text-slate-700">{def.description}</p>
          </div>
        ))}
      </div>

      <div className="border-t border-slate-100 bg-slate-50 p-4">
        <div className="mb-2.5 flex items-center justify-between text-[11px] text-slate-500">
          <span className="flex items-center gap-1">
            <Award className="h-3.5 w-3.5 text-slate-600" />
            Ontology SHA-256
          </span>
          <span className="font-mono">{session.ontology_sha256.slice(0, 14)}…</span>
        </div>

        <button
          type="button"
          onClick={handleAttestation}
          disabled={downloading}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <FileCheck2 className="h-4 w-4" />
          {downloading ? "Signing Receipt..." : "Download Auditable Attestation Receipt"}
        </button>

        {lastHash && (
          <p className="mt-2 text-center font-mono text-[10px] text-emerald-700">
            Receipt exported (result SHA-256: {lastHash}…)
          </p>
        )}
      </div>
    </section>
  );
}
