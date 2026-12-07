"use client";

import {
  AlertCircle,
  BarChart3,
  Download,
  MessageSquareText,
  ShieldAlert,
  Table2,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { detectOutcomeColumn } from "@/lib/sqlLineage";
import type { QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
}

interface ChartDatum {
  label: string;
  shortLabel: string;
  value: number;
  outcomePositive: boolean | null;
  outcomeRaw: unknown;
}

function downloadCsv(columns: string[], rows: Record<string, unknown>[], filename: string) {
  const escape = (val: unknown) => {
    const s = val === null || val === undefined ? "" : String(val);
    return s.includes(",") || s.includes('"') || s.includes("\n")
      ? `"${s.replace(/"/g, '""')}"`
      : s;
  };
  const header = columns.map(escape).join(",");
  const body = rows.map((r) => columns.map((c) => escape(r[c])).join(",")).join("\n");
  const blob = new Blob([`${header}\n${body}\n`], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function isPositiveOutcome(val: unknown): boolean | null {
  if (typeof val === "boolean") return val;
  if (val === 1 || val === "1" || val === "true") return true;
  if (val === 0 || val === "0" || val === "false") return false;
  return null;
}

function formatOutcomeLegend(outcomeKey: string): { pos: string; neg: string } {
  const lower = outcomeKey.toLowerCase();
  if (lower === "died_28d" || lower.includes("28d")) {
    return { pos: "Died ≤28d", neg: "Survived 28d" };
  }
  if (lower.includes("mortality") || lower.includes("expire") || lower.includes("died")) {
    return { pos: "In-Hospital Death", neg: "Survived" };
  }
  if (lower.includes("aki")) {
    return { pos: "KDIGO AKI", neg: "No AKI" };
  }
  if (lower.includes("oliguria")) {
    return { pos: "Oliguric (<0.5)", neg: "Non-Oliguric" };
  }
  if (lower.includes("readmission")) {
    return { pos: "30d Readmission", neg: "Index / Non-Readmit" };
  }
  return { pos: `${outcomeKey}: true`, neg: `${outcomeKey}: false` };
}

function formatAxisNumber(val: number): string {
  const abs = Math.abs(val);
  if (abs >= 10000) return `${(val / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  if (abs >= 1000) return val.toLocaleString("en-US", { maximumFractionDigits: 0 });
  if (Number.isInteger(val)) return String(val);
  return val.toLocaleString("en-US", { maximumFractionDigits: 3 });
}

function compactTickLabel(raw: string): string {
  if (raw.length <= 14) return raw;
  return `${raw.slice(0, 13)}…`;
}

export function CohortResultPane({ session }: Props) {
  const { rows, columns, chart, truncated, proseResponse, sql_code } = session;

  const outcomeKey =
    chart.outcomeKey ?? detectOutcomeColumn(columns, rows, chart.xKey, chart.yKey);

  const numericData: ChartDatum[] = rows
    .slice(0, 20)
    .map((r) => {
      const fullLabel = String(r[chart.xKey] ?? r[columns[0]] ?? "");
      const rawY = r[chart.yKey];
      const numVal = typeof rawY === "number" ? rawY : Number(rawY);
      const outcomeRaw = outcomeKey ? r[outcomeKey] : undefined;
      return {
        label: fullLabel,
        shortLabel: compactTickLabel(fullLabel),
        value: numVal,
        outcomePositive: outcomeKey ? isPositiveOutcome(outcomeRaw) : null,
        outcomeRaw,
      };
    })
    .filter((d) => Number.isFinite(d.value));

  const hasOutcomeEncoding =
    Boolean(outcomeKey) && numericData.some((d) => d.outcomePositive !== null);
  const posCount = numericData.filter((d) => d.outcomePositive === true).length;
  const negCount = numericData.filter((d) => d.outcomePositive === false).length;
  const legendLabels = outcomeKey ? formatOutcomeLegend(outcomeKey) : null;

  const showBarChart = numericData.length >= 2;
  const showSingleRowKpis = rows.length === 1 && columns.length >= 1;
  const isRefusalOrNarrativeOnly = rows.length === 0 && Boolean(proseResponse);

  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <BarChart3 className="h-4 w-4 text-sky-600" />
          <div>
            <h2 className="text-sm font-semibold text-slate-900">1. Cohort Result & Chart</h2>
            <p className="text-xs text-slate-500">
              {rows.length} row{rows.length === 1 ? "" : "s"} returned
              {chart.unit ? ` • Unit: ${chart.unit}` : ""}
              {outcomeKey ? ` • Stratified by ${outcomeKey}` : ""}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => downloadCsv(columns, rows, "chartspec-cohort-export.csv")}
          disabled={rows.length === 0}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
        >
          <Download className="h-3.5 w-3.5" />
          CSV
        </button>
      </div>

      {truncated && (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          Result capped at 100 rows by Auto Ontology API.
        </div>
      )}

      {proseResponse && (
        <div
          className={`mx-4 mt-3 rounded-lg border px-3 py-2.5 text-xs leading-relaxed ${
            isRefusalOrNarrativeOnly && !sql_code
              ? "border-amber-200 bg-amber-50/80 text-amber-950"
              : "border-sky-200 bg-sky-50/60 text-slate-800"
          }`}
        >
          <div className="mb-1 flex items-center gap-1.5 font-semibold">
            {isRefusalOrNarrativeOnly && !sql_code ? (
              <>
                <ShieldAlert className="h-3.5 w-3.5 text-amber-700" />
                <span>Ontology Scope Guardrail / Refusal</span>
              </>
            ) : (
              <>
                <MessageSquareText className="h-3.5 w-3.5 text-sky-700" />
                <span>Agent Clinical Summary</span>
              </>
            )}
          </div>
          <p className="whitespace-pre-line">{proseResponse}</p>
        </div>
      )}

      {showSingleRowKpis && (
        <div className="border-b border-slate-100 p-4">
          <p className="mb-2 text-xs font-medium text-slate-600">Verified Cohort Summary Metrics</p>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {columns.slice(0, 6).map((col) => (
              <div
                key={col}
                className="rounded-lg border border-slate-200 bg-slate-50/80 px-3 py-2.5"
              >
                <p className="font-mono text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                  {col}
                </p>
                <p className="mt-1 font-mono text-lg font-bold text-slate-900">
                  {rows[0][col] === null || rows[0][col] === undefined
                    ? "NULL"
                    : String(rows[0][col])}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {showBarChart && (
        <div className="border-b border-slate-100 p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-medium text-slate-700">{chart.title}</p>
            <div className="flex flex-wrap items-center gap-2.5 text-[11px]">
              {hasOutcomeEncoding && legendLabels ? (
                <>
                  <span className="inline-flex items-center gap-1 font-medium text-rose-700">
                    <span className="h-2.5 w-2.5 rounded-xs bg-rose-600" />
                    {legendLabels.pos} ({posCount})
                  </span>
                  <span className="inline-flex items-center gap-1 font-medium text-sky-800">
                    <span className="h-2.5 w-2.5 rounded-xs bg-sky-600" />
                    {legendLabels.neg} ({negCount})
                  </span>
                </>
              ) : chart.unit ? (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-600">
                  Y-axis: {chart.unit}
                </span>
              ) : null}
            </div>
          </div>

          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={numericData}
                margin={{ top: 8, right: 12, left: chart.unit ? 6 : 0, bottom: 24 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis
                  dataKey="shortLabel"
                  interval={numericData.length <= 15 ? 0 : "preserveStartEnd"}
                  minTickGap={0}
                  tick={{ fontSize: 10, fill: "#334155" }}
                  angle={numericData.length > 4 ? -32 : 0}
                  textAnchor={numericData.length > 4 ? "end" : "middle"}
                  height={numericData.length > 4 ? 54 : 30}
                  tickMargin={4}
                />
                <YAxis
                  tickFormatter={formatAxisNumber}
                  tick={{ fontSize: 10, fill: "#475569" }}
                  width={56}
                  label={
                    chart.unit
                      ? {
                          value: chart.unit,
                          angle: -90,
                          position: "insideLeft",
                          offset: 2,
                          style: { fontSize: 10, fill: "#64748b", fontWeight: 600 },
                        }
                      : undefined
                  }
                />
                <Tooltip
                  cursor={{ fill: "#f1f5f9" }}
                  content={({ active, payload }) => {
                    if (!active || !payload || payload.length === 0) return null;
                    const item = payload[0].payload as ChartDatum;
                    return (
                      <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md">
                        <p className="font-mono font-semibold text-slate-900">
                          {chart.xKey}: {item.label}
                        </p>
                        <p className="mt-0.5 text-slate-700">
                          <span className="font-mono text-slate-500">{chart.yKey}:</span>{" "}
                          <strong className="font-mono">
                            {item.value.toLocaleString("en-US", { maximumFractionDigits: 4 })}
                            {chart.unit ? ` ${chart.unit}` : ""}
                          </strong>
                        </p>
                        {hasOutcomeEncoding && legendLabels && item.outcomePositive !== null && (
                          <p
                            className={`mt-1 inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              item.outcomePositive
                                ? "bg-rose-50 text-rose-700"
                                : "bg-sky-50 text-sky-700"
                            }`}
                          >
                            {item.outcomePositive ? legendLabels.pos : legendLabels.neg}
                          </p>
                        )}
                      </div>
                    );
                  }}
                />
                <Bar dataKey="value" radius={[4, 4, 0, 0]}>
                  {numericData.map((entry, idx) => {
                    let fill = "#0284c7";
                    if (hasOutcomeEncoding) {
                      fill = entry.outcomePositive ? "#e11d48" : "#0284c7";
                    } else if (entry.value < 0) {
                      fill = "#d97706";
                    } else if (
                      /\b(aki stage|oligur|hypotens|high shock)\b/i.test(entry.label) &&
                      !/^no\b/i.test(entry.label)
                    ) {
                      fill = "#e11d48";
                    }
                    return <Cell key={`bar-${idx}`} fill={fill} />;
                  })}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-auto p-4">
        <div className="mb-2 flex items-center justify-between text-xs font-medium text-slate-600">
          <span className="flex items-center gap-1.5">
            <Table2 className="h-3.5 w-3.5" />
            Verified Query Rows
          </span>
          {columns.length > 0 && (
            <span className="font-mono text-[10px] text-slate-400">
              {columns.length} col{columns.length === 1 ? "" : "s"}
            </span>
          )}
        </div>
        {rows.length === 0 ? (
          <p className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">
            {isRefusalOrNarrativeOnly
              ? "Query was refused cleanly by ontology scope guardrails (0 SQL rows executed)."
              : "No tabular rows returned for this query."}
          </p>
        ) : (
          <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="sticky top-0 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                <tr>
                  {columns.map((col) => (
                    <th key={col} className="whitespace-nowrap px-3 py-2">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((row, rIdx) => (
                  <tr key={rIdx} className="hover:bg-slate-50">
                    {columns.map((col) => {
                      const val = row[col];
                      const isOutcomeCol = col === outcomeKey && typeof val === "boolean";
                      return (
                        <td
                          key={col}
                          className="whitespace-nowrap px-3 py-1.5 font-mono text-[11px] text-slate-800"
                        >
                          {val === null || val === undefined ? (
                            <span className="text-slate-400">NULL</span>
                          ) : isOutcomeCol ? (
                            <span
                              className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                val
                                  ? "bg-rose-50 text-rose-700 ring-1 ring-rose-200"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {String(val)}
                            </span>
                          ) : (
                            String(val)
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
