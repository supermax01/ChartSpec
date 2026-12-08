"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  BookmarkCheck,
  Database,
  Loader2,
  Play,
  Radio,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import demoData from "@/data/demoPresets.json";
import { CohortResultPane } from "@/components/CohortResultPane";
import { ProvenancePane } from "@/components/ProvenancePane";
import { SqlJoinGraphPane } from "@/components/SqlJoinGraphPane";
import {
  analyzeSqlLineage,
  DEFAULT_ONTOLOGY_CATALOG,
  selectLiveChartSpec,
} from "@/lib/sqlLineage";
import { streamAutoOntologyChat } from "@/lib/sseClient";
import type {
  LiveStatus,
  OntologyCatalog,
  PresetScenario,
  QuerySession,
  StepTrace,
} from "@/lib/types";

const PRESETS = demoData.presets as PresetScenario[];

function presetToSession(preset: PresetScenario, latestSha?: string): QuerySession {
  return {
    mode: "verified_demo",
    question: preset.question,
    sql_code: preset.sql_code,
    columns: preset.columns,
    rows: preset.rows,
    chart: preset.chart,
    join_graph: preset.join_graph,
    definitions_used: preset.definitions_used,
    silent_trap_avoided: preset.silent_trap_avoided,
    ontology_sha256: latestSha || preset.ontology_sha256,
    control_bug_comparison: preset.control_bug_comparison ?? null,
    steps: [
      {
        node: "retrieve",
        phase: "end",
        thought: "Resolved certified clinical Terms & SQL Attributes",
      },
      {
        node: "run_sql",
        phase: "end",
        thought: "Validated table grain & unit filters",
      },
      {
        node: "submit",
        phase: "end",
        thought: `Verified fixture result on chartspec_clinical (${preset.row_count} rows)`,
      },
    ],
  };
}

