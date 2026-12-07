export interface JoinGraphNode {
  id: string;
  schema: string;
  table: string;
  grain: string;
  role: string;
}

export interface JoinGraphEdge {
  from: string;
  to: string;
  on: string;
  cardinality: string;
  crossSchema: boolean;
}

export interface ClinicalDefinition {
  kind: "Term" | "SQL Attribute" | string;
  name: string;
  table: string;
  grain: string;
  certified: boolean;
  description: string;
}

export interface ChartSpec {
  title: string;
  xKey: string;
  yKey: string;
  unit: string;
}

export interface PresetScenario {
  id: string;
  title: string;
  category: string;
  question: string;
  silent_trap_avoided: string;
  sql_code: string;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  chart: ChartSpec;
  join_graph: {
    nodes: JoinGraphNode[];
    edges: JoinGraphEdge[];
  };
  definitions_used: ClinicalDefinition[];
  ontology_sha256: string;
}

export interface StepTrace {
  node: string;
  phase: string;
  thought?: string;
}

export interface QuerySession {
  mode: "live" | "verified_demo";
  question: string;
  proseResponse?: string;
  sql_code: string;
  columns: string[];
  rows: Record<string, unknown>[];
  truncated?: boolean;
  chart: ChartSpec;
  join_graph: {
    nodes: JoinGraphNode[];
    edges: JoinGraphEdge[];
  };
  definitions_used: ClinicalDefinition[];
  silent_trap_avoided: string;
  ontology_sha256: string;
  steps: StepTrace[];
}

export interface LiveStatus {
  live_available: boolean;
  auto_ontology_url: string;
  preset_count: number;
}
