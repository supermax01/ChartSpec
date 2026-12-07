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
  outcomeKey?: string;
}

export interface ControlBugComparison {
  bug_title: string;
  naive_sql: string;
  wrong_summary: string;
  certified_summary: string;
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
  control_bug_comparison?: ControlBugComparison | null;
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
  silent_trap_avoided: string | null;
  ontology_sha256: string;
  steps: StepTrace[];
  control_bug_comparison?: ControlBugComparison | null;
}

export interface LiveStatus {
  live_available: boolean;
  server_reachable?: boolean;
  auth_ready?: boolean;
  auto_ontology_url: string;
  preset_count: number;
}

export interface OntologyCatalogTerm {
  name: string;
  table: string;
  schema: string;
  bareTable: string;
  grain: string;
  role: string;
  certified: boolean;
  description: string;
}

export interface OntologyCatalogAttribute {
  name: string;
  term_name: string;
  table: string;
  grain: string;
  certified: boolean;
  description: string;
  sql?: string;
}

export interface SemanticZoneInfo {
  id?: string;
  name: string;
  color: string;
  enabled: boolean;
  items_count?: number;
  schemas: string[];
  tables: string[];
}

export interface GovernanceStatus {
  source: "live_auto_ontology" | "verified_local_spec";
  zones: SemanticZoneInfo[];
  tags: string[];
  pii_rules_active: number;
  pii_sample_values_withheld: boolean;
  pii_columns_withheld: string[];
  execution_role: string;
  default_transaction_read_only: boolean;
}

export interface OntologyCatalog {
  source: "live_auto_ontology" | "verified_local_pack";
  ontology_sha256: string;
  terms: OntologyCatalogTerm[];
  sql_attributes: OntologyCatalogAttribute[];
  governance: GovernanceStatus;
}
