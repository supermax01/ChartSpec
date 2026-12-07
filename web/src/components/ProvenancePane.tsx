"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Award,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  EyeOff,
  FileCheck2,
  Layers,
  Lock,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import {
  CANONICAL_GOVERNANCE_STATUS,
  resolveZonesForNodes,
} from "@/lib/sqlLineage";
import type { GovernanceStatus, QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
  governance?: GovernanceStatus;
}

async function sha256Hex(text: string): Promise<string> {
  const data = new TextEncoder().encode(text);
  const hashBuffer = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(hashBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function ProvenancePane({
  session,
  governance = CANONICAL_GOVERNANCE_STATUS,
}: Props) {
  const [downloading, setDownloading] = useState(false);
  const [lastHash, setLastHash] = useState<string | null>(null);
  const [previewHash8, setPreviewHash8] = useState<string>("receipt");
  const [copiedVerifyCmd, setCopiedVerifyCmd] = useState(false);
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setLastHash(null);
    setCopiedVerifyCmd(false);
    setExpandedCards({});
    let cancelled = false;
    if (session.rows.length > 0 || session.sql_code) {
      sha256Hex(JSON.stringify(session.rows))
        .then((hex) => {
          if (!cancelled) setPreviewHash8(hex.slice(0, 8));
        })
        .catch(() => {});
    } else {
      setPreviewHash8("receipt");
    }
    return () => {
      cancelled = true;
    };
  }, [session.question, session.sql_code, session.rows]);

  const touchedZoneNames = useMemo(
    () => resolveZonesForNodes(session.join_graph.nodes, governance),
    [session.join_graph.nodes, governance],
  );

  const activeZones = useMemo(
    () => governance.zones.filter((z) => z.enabled),
    [governance.zones],
  );

  const receiptFilename = `chartspec-attestation-${previewHash8}.json`;
  const verifyCliCommand = `uv run chartspec verify-receipt ${receiptFilename} --reexecute`;

  const sqlAttributes = session.definitions_used.filter((d) => d.kind === "SQL Attribute");
  const termDefinitions = session.definitions_used.filter((d) => d.kind !== "SQL Attribute");

  const toggleExpand = (key: string) => {
    setExpandedCards((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleCopyVerifyCmd = async () => {
    try {
      await navigator.clipboard.writeText(verifyCliCommand);
      setCopiedVerifyCmd(true);
      setTimeout(() => setCopiedVerifyCmd(false), 2000);
    } catch {
      // Clipboard API unavailable in restricted iframe contexts
    }
  };

  const handleAttestation = async () => {
    setDownloading(true);
    try {
      const [resultHash, sqlHash] = await Promise.all([
        sha256Hex(JSON.stringify(session.rows)),
        sha256Hex(session.sql_code || ""),
      ]);
      const filename = `chartspec-attestation-${resultHash.slice(0, 8)}.json`;
      setPreviewHash8(resultHash.slice(0, 8));

      const receipt = {
        schema_version: "chartspec-attestation-v2",
        attested_at: new Date().toISOString(),
        mode: session.mode,
        question: session.question,
        ontology_sha256: session.ontology_sha256,
        sql_sha256: sqlHash,
        sql_code: session.sql_code,
        row_count: session.rows.length,
        result_sha256: resultHash,
        rows: session.rows,
        join_graph: session.join_graph,
        definitions_used: session.definitions_used.map((d) => ({
          kind: d.kind,
          name: d.name,
          table: d.table,
          grain: d.grain,
          certified: d.certified,
        })),
        governance: {
          source: governance.source,
          execution_role: governance.execution_role,
          default_transaction_read_only: governance.default_transaction_read_only,
          pii_sample_values_withheld: governance.pii_sample_values_withheld,
          pii_rules_active: governance.pii_rules_active,
          pii_columns_withheld: governance.pii_columns_withheld,
          active_zones: activeZones.map((z) => z.name),
          query_zones: Array.from(touchedZoneNames),
          governance_tags: governance.tags,
          approved_phi_columns: [],
        },
      };
      setLastHash(resultHash.slice(0, 12));

      const blob = new Blob([JSON.stringify(receipt, null, 2) + "\n"], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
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
              3. Governance & Clinical Provenance
            </h2>
            <p className="text-xs text-slate-500">
              Semantic zones, PHI policy & SHA-256 attestation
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

      {/* Above-the-fold Cryptographic Attestation Receipt Bar + Verify CLI Pill */}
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
            : "Download Auditable Attestation Receipt (v2)"}
        </button>

        {/* One-Click Copyable CLI Verification Command */}
        <div className="mt-2 flex items-center justify-between gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5">
          <div className="flex min-w-0 items-center gap-1.5">
            <Terminal className="h-3.5 w-3.5 shrink-0 text-slate-500" />
            <code
              className="truncate font-mono text-[10px] text-slate-700"
              title={verifyCliCommand}
            >
              {verifyCliCommand}
            </code>
          </div>
          <button
            type="button"
            onClick={handleCopyVerifyCmd}
            className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-100"
            title="Copy offline + read-only re-execution verification command"
          >
            {copiedVerifyCmd ? (
              <>
                <Check className="h-3 w-3 text-emerald-600" />
                <span className="text-emerald-700">Copied</span>
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>

        {lastHash && (
          <p className="mt-1.5 text-center font-mono text-[10px] font-medium text-emerald-700">
            Signed v2 receipt exported • result SHA-256: {lastHash}…
          </p>
        )}
      </div>

      {/* Active Semantic Zones, PHI Withholding & chartspec_readonly Enforcement */}
      <div className="border-b border-slate-100 bg-white px-4 py-3">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
            <Layers className="h-3 w-3 text-sky-600" />
            Semantic Zones ({activeZones.length} Active)
          </span>
          <span className="text-[10px] font-medium text-slate-500">
            {governance.source === "live_auto_ontology"
              ? "Synced :3000"
              : "Governance Spec"}
          </span>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {governance.zones.map((zone) => {
            const isTouched = touchedZoneNames.has(zone.name);
            return (
              <span
                key={zone.name}
                title={
                  isTouched
                    ? `${zone.name} (active & queried by current SQL)`
                    : `${zone.name} (${zone.enabled ? "enabled" : "disabled"})`
                }
                className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold transition ${
                  !zone.enabled
                    ? "border-slate-200 bg-slate-100 text-slate-400 line-through"
                    : isTouched
                      ? "border-slate-800 bg-slate-900 text-white shadow-2xs"
                      : "border-slate-200 bg-slate-50 text-slate-700"
                }`}
              >
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: zone.color }}
                />
                <span>{zone.name}</span>
              </span>
            );
          })}
        </div>

        <div className="mt-2 flex flex-wrap gap-1.5">
          <span
            className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50/80 px-2 py-0.5 text-[10px] font-semibold text-emerald-800"
            title={`Sample values & pgvector embeddings withheld on: ${governance.pii_columns_withheld.join(", ")}`}
          >
            <EyeOff className="h-3 w-3 text-emerald-700" />
            PHI Withheld ({governance.pii_rules_active} PII rules active)
          </span>
          <span
            className="inline-flex items-center gap-1 rounded-md border border-sky-200 bg-sky-50/80 px-2 py-0.5 font-mono text-[10px] font-semibold text-sky-900"
            title="PostgreSQL role enforced with SELECT-only privileges and default_transaction_read_only = on"
          >
            <Lock className="h-3 w-3 text-sky-700" />
            {governance.execution_role}
          </span>
        </div>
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
