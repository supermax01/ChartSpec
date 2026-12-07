"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  GitBranch,
  ShieldAlert,
  X,
} from "lucide-react";
import { findSqlLineMatchesForTable } from "@/lib/sqlLineage";
import type { JoinGraphEdge, JoinGraphNode, QuerySession } from "@/lib/types";

interface Props {
  session: QuerySession;
}

interface PositionedNode {
  node: JoinGraphNode;
  x: number;
  y: number;
  w: number;
  h: number;
}

function schemaColors(schema: string) {
  if (schema === "fhir_r4") {
    return {
      fill: "#f5f3ff",
      stroke: "#a78bfa",
      activeStroke: "#6d28d9",
      title: "#4c1d95",
      sub: "#5b21b6",
      badgeBg: "#ede9fe",
      badgeText: "#5b21b6",
    };
  }
  if (schema === "mimiciv_icu") {
    return {
      fill: "#ecfdf5",
      stroke: "#6ee7b7",
      activeStroke: "#047857",
      title: "#064e3b",
      sub: "#065f46",
      badgeBg: "#d1fae5",
      badgeText: "#065f46",
    };
  }
  return {
    fill: "#f0f9ff",
    stroke: "#7dd3fc",
    activeStroke: "#0369a1",
    title: "#0c4a6e",
    sub: "#075985",
    badgeBg: "#e0f2fe",
    badgeText: "#075985",
  };
}

function computeSvgGraphLayout(
  nodes: JoinGraphNode[],
  edges: JoinGraphEdge[],
): { width: number; height: number; placed: PositionedNode[] } {
  const W = 680;
  const NODE_H = 58;
  if (nodes.length === 0) {
    return { width: W, height: 80, placed: [] };
  }
  if (nodes.length === 1) {
    return {
      width: W,
      height: 86,
      placed: [{ node: nodes[0], x: 210, y: 14, w: 260, h: NODE_H }],
    };
  }
  if (nodes.length === 2) {
    return {
      width: W,
      height: 92,
      placed: [
        { node: nodes[0], x: 14, y: 17, w: 230, h: NODE_H },
        { node: nodes[1], x: 436, y: 17, w: 230, h: NODE_H },
      ],
    };
  }

  // Compute node degree to distinguish linear chains (e.g. FHIR -> ED -> Enc -> ICU) from stars
  const degree = new Map<string, number>();
  for (const n of nodes) degree.set(n.id, 0);
  for (const e of edges) {
    degree.set(e.from, (degree.get(e.from) ?? 0) + 1);
    degree.set(e.to, (degree.get(e.to) ?? 0) + 1);
  }

  let hubNode = nodes[0];
  let maxDeg = -1;
  for (const n of nodes) {
    const d = degree.get(n.id) ?? 0;
    const anchorBonus = n.role === "Anchor" ? 0.5 : 0;
    if (d + anchorBonus > maxDeg) {
      maxDeg = d + anchorBonus;
      hubNode = n;
    }
  }
  const trueMaxDeg = Math.max(...Array.from(degree.values()), 0);

  // 4-node chain (max degree <= 2): crisp 2x2 snake flow with wide horizontal label channels
  if (nodes.length === 4 && trueMaxDeg <= 2) {
    return {
      width: W,
      height: 176,
      placed: [
        { node: nodes[0], x: 14, y: 16, w: 232, h: NODE_H },
        { node: nodes[1], x: 434, y: 16, w: 232, h: NODE_H },
        { node: nodes[2], x: 434, y: 102, w: 232, h: NODE_H },
        { node: nodes[3], x: 14, y: 102, w: 232, h: NODE_H },
      ],
    };
  }

  // 3+ nodes star / 3-column hub-and-spoke layout
  // Co-locate non-hub nodes that share a direct edge (e.g. diagnoses_icd <-> d_icd_diagnoses)
  const others = nodes.filter((n) => n.id !== hubNode.id);
  const leftNodes: JoinGraphNode[] = [];
  const rightNodes: JoinGraphNode[] = [];
  const assigned = new Set<string>();

  for (const n of others) {
    if (assigned.has(n.id)) continue;
    const nonHubPartner = others.find(
      (m) =>
        !assigned.has(m.id) &&
        m.id !== n.id &&
        edges.some(
          (e) => (e.from === n.id && e.to === m.id) || (e.from === m.id && e.to === n.id),
        ),
    );
    if (nonHubPartner) {
      const targetSide = rightNodes.length <= leftNodes.length ? rightNodes : leftNodes;
      targetSide.push(n, nonHubPartner);
      assigned.add(n.id);
      assigned.add(nonHubPartner.id);
    }
  }
  for (const n of others) {
    if (assigned.has(n.id)) continue;
    if (leftNodes.length <= rightNodes.length) {
      leftNodes.push(n);
    } else {
      rightNodes.push(n);
    }
    assigned.add(n.id);
  }

  const maxRows = Math.max(leftNodes.length, rightNodes.length, 1);
  const rowGap = 76;
  const totalH = Math.max(104, maxRows * rowGap + 20);
  const colW = 166;

  const placed: PositionedNode[] = [];
  leftNodes.forEach((n, idx) => {
    const spanH = (leftNodes.length - 1) * rowGap + NODE_H;
    const startY = Math.round((totalH - spanH) / 2);
    placed.push({ node: n, x: 8, y: startY + idx * rowGap, w: colW, h: NODE_H });
  });

  placed.push({
    node: hubNode,
    x: Math.round((W - colW) / 2),
    y: Math.round((totalH - NODE_H) / 2),
    w: colW,
    h: NODE_H,
  });

  rightNodes.forEach((n, idx) => {
    const spanH = (rightNodes.length - 1) * rowGap + NODE_H;
    const startY = Math.round((totalH - spanH) / 2);
    placed.push({ node: n, x: W - colW - 8, y: startY + idx * rowGap, w: colW, h: NODE_H });
  });

  return { width: W, height: totalH, placed };
}

