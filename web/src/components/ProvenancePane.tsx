"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  Award,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileCheck2,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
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
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setLastHash(null);
    setExpandedCards({});
  }, [session.question, session.sql_code]);

  const sqlAttributes = session.definitions_used.filter((d) => d.kind === "SQL Attribute");
  const termDefinitions = session.definitions_used.filter((d) => d.kind !== "SQL Attribute");

  const toggleExpand = (key: string) => {
    setExpandedCards((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleAttestation = async () => {
    setDownloading(true);
    try {
      const [resultHash, sqlHash] = await Promise.all([
        sha256Hex(JSON.stringify(session.rows)),
        sha256Hex(session.sql_code || ""),
      ]);
      const receipt = {
        schema_version: "chartspec-attestation-v1",
        attested_at: new Date().toISOString(),
        mode: session.mode,
        question: session.question,
        ontology_sha256: session.ontology_sha256,
        sql_sha256: sqlHash,
        sql_code: session.sql_code,
        row_count: session.rows.length,
        result_sha256: resultHash,
        join_graph: session.join_graph,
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
        <span
          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            session.mode === "live"
              ? "border-violet-200 bg-violet-50 text-violet-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-700"
          }`}
        >
          {session.mode === "live" ? "Live SQL Provenance" : "Certified Pack"}
        </span>
      </div>

      {/* Above-the-fold Cryptographic Attestation Receipt Bar */}
      <div className="border-b border-slate-100 bg-slate-50/90 px-4 py-3">
        <div className="mb-2 flex items-center justify-between text-[11px] text-slate-600">
          <span className="flex items-center gap-1 font-medium">
            <Award className="h-3.5 w-3.5 text-violet-600" />
            Ontology SHA-256
          </span>
          <span
            className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
            title={session.ontology_sha256}
          >
            {session.ontology_sha256.slice(0, 16)}…
          </span>
        </div>

        <button
          type="button"
          onClick={handleAttestation}
          disabled={downloading || (!session.sql_code && session.rows.length === 0)}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-40"
        >
          <FileCheck2 className="h-4 w-4 text-emerald-400" />
          {downloading
            ? "Signing SHA-256 Receipt..."
            : "Download Auditable Attestation Receipt (SHA-256)"}
        </button>

        {lastHash && (
          <p className="mt-1.5 text-center font-mono text-[10px] font-medium text-emerald-700">
            Signed receipt exported • result SHA-256: {lastHash}…
          </p>
        )}
      </div>

      <div className="flex-1 space-y-3 overflow-auto p-4">
        {session.definitions_used.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
            {session.mode === "live"
              ? "No certified tables or SQL attributes were referenced (query refused or pending)."
              : "No ontology definitions bound to this session."}
          </div>
        ) : (
          <>
            {/* Above-the-fold Certified SQL Attributes */}
            {sqlAttributes.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wide text-violet-800">
                  <span className="flex items-center gap-1">
                    <Sparkles className="h-3 w-3 text-violet-600" />
                    Certified SQL Attributes ({sqlAttributes.length})
                  </span>
                </div>
                {sqlAttributes.map((attr, idx) => {
                  const cardKey = `attr-${attr.name}-${idx}`;
                  const isExpanded = Boolean(expandedCards[cardKey]);
                  return (
                    <div
                      key={cardKey}
                      className="rounded-lg border border-violet-200 bg-violet-50/60 p-2.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-violet-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                            SQL Attribute
                          </span>
                          <span className="font-mono text-[11px] font-bold text-slate-900">
                            {attr.name}
                          </span>
                        </div>
                        {attr.certified && (
                          <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700">
                            <CheckCircle2 className="h-3 w-3" />
                            Certified
                          </span>
                        )}
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-slate-600">
                        <span className="rounded border border-violet-200/80 bg-white px-1.5 py-0.5">
                          {attr.table}
                        </span>
                        <span className="rounded border border-violet-200/80 bg-white px-1.5 py-0.5">
                          Grain: {attr.grain}
                        </span>
                      </div>
                      <p
                        className={`mt-1.5 text-xs leading-relaxed text-slate-700 ${
                          isExpanded ? "" : "line-clamp-2"
                        }`}
                      >
                        {attr.description}
                      </p>
                      {attr.description.length > 125 && (
                        <button
                          type="button"
                          onClick={() => toggleExpand(cardKey)}
                          className="mt-1 inline-flex items-center gap-0.5 text-[10px] font-semibold text-violet-700 hover:text-violet-900"
                        >
                          {isExpanded ? (
                            <>
                              Show less <ChevronUp className="h-3 w-3" />
                            </>
                          ) : (
                            <>
                              Read full rule <ChevronDown className="h-3 w-3" />
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* Compact Expandable Term Grain Cards */}
            {termDefinitions.length > 0 && (
              <div className="space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Referenced Terms & Table Grains ({termDefinitions.length})
                </div>
                {termDefinitions.map((def, idx) => {
                  const cardKey = `term-${def.name}-${idx}`;
                  const isExpanded = Boolean(expandedCards[cardKey]);
                  return (
                    <div
                      key={cardKey}
                      className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800">
                            {def.kind}
                          </span>
                          <span className="text-xs font-semibold text-slate-900">
                            {def.name}
                          </span>
                        </div>
                        {def.certified ? (
                          <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700">
                            <CheckCircle2 className="h-3 w-3" />
                            Certified
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[10px] font-medium text-amber-700">
                            <AlertCircle className="h-3 w-3" />
                            Uncertified Table
                          </span>
                        )}
                      </div>

                      <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-slate-600">
                        <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5">
                          {def.table}
                        </span>
                        <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5">
                          Grain: {def.grain}
                        </span>
                      </div>

                      {def.description && (
                        <>
                          <p
                            className={`mt-1.5 text-xs leading-relaxed text-slate-700 ${
                              isExpanded ? "" : "line-clamp-2"
                            }`}
                          >
                            {def.description}
                          </p>
                          {def.description.length > 125 && (
                            <button
                              type="button"
                              onClick={() => toggleExpand(cardKey)}
                              className="mt-1 inline-flex items-center gap-0.5 text-[10px] font-semibold text-slate-600 hover:text-slate-900"
                            >
                              {isExpanded ? (
                                <>
                                  Collapse <ChevronUp className="h-3 w-3" />
                                </>
                              ) : (
                                <>
                                  Expand unit & grain notes <ChevronDown className="h-3 w-3" />
                                </>
                              )}
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