export default function HomePage() {
  const [selectedPresetId, setSelectedPresetId] = useState<string>(PRESETS[0].id);
  const [questionInput, setQuestionInput] = useState<string>(PRESETS[0].question);
  const [catalog, setCatalog] = useState<OntologyCatalog>(DEFAULT_ONTOLOGY_CATALOG);
  const catalogRef = useRef<OntologyCatalog>(DEFAULT_ONTOLOGY_CATALOG);
  const [session, setSession] = useState<QuerySession>(() => presetToSession(PRESETS[0]));
  const [status, setStatus] = useState<LiveStatus>({
    live_available: false,
    server_reachable: false,
    auth_ready: false,
    auto_ontology_url: "http://localhost:3000",
    preset_count: PRESETS.length,
  });
  const [running, setRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/status")
      .then((r) => r.json())
      .then((d: LiveStatus) => setStatus(d))
      .catch(() => {});

    fetch("/api/ontology")
      .then((r) => (r.ok ? r.json() : null))
      .then((cat: OntologyCatalog | null) => {
        if (cat && Array.isArray(cat.terms)) {
          catalogRef.current = cat;
          setCatalog(cat);
          setSession((prev) =>
            prev.mode === "verified_demo"
              ? { ...prev, ontology_sha256: cat.ontology_sha256 || prev.ontology_sha256 }
              : prev,
          );
        }
      })
      .catch(() => {});
  }, []);

  const handleSelectPreset = (preset: PresetScenario) => {
    setSelectedPresetId(preset.id);
    setQuestionInput(preset.question);
    setSession(presetToSession(preset, catalog.ontology_sha256));
    setErrorMsg(null);
  };

  const handleAskLive = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = questionInput.trim();
    if (!q) return;

    if (!status.live_available) {
      const matched = PRESETS.find((p) => p.question.toLowerCase() === q.toLowerCase());
      if (matched) {
        handleSelectPreset(matched);
        return;
      }
      if (status.server_reachable && status.auth_ready === false) {
        setErrorMsg(
          `Auto Ontology (:3000) is reachable, but admin credentials were not loaded into the UI server. Start via \`make ui-dev\` (which sources root .env) or select one of the ${PRESETS.length} verified presets above.`,
        );
      } else {
        setErrorMsg(
          `Live Auto Ontology server (:3000) is offline. Start Docker Compose with your API keys to run custom questions, or select one of the ${PRESETS.length} live-verified MIMIC-IV/FHIR cohort presets above.`,
        );
      }
      return;
    }

    setRunning(true);
    setErrorMsg(null);
    const liveSteps: StepTrace[] = [];
    let streamedSql = "";

    // Immediately clear stale preset lineage, definitions, trap banners & rows
    setSession({
      mode: "live",
      question: q,
      proseResponse: undefined,
      sql_code: "",
      columns: [],
      rows: [],
      truncated: false,
      chart: { title: q, xKey: "result", yKey: "result", unit: "" },
      join_graph: { nodes: [], edges: [] },
      definitions_used: [],
      silent_trap_avoided: null,
      ontology_sha256: catalogRef.current.ontology_sha256,
      control_bug_comparison: null,
      steps: [],
    });

    try {
      await streamAutoOntologyChat(q, crypto.randomUUID(), {
        onStep: (s) => {
          liveSteps.push(s);
          setSession((prev) => ({
            ...prev,
            mode: "live",
            question: q,
            steps: [...liveSteps],
          }));
        },
        onSql: (sql) => {
          streamedSql = sql;
          const thoughts = liveSteps.map((s) => s.thought || "").filter(Boolean);
          const lineage = analyzeSqlLineage(sql, catalogRef.current, thoughts);
          setSession((prev) => ({
            ...prev,
            mode: "live",
            sql_code: sql,
            join_graph: lineage.join_graph,
            definitions_used: lineage.definitions_used,
            silent_trap_avoided: lineage.silent_trap_avoided,
          }));
        },
        onResult: (res) => {
          const finalSql = (res.sql_code || streamedSql || "").trim();
          const cols = res.rows.length > 0 ? Object.keys(res.rows[0]) : [];
          const thoughts = [
            ...liveSteps.map((s) => s.thought || ""),
            res.response || "",
          ].filter(Boolean);
          const lineage = analyzeSqlLineage(finalSql, catalogRef.current, thoughts);
          const liveChart = selectLiveChartSpec(cols, res.rows, q);

          setSession((prev) => ({
            ...prev,
            mode: "live",
            question: q,
            proseResponse: res.response || undefined,
            sql_code: finalSql,
            columns: cols,
            rows: res.rows,
            truncated: res.truncated,
            chart: liveChart,
            join_graph: lineage.join_graph,
            definitions_used: lineage.definitions_used,
            silent_trap_avoided: lineage.silent_trap_avoided,
            ontology_sha256: catalogRef.current.ontology_sha256,
            control_bug_comparison: null,
          }));
        },
        onError: (msg) => setErrorMsg(msg),
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to query Auto Ontology");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4 px-6 py-3.5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-900 text-white">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-slate-900">
                ChartSpec Clinical Verification Workspace
              </h1>
              <p className="text-xs text-slate-500">
                MIMIC-IV Demo v2.2 + FHIR R4 Demo v2.1.0 • Powered by NVIDIA Auto Ontology
              </p>
            </div>
          </div>

          {/* Dual Trust & Provenance Header Pills */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-medium ${
                session.mode === "live"
                  ? "border-violet-200 bg-violet-50 text-violet-900"
                  : "border-slate-200 bg-slate-100 text-slate-800"
              }`}
              title={
                session.mode === "live"
                  ? "Executed live against Auto Ontology & dynamically traced via SQL lineage"
                  : "Viewing pre-verified deterministic cohort fixture from chartspec_clinical"
              }
            >
              {session.mode === "live" ? (
                <>
                  <Radio className="h-3.5 w-3.5 text-violet-600" />
                  Viewing: Live Query Execution
                </>
              ) : (
                <>
                  <BookmarkCheck className="h-3.5 w-3.5 text-slate-600" />
                  Viewing: Verified Preset Fixture
                </>
              )}
            </span>

            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-medium ${
                status.live_available
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : status.server_reachable
                    ? "border-amber-200 bg-amber-50 text-amber-900"
                    : "border-sky-200 bg-sky-50 text-sky-800"
              }`}
            >
              <Database className="h-3.5 w-3.5" />
              {status.live_available
                ? "Live Auto Ontology (:3000)"
                : status.server_reachable
                  ? "Auto Ontology (:3000) • Auth Missing"
                  : "Auto Ontology (:3000) Offline"}
            </span>

            <Link
              href="/ehr"
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-900 bg-slate-900 px-3 py-1 font-medium text-white transition hover:bg-slate-800"
            >
              <Stethoscope className="h-3.5 w-3.5" />
              EHR Chart Sandbox
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] space-y-4 px-6 py-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Verified Clinical Presets:
            </span>
            {PRESETS.map((preset) => {
              const active =
                selectedPresetId === preset.id && session.mode === "verified_demo";
              return (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => handleSelectPreset(preset)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    active
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {preset.title}
                </button>
              );
            })}
          </div>

          <form onSubmit={handleAskLive} className="flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={questionInput}
              onChange={(e) => setQuestionInput(e.target.value)}
              placeholder="Ask a clinical cohort question over MIMIC-IV + FHIR R4..."
              className="flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none"
            />
            <button
              type="submit"
              disabled={running}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
            >
              {running ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              {status.live_available ? "Run Live Query" : "Inspect Cohort"}
            </button>
          </form>

          {session.steps.length > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Sparkles className="h-3.5 w-3.5 text-sky-600" />
              {session.steps.map((step, i) => (
                <span
                  key={`${step.node}-${i}`}
                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-700"
                >
                  <strong className="font-mono">{step.node}</strong>
                  {step.thought ? `: ${step.thought}` : ` (${step.phase})`}
                </span>
              ))}
            </div>
          )}

          {errorMsg && (
            <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              {errorMsg}
            </p>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <CohortResultPane session={session} />
          <SqlJoinGraphPane session={session} />
          <ProvenancePane session={session} governance={catalog.governance} />
        </div>
      </main>
    </div>
  );
}