function truncateText(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, maxChars - 1)}…`;
}

const SQL_KEYWORD_RE =
  /\b(WITH|SELECT|DISTINCT|ON|FROM|LEFT|RIGHT|INNER|FULL|CROSS|JOIN|USING|WHERE|AND|OR|NOT|IN|IS|NULL|AS|GROUP\s+BY|ORDER\s+BY|PARTITION\s+BY|HAVING|LIMIT|CASE|WHEN|THEN|ELSE|END|OVER|RANGE|BETWEEN|INTERVAL|PRECEDING|CURRENT\s+ROW|ASC|DESC|COALESCE|ROUND|SUM|AVG|MIN|MAX|COUNT|LOWER|UPPER|RTRIM|TRIM|BOOL_OR|LAG|EXTRACT|EPOCH|FILTER|EXISTS|CAST|NUMERIC)\b/gi;

function highlightSqlLine(line: string): React.ReactNode[] {
  const commentIdx = line.indexOf("--");
  const codePart = commentIdx >= 0 ? line.slice(0, commentIdx) : line;
  const commentPart = commentIdx >= 0 ? line.slice(commentIdx) : "";

  // Split by single-quoted string literals first so keywords inside literals aren't colored
  const segments = codePart.split(/('(?:''|[^'])*')/g);
  const out: React.ReactNode[] = [];

  segments.forEach((seg, sIdx) => {
    if (!seg) return;
    if (seg.startsWith("'") && seg.endsWith("'")) {
      out.push(
        <span key={`str-${sIdx}`} className="text-amber-300">
          {seg}
        </span>,
      );
      return;
    }

    let last = 0;
    let m: RegExpExecArray | null;
    SQL_KEYWORD_RE.lastIndex = 0;
    while ((m = SQL_KEYWORD_RE.exec(seg)) !== null) {
      if (m.index > last) {
        out.push(seg.slice(last, m.index));
      }
      out.push(
        <span key={`kw-${sIdx}-${m.index}`} className="font-semibold text-sky-300">
          {m[0]}
        </span>,
      );
      last = m.index + m[0].length;
    }
    if (last < seg.length) {
      out.push(seg.slice(last));
    }
  });

  if (commentPart) {
    out.push(
      <span key="comment" className="italic text-slate-400">
        {commentPart}
      </span>,
    );
  }
  return out;
}

export function SqlJoinGraphPane({ session }: Props) {
  const [copied, setCopied] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [sqlTab, setSqlTab] = useState<"certified" | "control">("certified");

  useEffect(() => {
    setSelectedNodeId(null);
    setSqlTab("certified");
  }, [session.question, session.sql_code]);

  const { nodes, edges } = session.join_graph;
  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);

  const normalizedEdges = useMemo(
    () =>
      edges.map((e) => {
        const src = nodeById.get(e.from);
        const tgt = nodeById.get(e.to);
        const isCrossSchema =
          src && tgt ? src.schema !== tgt.schema : Boolean(e.crossSchema);
        const isFhirBridge =
          isCrossSchema &&
          Boolean(src?.schema === "fhir_r4" || tgt?.schema === "fhir_r4");
        return { ...e, crossSchema: isCrossSchema, isFhirBridge };
      }),
    [edges, nodeById],
  );

  const layout = useMemo(() => computeSvgGraphLayout(nodes, normalizedEdges), [nodes, normalizedEdges]);
  const posById = useMemo(
    () => new Map(layout.placed.map((p) => [p.node.id, p])),
    [layout.placed],
  );

  const selectedNode = selectedNodeId ? nodeById.get(selectedNodeId) ?? null : null;

  const connectedNodeIds = useMemo(() => {
    if (!selectedNodeId) return null;
    const set = new Set<string>([selectedNodeId]);
    for (const e of normalizedEdges) {
      if (e.from === selectedNodeId) set.add(e.to);
      if (e.to === selectedNodeId) set.add(e.from);
    }
    return set;
  }, [selectedNodeId, normalizedEdges]);

  const activeSql =
    sqlTab === "control" && session.control_bug_comparison
      ? session.control_bug_comparison.naive_sql
      : session.sql_code;

  const highlightedLines = useMemo(() => {
    if (!selectedNode || sqlTab === "control") return new Set<number>();
    return findSqlLineMatchesForTable(activeSql, selectedNode);
  }, [selectedNode, activeSql, sqlTab]);

  const handleCopy = async () => {
    if (!activeSql) return;
    await navigator.clipboard.writeText(activeSql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const sqlLines = activeSql ? activeSql.split("\n") : [];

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
              {nodes.length} table{nodes.length === 1 ? "" : "s"} • {normalizedEdges.length} semantic
              join{normalizedEdges.length === 1 ? "" : "s"}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleCopy}
          disabled={!activeSql}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
        >
          {copied ? (
            <Check className="h-3.5 w-3.5 text-emerald-600" />
          ) : (
            <Copy className="h-3.5 w-3.5" />
          )}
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
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
          <span className="font-medium">Semantic Join Path & Grain Diagram</span>
          <div className="flex items-center gap-1.5 text-[10px]">
            <span className="rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 font-medium text-sky-800">
              mimiciv_hosp
            </span>
            <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-800">
              mimiciv_icu
            </span>
            <span className="rounded border border-violet-200 bg-violet-50 px-1.5 py-0.5 font-medium text-violet-800">
              fhir_r4
            </span>
          </div>
        </div>

        {nodes.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
            {session.mode === "live"
              ? "No SQL table lineage executed for this response."
              : "Select a clinical preset or run a live query to inspect join lineage."}
          </div>
        ) : (
          <>
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50/70 p-2">
              <svg
                viewBox={`0 0 ${layout.width} ${layout.height}`}
                className="h-auto w-full select-none"
                role="img"
                aria-label="Semantic SQL Join Path Diagram"
              >
                <defs>
                  <marker
                    id="arrow-std"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#64748b" />
                  </marker>
                  <marker
                    id="arrow-cross"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#7c3aed" />
                  </marker>
                </defs>

                {/* Directed join edges */}
                {normalizedEdges.map((edge, idx) => {
                  const src = posById.get(edge.from);
                  const tgt = posById.get(edge.to);
                  if (!src || !tgt) return null;

                  const isHighlighted =
                    !selectedNodeId ||
                    edge.from === selectedNodeId ||
                    edge.to === selectedNodeId;

                  const srcCx = src.x + src.w / 2;
                  const srcCy = src.y + src.h / 2;
                  const tgtCx = tgt.x + tgt.w / 2;
                  const tgtCy = tgt.y + tgt.h / 2;

                  let x1 = srcCx;
                  let y1 = srcCy;
                  let x2 = tgtCx;
                  let y2 = tgtCy;
                  let pathD = "";

                  const sameCol = Math.abs(srcCx - tgtCx) < 40;
                  if (sameCol) {
                    y1 = srcCy < tgtCy ? src.y + src.h : src.y;
                    y2 = srcCy < tgtCy ? tgt.y : tgt.y + tgt.h;
                    pathD = `M ${x1} ${y1} L ${x2} ${y2}`;
                  } else {
                    const goingRight = srcCx < tgtCx;
                    x1 = goingRight ? src.x + src.w : src.x;
                    x2 = goingRight ? tgt.x : tgt.x + tgt.w;
                    const midX = (x1 + x2) / 2;
                    pathD = `M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`;
                  }

                  // Position compact cardinality + join key pill cleanly inside the channel
                  const horizGap = Math.abs(x2 - x1);
                  const labelX = (x1 + x2) / 2;
                  const labelY = (y1 + y2) / 2 + (sameCol ? 0 : y1 === y2 ? -10 : 0);
                  const shortKey = truncateText(
                    edge.on.replace(/\s*=\s*.+$/, "").replace(/,\s*.+$/, "+"),
                    horizGap > 120 ? 18 : 9,
                  );
                  const pillLabel =
                    sameCol || horizGap < 72
                      ? edge.cardinality
                      : `${shortKey} • ${edge.cardinality}`;
                  const pillW = Math.max(28, pillLabel.length * 5.4 + 10);

                  const strokeColor = edge.isFhirBridge
                    ? "#7c3aed"
                    : edge.crossSchema
                      ? "#0284c7"
                      : "#64748b";

                  return (
                    <g
                      key={`edge-${idx}`}
                      opacity={isHighlighted ? 1 : 0.25}
                      className="transition-opacity duration-150"
                    >
                      <path
                        d={pathD}
                        fill="none"
                        stroke={strokeColor}
                        strokeWidth={
                          selectedNodeId && isHighlighted ? 2.2 : 1.6
                        }
                        strokeDasharray={edge.crossSchema ? "5 3" : undefined}
                        markerEnd={
                          edge.isFhirBridge ? "url(#arrow-cross)" : "url(#arrow-std)"
                        }
                      />
                      <rect
                        x={labelX - pillW / 2}
                        y={labelY - 8.5}
                        width={pillW}
                        height={17}
                        rx={4}
                        fill="#ffffff"
                        stroke={edge.isFhirBridge ? "#c4b5fd" : "#cbd5e1"}
                        strokeWidth={1}
                      />
                      <text
                        x={labelX}
                        y={labelY + 3}
                        textAnchor="middle"
                        fontSize="9"
                        fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                        fontWeight="600"
                        fill={edge.isFhirBridge ? "#5b21b6" : "#334155"}
                      >
                        {pillLabel}
                      </text>
                    </g>
                  );
                })}

                {/* Clickable schema-colored table nodes */}
                {layout.placed.map(({ node, x, y, w, h }) => {
                  const colors = schemaColors(node.schema);
                  const isSelected = selectedNodeId === node.id;
                  const isDimmed =
                    Boolean(connectedNodeIds) && !connectedNodeIds!.has(node.id);
                  const roleW = Math.max(40, node.role.length * 5.6 + 10);

                  return (
                    <g
                      key={node.id}
                      transform={`translate(${x}, ${y})`}
                      onClick={() =>
                        setSelectedNodeId((prev) => (prev === node.id ? null : node.id))
                      }
                      opacity={isDimmed ? 0.32 : 1}
                      className="cursor-pointer transition-opacity duration-150"
                    >
                      <rect
                        x={0}
                        y={0}
                        width={w}
                        height={h}
                        rx={8}
                        fill={colors.fill}
                        stroke={isSelected ? colors.activeStroke : colors.stroke}
                        strokeWidth={isSelected ? 2.4 : 1.3}
                      />
                      <text
                        x={8}
                        y={16}
                        fontSize="9.5"
                        fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                        fill={colors.sub}
                        opacity={0.85}
                      >
                        {node.schema}
                      </text>

                      <rect
                        x={w - roleW - 6}
                        y={5}
                        width={roleW}
                        height={15}
                        rx={4}
                        fill={colors.badgeBg}
                      />
                      <text
                        x={w - roleW / 2 - 6}
                        y={15.5}
                        textAnchor="middle"
                        fontSize="8.5"
                        fontWeight="600"
                        fill={colors.badgeText}
                      >
                        {truncateText(node.role, 16)}
                      </text>

                      <text
                        x={8}
                        y={33}
                        fontSize="10.5"
                        fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                        fontWeight="700"
                        fill={colors.title}
                      >
                        {truncateText(node.table, 20)}
                      </text>

                      <text x={8} y={48} fontSize="9" fill={colors.sub}>
                        {truncateText(`Grain: ${node.grain}`, 26)}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>

            {selectedNode ? (
              <div className="mt-2.5 flex items-center justify-between gap-2 rounded-lg border border-slate-300 bg-slate-900 px-3 py-1.5 text-[11px] text-slate-100">
                <div className="truncate">
                  <span className="font-mono font-semibold text-sky-300">
                    {selectedNode.schema}.{selectedNode.table}
                  </span>
                  <span className="mx-1.5 text-slate-400">•</span>
                  <span className="text-slate-300">Grain: {selectedNode.grain}</span>
                  <span className="mx-1.5 text-slate-400">•</span>
                  <span className="text-emerald-300">
                    {highlightedLines.size} SQL line{highlightedLines.size === 1 ? "" : "s"} highlighted
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedNodeId(null)}
                  className="inline-flex shrink-0 items-center gap-1 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-200 hover:bg-slate-700"
                >
                  <X className="h-3 w-3" />
                  Clear
                </button>
              </div>
            ) : (
              <p className="mt-1.5 text-[10px] text-slate-400">
                Tip: click any table node in the diagram to highlight its join edges and matching SQL lines.
              </p>
            )}

            {normalizedEdges.length > 0 && (
              <div className="mt-2.5 space-y-1">
                {normalizedEdges.map((edge, idx) => {
                  const activeEdge =
                    !selectedNodeId ||
                    edge.from === selectedNodeId ||
                    edge.to === selectedNodeId;
                  return (
                    <div
                      key={idx}
                      className={`flex flex-wrap items-center justify-between gap-1 rounded-md border px-2.5 py-1 text-[11px] transition-opacity ${
                        activeEdge ? "opacity-100" : "opacity-35"
                      } ${
                        edge.isFhirBridge
                          ? "border-dashed border-violet-300 bg-violet-50/60 text-violet-900"
                          : edge.crossSchema
                            ? "border-dashed border-sky-300 bg-sky-50/50 text-sky-900"
                            : "border-slate-200 bg-slate-50 text-slate-700"
                      }`}
                    >
                      <span className="font-mono font-medium">
                        {edge.from} → {edge.to}
                      </span>
                      <span className="flex items-center gap-1.5">
                        <span className="font-mono text-[10px] text-slate-500">
                          ON {edge.on}
                        </span>
                        <span className="rounded bg-white px-1.5 py-0.5 font-semibold text-slate-800 shadow-2xs">
                          {edge.cardinality}
                        </span>
                        {edge.isFhirBridge ? (
                          <span className="rounded bg-violet-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                            FHIR Bridge
                          </span>
                        ) : edge.crossSchema ? (
                          <span className="rounded bg-sky-700 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                            Cross-Schema
                          </span>
                        ) : null}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>

      <div className="flex-1 p-4">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs font-medium text-slate-600">
            {sqlTab === "control" ? "Naive Schema-Only Control SQL (Silent Bug)" : "Executed PostgreSQL Query"}
          </p>

          {session.control_bug_comparison && (
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setSqlTab("certified")}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition ${
                  sqlTab === "certified"
                    ? "bg-white text-emerald-800 shadow-2xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                Certified SQL
              </button>
              <button
                type="button"
                onClick={() => setSqlTab("control")}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition ${
                  sqlTab === "control"
                    ? "bg-white text-rose-700 shadow-2xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <AlertTriangle className="h-3 w-3 text-rose-600" />
                Naive Control Bug
              </button>
            </div>
          )}
        </div>

        {sqlTab === "control" && session.control_bug_comparison && (
          <div className="mb-2.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
            <p className="font-semibold">
              Silent Clinical Bug — {session.control_bug_comparison.bug_title}
            </p>
            <div className="mt-1.5 space-y-1 text-[11px] leading-snug">
              <p className="rounded bg-rose-100/90 px-2 py-1 font-mono text-rose-900">
                <strong className="font-sans">Naive Control:</strong>{" "}
                {session.control_bug_comparison.wrong_summary}
              </p>
              <p className="rounded bg-emerald-100/80 px-2 py-1 font-mono text-emerald-900">
                <strong className="font-sans">Certified Arm 2:</strong>{" "}
                {session.control_bug_comparison.certified_summary}
              </p>
            </div>
          </div>
        )}

        {!activeSql ? (
          <div className="rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-slate-400">
            -- No SQL query generated for this prompt --
          </div>
        ) : (
          <pre
            className={`max-h-80 overflow-auto rounded-lg bg-slate-950 py-2.5 font-mono text-[11px] leading-relaxed text-slate-100 ${
              sqlTab === "control" ? "ring-2 ring-rose-500/40" : ""
            }`}
          >
            <code>
              {sqlLines.map((line, idx) => {
                const isMatch = highlightedLines.has(idx);
                return (
                  <div
                    key={idx}
                    className={`flex px-3 ${
                      isMatch
                        ? "border-l-2 border-emerald-400 bg-emerald-500/15"
                        : "border-l-2 border-transparent"
                    }`}
                  >
                    <span className="mr-3 w-5 shrink-0 select-none text-right text-[10px] text-slate-500">
                      {idx + 1}
                    </span>
                    <span className="whitespace-pre">{highlightSqlLine(line)}</span>
                  </div>
                );
              })}
            </code>
          </pre>
        )}
      </div>
    </section>
  );
}
