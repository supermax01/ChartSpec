"use client";

import { Download, Table2, BarChart3, AlertCircle } from "lucide-react";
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
import type { QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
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

export function CohortResultPane({ session }: Props) {
  const { rows, columns, chart, truncated } = session;

  const numericData = rows
    .slice(0, 20)
    .map((r) => ({
      label: String(r[chart.xKey] ?? r[columns[0]] ?? ""),
      value: Number(r[chart.yKey] ?? 0),
    }))
    .filter((d) => !Number.isNaN(d.value));

  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <BarChart3 className="h-4 w-4 text-sky-600" />
          <div>
            <h2 className="text-sm font-semibold text-slate-900">1. Cohort Result & Chart</h2>
            <p className="text-xs text-slate-500">
              {rows.length} row{rows.length === 1 ? "" : "s"} returned
              {chart.unit ? ` • ${chart.unit}` : ""}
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

      {numericData.length > 0 && (
        <div className="border-b border-slate-100 p-4">
          <p className="mb-2 text-xs font-medium text-slate-600">{chart.title}</p>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={numericData} margin={{ top: 8, right: 12, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="label"
                  tick={{ fontSize: 10, fill: "#475569" }}
                  angle={-22}
                  textAnchor="end"
                  height={48}
                />
                <YAxis tick={{ fontSize: 10, fill: "#475569" }} width={54} />
                <Tooltip
                  contentStyle={{
                    fontSize: "12px",
                    borderRadius: "8px",
                    borderColor: "#cbd5e1",
                  }}
                />
                <Bar dataKey="value" radius={[4, 4, 0, 0]}>
                  {numericData.map((entry, idx) => (
                    <Cell
                      key={`bar-${idx}`}
                      fill={entry.value < 0 ? "#e11d48" : "#0284c7"}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-auto p-4">
        <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-600">
          <Table2 className="h-3.5 w-3.5" />
          Verified Query Rows
        </div>
        {rows.length === 0 ? (
          <p className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">
            No tabular rows returned for this query.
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
                    {columns.map((col) => (
                      <td
                        key={col}
                        className="whitespace-nowrap px-3 py-1.5 font-mono text-[11px] text-slate-800"
                      >
                        {row[col] === null || row[col] === undefined ? (
                          <span className="text-slate-400">NULL</span>
                        ) : (
                          String(row[col])
                        )}
                      </td>
                    ))}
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
