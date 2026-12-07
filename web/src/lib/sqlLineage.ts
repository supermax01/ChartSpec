import demoData from "@/data/demoPresets.json";
import type {
  ChartSpec,
  ClinicalDefinition,
  GovernanceStatus,
  JoinGraphEdge,
  JoinGraphNode,
  OntologyCatalog,
  OntologyCatalogAttribute,
  OntologyCatalogTerm,
  SemanticZoneInfo,
} from "./types";

const SQL_RESERVED_ALIAS_STOPWORDS = new Set([
  "on",
  "using",
  "where",
  "group",
  "order",
  "limit",
  "offset",
  "having",
  "window",
  "union",
  "intersect",
  "except",
  "inner",
  "left",
  "right",
  "full",
  "outer",
  "cross",
  "natural",
  "join",
  "lateral",
  "fetch",
  "for",
  "returning",
  "set",
  "values",
]);

const ID_COLUMN_RE =
  /^(stay_id|index_stay_id|subject_id|mimic_subject_id|hadm_id|mimic_hadm_id|mimic_stay_id|mimic_ed_stay_id|mimic_itemid|itemid|transfer_id|micro_specimen_id|microevent_id|labevent_id|pharmacy_id|poe_id|emar_id|caregiver_id|provider_id|fhir_id|obs_row_id|patient_fhir_id|encounter_fhir_id|part_of_encounter_fhir_id|seq_num|icd_version|.*_id)$/i;

export const CANONICAL_TERMS: OntologyCatalogTerm[] = [
  // mimiciv_hosp (9 certified)
  {
    name: "Patient",
    table: "mimiciv_hosp.patients",
    schema: "mimiciv_hosp",
    bareTable: "patients",
    grain: "1 row per subject_id",
    role: "Entity Grain",
    certified: true,
    description:
      "De-identified patient master table (100 patients). Join key is subject_id. Joining directly to admissions or icustays fans out 1:N (48 multi-admission patients; 26 multi-ICU-stay patients); anchor patient-level mortality on first ICU stay or distinct subject_id.",
  },
  {
    name: "Hospital Admission",
    table: "mimiciv_hosp.admissions",
    schema: "mimiciv_hosp",
    bareTable: "admissions",
    grain: "1 row per hadm_id",
    role: "Anchor",
    certified: true,
    description:
      "Inpatient hospital admissions (275 admissions across 100 patients). Join key is hadm_id. Carries hospital_expire_flag (1 = in-hospital death), admittime, dischtime, deathtime, and admission_type.",
  },
  {
    name: "ICD Diagnosis Event",
    table: "mimiciv_hosp.diagnoses_icd",
    schema: "mimiciv_hosp",
    bareTable: "diagnoses_icd",
    grain: "many rows per hadm_id (hadm_id + seq_num)",
    role: "Cohort",
    certified: true,
    description:
      "Coded ICD-9 and ICD-10 discharge diagnoses per admission. Always join to d_icd_diagnoses on BOTH (icd_code, icd_version) and aggregate or SELECT DISTINCT hadm_id before joining to icustays.",
  },
  {
    name: "ICD Diagnosis Dictionary",
    table: "mimiciv_hosp.d_icd_diagnoses",
    schema: "mimiciv_hosp",
    bareTable: "d_icd_diagnoses",
    grain: "1 row per (icd_code, icd_version)",
    role: "Dictionary",
    certified: true,
    description:
      "Reference dictionary mapping composite (icd_code, icd_version) to human-readable long_title across ICD-9 and ICD-10.",
  },
  {
    name: "Laboratory Event",
    table: "mimiciv_hosp.labevents",
    schema: "mimiciv_hosp",
    bareTable: "labevents",
    grain: "many rows per subject_id / hadm_id",
    role: "Measure",
    certified: true,
    description:
      "Hospital and outpatient lab results (107,727 rows). Join itemid to mimiciv_hosp.d_labitems (not d_items). Because outpatient baseline labs have NULL hadm_id, time-windowed ICU baselines (e.g., 7-day KDIGO creatinine) must join on subject_id + charttime bounds.",
  },
  {
    name: "Lab Item Dictionary",
    table: "mimiciv_hosp.d_labitems",
    schema: "mimiciv_hosp",
    bareTable: "d_labitems",
    grain: "1 row per itemid",
    role: "Dictionary",
    certified: true,
    description:
      "Lookup dictionary for labevents. Filter fluid = 'Blood' when distinguishing serum/blood analytes from urine or body-fluid tests.",
  },
  {
    name: "Microbiology Culture Event",
    table: "mimiciv_hosp.microbiologyevents",
    schema: "mimiciv_hosp",
    bareTable: "microbiologyevents",
    grain: "1 row per susceptibility test (many per isolate)",
    role: "Measure",
    certified: true,
    description:
      "Microbiology specimen cultures, isolated organisms (org_name), and antibiotic susceptibility rows (ab_name, interpretation). Deduplicate on (micro_specimen_id, isolate_num) when counting distinct organism isolates.",
  },
  {
    name: "Medication Prescription",
    table: "mimiciv_hosp.prescriptions",
    schema: "mimiciv_hosp",
    bareTable: "prescriptions",
    grain: "many rows per hadm_id",
    role: "Measure",
    certified: true,
    description:
      "Inpatient medication orders per admission (drug, starttime, stoptime, route, dose_val_rx, dose_unit_rx). Pre-aggregate by hadm_id before joining to icustays.",
  },
  {
    name: "Hospital Transfer",
    table: "mimiciv_hosp.transfers",
    schema: "mimiciv_hosp",
    bareTable: "transfers",
    grain: "1 row per transfer_id",
    role: "Bridge",
    certified: true,
    description:
      "Patient physical ward/bed movements across ED, inpatient wards, and ICUs (eventtype: ED, admit, transfer, discharge; careunit).",
  },

  // mimiciv_icu (6 certified)
  {
    name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    schema: "mimiciv_icu",
    bareTable: "icustays",
    grain: "1 row per stay_id",
    role: "Anchor",
    certified: true,
    description:
      "Core ICU stay episode table (140 stays across 100 patients; 26 patients and 9 admissions have >1 ICU stay). Pre-aggregate high-volume ICU child tables at stay_id grain before multi-table joins.",
  },
  {
    name: "ICU Charted Event",
    table: "mimiciv_icu.chartevents",
    schema: "mimiciv_icu",
    bareTable: "chartevents",
    grain: "many rows per stay_id",
    role: "Measure",
    certified: true,
    description:
      "High-frequency ICU bedside vitals, GCS scores, and weights (668,862 rows). Join itemid to mimiciv_icu.d_items (e.g., 220045 HR, 220277 SpO2, 226512 Admission Weight Kg).",
  },
  {
    name: "ICU Fluid & Medication Input",
    table: "mimiciv_icu.inputevents",
    schema: "mimiciv_icu",
    bareTable: "inputevents",
    grain: "many rows per stay_id (mixed units)",
    role: "Measure",
    certified: true,
    description:
      "ICU infusions, IV fluids, boluses, and vasopressors (20,404 rows). CRITICAL: amountuom mixes 9 units ('ml', 'mg', 'mcg', 'units', 'dose', 'grams', 'mEq', 'mEq.', 'mmol') — filter LOWER(amountuom) = 'ml' for fluid volume; Vasopressin (222315) rateuom is 'units/hour' vs 'mcg/kg/min' for catecholamines.",
  },
  {
    name: "ICU Fluid Output",
    table: "mimiciv_icu.outputevents",
    schema: "mimiciv_icu",
    bareTable: "outputevents",
    grain: "many rows per stay_id",
    role: "Measure",
    certified: true,
    description:
      "ICU fluid outputs including Foley/voided urine, drains, and ultrafiltration (9,362 rows). Filter to urinary itemids (and subtract GU irrigant 227488) for clinical urine output, and pre-aggregate by stay_id before joining inputevents.",
  },
  {
    name: "ICU Procedure Event",
    table: "mimiciv_icu.procedureevents",
    schema: "mimiciv_icu",
    bareTable: "procedureevents",
    grain: "timed intervals per stay_id",
    role: "Measure",
    certified: true,
    description:
      "Timed ICU procedures such as Invasive Ventilation (itemid 225792), Intubation (224385), and Non-invasive Ventilation (225794). Duration in hours is EXTRACT(EPOCH FROM (endtime - starttime)) / 3600.0.",
  },
  {
    name: "ICU Item Dictionary",
    table: "mimiciv_icu.d_items",
    schema: "mimiciv_icu",
    bareTable: "d_items",
    grain: "1 row per itemid",
    role: "Dictionary",
    certified: true,
    description:
      "Master dictionary for mimiciv_icu event tables (chartevents, inputevents, outputevents, procedureevents). Do not use for mimiciv_hosp.labevents.",
  },

  // fhir_r4 (7 certified)
  {
    name: "FHIR Patient",
    table: "fhir_r4.fhir_patient",
    schema: "fhir_r4",
    bareTable: "fhir_patient",
    grain: "1 row per fhir_id (1:1 subject_id)",
    role: "FHIR Source",
    certified: true,
    description:
      "Flattened FHIR R4 Patient resource (100 rows) carrying US Core race, ethnicity, birth_sex, and marital_status extensions; reconciles 1:1 with mimiciv_hosp.patients via mimic_subject_id.",
  },
  {
    name: "FHIR Hospital Encounter",
    table: "fhir_r4.fhir_encounter",
    schema: "fhir_r4",
    bareTable: "fhir_encounter",
    grain: "1 row per fhir_id (1:1 hadm_id)",
    role: "Cross-Schema Bridge",
    certified: true,
    description:
      "Flattened FHIR R4 hospital Encounter (275 rows) bridged 1:1 to mimiciv_hosp.admissions via mimic_hadm_id and parent of ED/ICU FHIR encounters via part_of_encounter_fhir_id.",
  },
  {
    name: "FHIR Emergency Department Encounter",
    table: "fhir_r4.fhir_encounter_ed",
    schema: "fhir_r4",
    bareTable: "fhir_encounter_ed",
    grain: "1 row per fhir_id (up to N per hadm_id)",
    role: "Bridge",
    certified: true,
    description:
      "Flattened FHIR R4 ED visit resource (222 visits) with admit_source and discharge_disposition; links to fhir_encounter via part_of_encounter_fhir_id (deduplicate multi-ED admissions per stay_id).",
  },
  {
    name: "FHIR ICU Encounter",
    table: "fhir_r4.fhir_encounter_icu",
    schema: "fhir_r4",
    bareTable: "fhir_encounter_icu",
    grain: "1 row per fhir_id (1:1 stay_id)",
    role: "Cross-Schema Bridge",
    certified: true,
    description:
      "Flattened FHIR R4 ICU Encounter (140 rows) reconciled 1:1 with mimiciv_icu.icustays via mimic_stay_id.",
  },
  {
    name: "FHIR ED Vital Signs Observation",
    table: "fhir_r4.fhir_observation_vitals_ed",
    schema: "fhir_r4",
    bareTable: "fhir_observation_vitals_ed",
    grain: "1 row per obs_row_id (LOINC)",
    role: "FHIR Source",
    certified: true,
    description:
      "Flattened FHIR R4 ED vital signs (7,560 LOINC observations: 8867-4 HR, 8480-6 SBP, 8462-4 DBP, 2708-6 SpO2, 9279-1 RR, 8310-5 Temp F). Filter value_num > 0 when computing ratios.",
  },
  {
    name: "FHIR Condition",
    table: "fhir_r4.fhir_condition",
    schema: "fhir_r4",
    bareTable: "fhir_condition",
    grain: "1 row per fhir_id",
    role: "FHIR Source",
    certified: true,
    description:
      "Flattened FHIR R4 Condition diagnoses across inpatient (MimicCondition) and ED (MimicConditionED) encounters.",
  },
  {
    name: "FHIR ICU Medication Administration",
    table: "fhir_r4.fhir_med_admin_icu",
    schema: "fhir_r4",
    bareTable: "fhir_med_admin_icu",
    grain: "1 row per fhir_id",
    role: "FHIR Source",
    certified: true,
    description:
      "Flattened FHIR R4 MedicationAdministration events (20,404 ICU infusions/boluses) linked to fhir_encounter_icu via encounter_fhir_id.",
  },
];

const AUXILIARY_TABLES: Record<
  string,
  { schema: string; grain: string; role: string; label: string }
> = {
  d_hcpcs: { schema: "mimiciv_hosp", grain: "1 row per code", role: "Dictionary", label: "HCPCS Dictionary" },
  d_icd_procedures: {
    schema: "mimiciv_hosp",
    grain: "1 row per (icd_code, icd_version)",
    role: "Dictionary",
    label: "ICD Procedure Dictionary",
  },
  provider: { schema: "mimiciv_hosp", grain: "1 row per provider_id", role: "Dictionary", label: "Provider" },
  drgcodes: { schema: "mimiciv_hosp", grain: "many rows per hadm_id", role: "Cohort", label: "DRG Code" },
  emar: { schema: "mimiciv_hosp", grain: "1 row per emar_id", role: "Measure", label: "eMAR Administration" },
  emar_detail: { schema: "mimiciv_hosp", grain: "many rows per emar_id", role: "Measure", label: "eMAR Detail" },
  hcpcsevents: { schema: "mimiciv_hosp", grain: "many rows per hadm_id", role: "Measure", label: "HCPCS Event" },
  omr: { schema: "mimiciv_hosp", grain: "many rows per subject_id", role: "Measure", label: "Outpatient Measurement" },
  pharmacy: { schema: "mimiciv_hosp", grain: "1 row per pharmacy_id", role: "Measure", label: "Pharmacy Dispense" },
  poe: { schema: "mimiciv_hosp", grain: "1 row per poe_id", role: "Measure", label: "Provider Order Entry" },
  poe_detail: { schema: "mimiciv_hosp", grain: "many rows per poe_id", role: "Measure", label: "POE Detail" },
  procedures_icd: {
    schema: "mimiciv_hosp",
    grain: "many rows per hadm_id",
    role: "Measure",
    label: "ICD Procedure Event",
  },
  services: { schema: "mimiciv_hosp", grain: "many rows per hadm_id", role: "Cohort", label: "Hospital Service" },
  caregiver: { schema: "mimiciv_icu", grain: "1 row per caregiver_id", role: "Dictionary", label: "ICU Caregiver" },
  datetimeevents: {
    schema: "mimiciv_icu",
    grain: "many rows per stay_id",
    role: "Measure",
    label: "ICU Datetime Event",
  },
  ingredientevents: {
    schema: "mimiciv_icu",
    grain: "many rows per stay_id",
    role: "Measure",
    label: "ICU Ingredient Event",
  },
};

export const CANONICAL_SQL_ATTRIBUTES: OntologyCatalogAttribute[] = [
  {
    name: "first_24h_net_fluid_balance_ml",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "First-24h ICU net fluid balance (mL): pre-aggregated mL intake (LOWER(amountuom) = 'ml') minus pre-aggregated mL output at stay_id grain to prevent M:N Cartesian fan-out.",
  },
  {
    name: "normalized_vasopressor_nee_mcg_kg_min",
    term_name: "ICU Fluid & Medication Input",
    table: "mimiciv_icu.inputevents",
    grain: "stay_id / vasopressor itemid",
    certified: true,
    description:
      "Norepinephrine-Equivalent (NEE) dose rate in mcg/kg/min converting Norepinephrine (x1.0), Epinephrine (x1.0), Phenylephrine (x0.1), Dopamine (x0.01), and Vasopressin units/hr ((rate / 60.0) * 2.5).",
  },
  {
    name: "kdigo_creatinine_aki_flag",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "KDIGO Stage >= 1 serum creatinine AKI flag (itemid 50912): >= 0.3 mg/dL rise within 48h rolling window or >= 1.5x over 7-day rolling baseline joined on subject_id.",
  },
  {
    name: "sepsis_icu_cohort_flag",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "ICD-coded Sepsis / Septic Shock cohort flags alongside IV antibiotic administration ('08-Antibiotics (IV)') and microbiology cultures at stay_id grain.",
  },
  {
    name: "patient_first_stay_28d_mortality",
    term_name: "Patient",
    table: "mimiciv_hosp.patients",
    grain: "1 row per subject_id",
    certified: true,
    description:
      "Patient-level 28-day mortality anchored strictly to each patient's index (first) ICU stay intime (DISTINCT ON subject_id ORDER BY intime ASC).",
  },
  {
    name: "first_24h_peak_lactate_mmol_l",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Peak Blood Lactate (mmol/L, labevents itemid = 50813, fluid = 'Blood') within the first 24 hours of ICU admission.",
  },
  {
    name: "icu_30d_readmission_flag",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Flags ICU stays admitted within 30 days of a prior ICU discharge for the same patient via LAG(outtime) OVER (PARTITION BY subject_id ORDER BY intime).",
  },
  {
    name: "ed_to_icu_triage_shock_index",
    term_name: "FHIR ED Vital Signs Observation",
    table: "fhir_r4.fhir_observation_vitals_ed",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Cross-schema ED-to-ICU Shock Index (LOINC Heart Rate '8867-4' / Systolic BP '8480-6', value_num > 0) bridged across fhir_encounter_ed -> fhir_encounter -> icustays at unique stay_id grain.",
  },
  {
    name: "ed_admitting_encounter_to_icu_bridge",
    term_name: "FHIR Emergency Department Encounter",
    table: "fhir_r4.fhir_encounter_ed",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Canonical 1:1 admitting ED-to-ICU encounter bridge deduplicating multi-ED hospital admissions via DISTINCT ON prioritizing discharge_disposition = 'ADMITTED'.",
  },
  {
    name: "invasive_ventilation_duration_hours",
    term_name: "ICU Procedure Event",
    table: "mimiciv_icu.procedureevents",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Total invasive mechanical ventilation duration in hours per ICU stay from procedureevents (itemid 225792, summing endtime - starttime).",
  },
  {
    name: "first_24h_weight_normalized_urine_output_ml_kg_hr",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "First-24h weight-normalized true urine output (mL/kg/hr) per ICU stay: sums canonical 12 MIT-LCP urine outputevents itemids (subtracting GU irrigant 227488) via LEFT JOIN + COALESCE(..., 0) so anuric stays are retained, divided by (Admission Weight Kg itemid 226512 * 24.0).",
  },
  {
    name: "first_24h_sofa_score_breakdown",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Full 6-organ first-24h SOFA score breakdown per ICU stay (140 unique stay_ids): Respiration (PaO2 50821 / FiO2 223835 with Pandharipande SpO2 <= 97% fallback + vent 225792/225794), Coagulation (Platelets 51265), Liver (Bilirubin 50885), Cardiovascular (MAP 1..300 mmHg + NEE vasopressors), CNS (GCS 220739+223900+223901), and Renal (Creatinine 50912 + MIT-LCP 24h urine output).",
  },
  {
    name: "sepsis3_suspected_infection_onset",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Seymour et al. (JAMA 2016) Sepsis-3 suspected infection onset per ICU stay (89/140 positive): pairs systemic IV/PO antimicrobials with microbiologyevents specimen collection within the [-24h, +72h] window.",
  },
  {
    name: "sepsis3_physiological_vs_icd_cohort",
    term_name: "ICU Stay",
    table: "mimiciv_icu.icustays",
    grain: "1 row per stay_id",
    certified: true,
    description:
      "Compares physiological Sepsis-3 criteria (suspected infection + first-24h 6-organ SOFA >= 2; 83 ICU stays) against administrative ICD-coded sepsis (26 ICU stays), isolating 59 under-coded Sepsis-3 stays missed by billing codes.",
  },
];

export const CANONICAL_SEMANTIC_ZONES: SemanticZoneInfo[] = [
  {
    name: "ICU Clinical Core",
    color: "#0ea5e9",
    enabled: true,
    items_count: 12,
    schemas: ["mimiciv_icu"],
    tables: [
      "mimiciv_hosp.patients",
      "mimiciv_hosp.labevents",
      "mimiciv_hosp.d_labitems",
      "mimiciv_hosp.microbiologyevents",
      "mimiciv_hosp.prescriptions",
      "mimiciv_hosp.emar",
      "mimiciv_hosp.emar_detail",
      "mimiciv_hosp.pharmacy",
      "mimiciv_hosp.poe",
      "mimiciv_hosp.poe_detail",
      "mimiciv_hosp.omr",
    ],
  },
  {
    name: "FHIR R4 Interoperability",
    color: "#8b5cf6",
    enabled: true,
    items_count: 1,
    schemas: ["fhir_r4"],
    tables: [],
  },
  {
    name: "Hospital Administrative & Billing",
    color: "#f97316",
    enabled: true,
    items_count: 11,
    schemas: [],
    tables: [
      "mimiciv_hosp.admissions",
      "mimiciv_hosp.diagnoses_icd",
      "mimiciv_hosp.d_icd_diagnoses",
      "mimiciv_hosp.drgcodes",
      "mimiciv_hosp.hcpcsevents",
      "mimiciv_hosp.d_hcpcs",
      "mimiciv_hosp.procedures_icd",
      "mimiciv_hosp.d_icd_procedures",
      "mimiciv_hosp.services",
      "mimiciv_hosp.transfers",
      "mimiciv_hosp.provider",
    ],
  },
];

export const CANONICAL_GOVERNANCE_STATUS: GovernanceStatus = {
  source: "verified_local_spec",
  zones: CANONICAL_SEMANTIC_ZONES,
  tags: ["PII", "PHI-Quasi-Identifier", "Clinician-Certified", "FHIR-Bridge"],
  pii_rules_active: 3,
  pii_sample_values_withheld: true,
  pii_columns_withheld: [
    "mimiciv_hosp.patients.dod",
    "mimiciv_hosp.admissions.deathtime",
    "fhir_r4.fhir_patient.birth_date",
  ],
  execution_role: "chartspec_readonly",
  default_transaction_read_only: true,
};

export function resolveZonesForNodes(
  nodes: JoinGraphNode[],
  governance: GovernanceStatus = CANONICAL_GOVERNANCE_STATUS,
): Set<string> {
  const touched = new Set<string>();
  for (const node of nodes) {
    const schemaLower = node.schema.toLowerCase();
    const fqLower = `${node.schema}.${node.table}`.toLowerCase();
    for (const zone of governance.zones) {
      const matchesSchema = zone.schemas.some((s) => s.toLowerCase() === schemaLower);
      const matchesTable = zone.tables.some((t) => t.toLowerCase() === fqLower);
      if (matchesSchema || matchesTable) {
        touched.add(zone.name);
      }
    }
  }
  return touched;
}

export const DEFAULT_ONTOLOGY_CATALOG: OntologyCatalog = {
  source: "verified_local_pack",
  ontology_sha256: String(demoData.ontology_sha256 || "verified-local-pack"),
  terms: CANONICAL_TERMS,
  sql_attributes: CANONICAL_SQL_ATTRIBUTES,
  governance: CANONICAL_GOVERNANCE_STATUS,
};

const UNIQUE_KEY_BY_TABLE: Record<string, Set<string>> = {
  "mimiciv_hosp.patients": new Set(["subject_id"]),
  "mimiciv_hosp.admissions": new Set(["hadm_id"]),
  "mimiciv_hosp.d_labitems": new Set(["itemid"]),
  "mimiciv_hosp.d_icd_diagnoses": new Set(["icd_code, icd_version", "icd_code"]),
  "mimiciv_hosp.d_icd_procedures": new Set(["icd_code, icd_version", "icd_code"]),
  "mimiciv_hosp.transfers": new Set(["transfer_id"]),
  "mimiciv_icu.icustays": new Set(["stay_id"]),
  "mimiciv_icu.d_items": new Set(["itemid"]),
  "fhir_r4.fhir_patient": new Set(["fhir_id", "mimic_subject_id"]),
  "fhir_r4.fhir_encounter": new Set(["fhir_id", "mimic_hadm_id"]),
  "fhir_r4.fhir_encounter_ed": new Set(["fhir_id"]),
  "fhir_r4.fhir_encounter_icu": new Set(["fhir_id", "mimic_stay_id"]),
  "fhir_r4.fhir_observation_vitals_ed": new Set(["obs_row_id"]),
  "fhir_r4.fhir_condition": new Set(["fhir_id"]),
  "fhir_r4.fhir_med_admin_icu": new Set(["fhir_id"]),
};

const CANONICAL_FK_FALLBACKS: Array<{
  fromTable: string;
  toTable: string;
  on: string;
  cardinality: string;
}> = [
  { fromTable: "mimiciv_icu.inputevents", toTable: "mimiciv_icu.icustays", on: "stay_id", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.outputevents", toTable: "mimiciv_icu.icustays", on: "stay_id", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.chartevents", toTable: "mimiciv_icu.icustays", on: "stay_id", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.procedureevents", toTable: "mimiciv_icu.icustays", on: "stay_id", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.inputevents", toTable: "mimiciv_icu.d_items", on: "itemid", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.outputevents", toTable: "mimiciv_icu.d_items", on: "itemid", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.chartevents", toTable: "mimiciv_icu.d_items", on: "itemid", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.procedureevents", toTable: "mimiciv_icu.d_items", on: "itemid", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.icustays", toTable: "mimiciv_hosp.admissions", on: "hadm_id", cardinality: "N:1" },
  { fromTable: "mimiciv_icu.icustays", toTable: "mimiciv_hosp.patients", on: "subject_id", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.admissions", toTable: "mimiciv_hosp.patients", on: "subject_id", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.diagnoses_icd", toTable: "mimiciv_hosp.d_icd_diagnoses", on: "icd_code, icd_version", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.diagnoses_icd", toTable: "mimiciv_hosp.admissions", on: "hadm_id", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.diagnoses_icd", toTable: "mimiciv_icu.icustays", on: "hadm_id", cardinality: "N:M" },
  { fromTable: "mimiciv_hosp.labevents", toTable: "mimiciv_hosp.d_labitems", on: "itemid", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.labevents", toTable: "mimiciv_icu.icustays", on: "subject_id / hadm_id", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.microbiologyevents", toTable: "mimiciv_hosp.admissions", on: "hadm_id", cardinality: "N:1" },
  { fromTable: "mimiciv_hosp.prescriptions", toTable: "mimiciv_hosp.admissions", on: "hadm_id", cardinality: "N:1" },
  { fromTable: "fhir_r4.fhir_patient", toTable: "mimiciv_hosp.patients", on: "mimic_subject_id = subject_id", cardinality: "1:1" },
  { fromTable: "fhir_r4.fhir_patient", toTable: "mimiciv_icu.icustays", on: "mimic_subject_id = subject_id", cardinality: "1:N" },
  { fromTable: "fhir_r4.fhir_encounter", toTable: "mimiciv_hosp.admissions", on: "mimic_hadm_id = hadm_id", cardinality: "1:1" },
  { fromTable: "fhir_r4.fhir_encounter", toTable: "mimiciv_icu.icustays", on: "mimic_hadm_id = hadm_id", cardinality: "1:N" },
  { fromTable: "fhir_r4.fhir_encounter_icu", toTable: "mimiciv_icu.icustays", on: "mimic_stay_id = stay_id", cardinality: "1:1" },
  { fromTable: "fhir_r4.fhir_encounter_ed", toTable: "fhir_r4.fhir_encounter", on: "part_of_encounter_fhir_id = fhir_id", cardinality: "N:1" },
  { fromTable: "fhir_r4.fhir_observation_vitals_ed", toTable: "fhir_r4.fhir_encounter_ed", on: "encounter_fhir_id = fhir_id", cardinality: "N:1" },
  { fromTable: "fhir_r4.fhir_condition", toTable: "fhir_r4.fhir_encounter_ed", on: "encounter_fhir_id = fhir_id", cardinality: "N:1" },
  { fromTable: "fhir_r4.fhir_condition", toTable: "fhir_r4.fhir_encounter", on: "encounter_fhir_id = fhir_id", cardinality: "N:1" },
  { fromTable: "fhir_r4.fhir_med_admin_icu", toTable: "fhir_r4.fhir_encounter_icu", on: "encounter_fhir_id = fhir_id", cardinality: "N:1" },
];

function stripCommentsAndStrings(sql: string): string {
  return sql
    .replace(/--[^\n]*/g, " ")
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/'(?:''|[^'])*'/g, "''");
}

function extractCteBodies(cleanSql: string): Map<string, string> {
  const ctes = new Map<string, string>();
  const trimmed = cleanSql.trimStart();
  if (!/^with\b/i.test(trimmed)) {
    return ctes;
  }

  let idx = trimmed.replace(/^with(?:\s+recursive)?\s+/i, "").length;
  idx = trimmed.length - idx;

  while (idx < trimmed.length) {
    while (idx < trimmed.length && /\s/.test(trimmed[idx])) idx++;
    const nameMatch = /^([a-zA-Z_][a-zA-Z0-9_]*)/.exec(trimmed.slice(idx));
    if (!nameMatch) break;
    const cteName = nameMatch[1].toLowerCase();
    idx += nameMatch[0].length;

    // Optional CTE column list: cte_name(col1, col2)
    while (idx < trimmed.length && /\s/.test(trimmed[idx])) idx++;
    if (trimmed[idx] === "(") {
      let colDepth = 0;
      while (idx < trimmed.length) {
        if (trimmed[idx] === "(") colDepth++;
        else if (trimmed[idx] === ")") {
          colDepth--;
          if (colDepth === 0) {
            idx++;
            break;
          }
        }
        idx++;
      }
    }

    const asMatch = /^\s*as\s*(?:(?:not\s+)?materialized\s*)?\(/i.exec(trimmed.slice(idx));
    if (!asMatch) break;
    idx += asMatch[0].length;

    const bodyStart = idx;
    let depth = 1;
    while (idx < trimmed.length && depth > 0) {
      if (trimmed[idx] === "(") depth++;
      else if (trimmed[idx] === ")") depth--;
      idx++;
    }
    const body = trimmed.slice(bodyStart, Math.max(bodyStart, idx - 1));
    ctes.set(cteName, body);

    while (idx < trimmed.length && /\s/.test(trimmed[idx])) idx++;
    if (trimmed[idx] === ",") {
      idx++;
      continue;
    }
    break;
  }

  return ctes;
}

function buildTableLookup(catalog: OntologyCatalog) {
  const byFq = new Map<string, OntologyCatalogTerm>();
  const byBare = new Map<string, OntologyCatalogTerm>();

  for (const t of catalog.terms) {
    byFq.set(t.table.toLowerCase(), t);
    byBare.set(t.bareTable.toLowerCase(), t);
  }
  for (const [bare, aux] of Object.entries(AUXILIARY_TABLES)) {
    const fq = `${aux.schema}.${bare}`;
    if (!byFq.has(fq)) {
      const term: OntologyCatalogTerm = {
        name: aux.label,
        table: fq,
        schema: aux.schema,
        bareTable: bare,
        grain: aux.grain,
        role: aux.role,
        certified: false,
        description: `Auxiliary MIMIC-IV table (${fq}) referenced directly in SQL.`,
      };
      byFq.set(fq, term);
      byBare.set(bare, term);
    }
  }
  return { byFq, byBare };
}

interface TableMention {
  fqTable: string;
  schema: string;
  bareTable: string;
  alias: string;
}

function resolvePhysicalTable(
  rawRef: string,
  cteNames: Set<string>,
  lookup: ReturnType<typeof buildTableLookup>,
): { fqTable: string; schema: string; bareTable: string } | null {
  const lower = rawRef.toLowerCase().replace(/"/g, "");
  if (lower.includes(".")) {
    const [schema, bare] = lower.split(".", 2);
    const known = lookup.byFq.get(`${schema}.${bare}`);
    if (known) {
      return { fqTable: known.table, schema: known.schema, bareTable: known.bareTable };
    }
    if (schema === "mimiciv_hosp" || schema === "mimiciv_icu" || schema === "fhir_r4") {
      return { fqTable: `${schema}.${bare}`, schema, bareTable: bare };
    }
    return null;
  }
  if (cteNames.has(lower)) {
    return null;
  }
  const known = lookup.byBare.get(lower);
  if (known) {
    return { fqTable: known.table, schema: known.schema, bareTable: known.bareTable };
  }
  return null;
}

function scanTableMentions(
  sqlSegment: string,
  cteNames: Set<string>,
  lookup: ReturnType<typeof buildTableLookup>,
): {
  physicalMentions: TableMention[];
  aliasToFq: Map<string, string>;
  cteAliasToCte: Map<string, string>;
} {
  const physicalMentions: TableMention[] = [];
  const aliasToFq = new Map<string, string>();
  const cteAliasToCte = new Map<string, string>();

  const refRegex =
    /\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)(?:\s+(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?/gi;
  let match: RegExpExecArray | null;
  while ((match = refRegex.exec(sqlSegment)) !== null) {
    const rawTable = match[1];
    const candidateAlias = match[2]?.toLowerCase();
    const validAlias =
      candidateAlias && !SQL_RESERVED_ALIAS_STOPWORDS.has(candidateAlias)
        ? candidateAlias
        : undefined;

    const lowerRef = rawTable.toLowerCase();
    if (!lowerRef.includes(".") && cteNames.has(lowerRef)) {
      cteAliasToCte.set(lowerRef, lowerRef);
      if (validAlias) {
        cteAliasToCte.set(validAlias, lowerRef);
      }
      continue;
    }

    const resolved = resolvePhysicalTable(rawTable, cteNames, lookup);
    if (!resolved) continue;

    const alias = validAlias || resolved.bareTable;
    physicalMentions.push({ ...resolved, alias });
    aliasToFq.set(alias.toLowerCase(), resolved.fqTable);
    aliasToFq.set(resolved.bareTable.toLowerCase(), resolved.fqTable);
    aliasToFq.set(resolved.fqTable.toLowerCase(), resolved.fqTable);
  }

  return { physicalMentions, aliasToFq, cteAliasToCte };
}

function inferCardinality(fromFq: string, toFq: string, joinColSummary: string): string {
  const canonical = CANONICAL_FK_FALLBACKS.find(
    (fk) =>
      (fk.fromTable === fromFq && fk.toTable === toFq) ||
      (fk.fromTable === toFq && fk.toTable === fromFq),
  );
  if (canonical) {
    if (canonical.fromTable === fromFq) return canonical.cardinality;
    if (canonical.cardinality === "N:1") return "1:N";
    if (canonical.cardinality === "1:N") return "N:1";
    return canonical.cardinality;
  }

  const cols = joinColSummary
    .toLowerCase()
    .split(/[=,]/)
    .map((s) => s.trim())
    .filter(Boolean);
  const fromUnique = UNIQUE_KEY_BY_TABLE[fromFq];
  const toUnique = UNIQUE_KEY_BY_TABLE[toFq];
  const isFromUq = Boolean(fromUnique && cols.some((c) => fromUnique.has(c)));
  const isToUq = Boolean(toUnique && cols.some((c) => toUnique.has(c)));
  if (isFromUq && isToUq) return "1:1";
  if (!isFromUq && isToUq) return "N:1";
  if (isFromUq && !isToUq) return "1:N";
  return "N:1";
}

function detectMatchingSqlAttributes(
  rawSql: string,
  referencedTables: Set<string>,
  catalog: OntologyCatalog,
  stepThoughts: string[] = [],
): OntologyCatalogAttribute[] {
  const lower = rawSql.toLowerCase();
  const thoughtsLower = stepThoughts.join(" ").toLowerCase();
  const matched = new Map<string, OntologyCatalogAttribute>();

  const byName = new Map(catalog.sql_attributes.map((a) => [a.name.toLowerCase(), a]));
  const addIfPresent = (name: string) => {
    const attr = byName.get(name.toLowerCase());
    if (attr) matched.set(attr.name, attr);
  };

  // Explicit mention in SQL or retrieval trace
  for (const attr of catalog.sql_attributes) {
    if (
      lower.includes(attr.name.toLowerCase()) ||
      thoughtsLower.includes(attr.name.toLowerCase())
    ) {
      matched.set(attr.name, attr);
    }
  }

  // Structural clinical signatures
  if (
    referencedTables.has("mimiciv_icu.inputevents") &&
    referencedTables.has("mimiciv_icu.outputevents") &&
    lower.includes("24 hour")
  ) {
    addIfPresent("first_24h_net_fluid_balance_ml");
  }
  if (
    referencedTables.has("mimiciv_icu.inputevents") &&
    (lower.includes("222315") || lower.includes("vasopressin")) &&
    (lower.includes("/ 60") || lower.includes("/60") || lower.includes("2.5"))
  ) {
    addIfPresent("normalized_vasopressor_nee_mcg_kg_min");
  }
  if (
    referencedTables.has("mimiciv_hosp.labevents") &&
    (lower.includes("50912") || lower.includes("creatinine")) &&
    (lower.includes("48 hour") || lower.includes("7 day") || lower.includes("0.3") || lower.includes("1.5"))
  ) {
    addIfPresent("kdigo_creatinine_aki_flag");
  }
  if (
    referencedTables.has("mimiciv_hosp.diagnoses_icd") &&
    lower.includes("sepsis")
  ) {
    addIfPresent("sepsis_icu_cohort_flag");
  }
  if (
    referencedTables.has("mimiciv_hosp.patients") &&
    referencedTables.has("mimiciv_icu.icustays") &&
    lower.includes("dod") &&
    lower.includes("28 day")
  ) {
    addIfPresent("patient_first_stay_28d_mortality");
  }
  if (
    referencedTables.has("mimiciv_hosp.labevents") &&
    (lower.includes("50813") || lower.includes("lactate")) &&
    lower.includes("24 hour")
  ) {
    addIfPresent("first_24h_peak_lactate_mmol_l");
  }
  if (
    referencedTables.has("mimiciv_icu.icustays") &&
    lower.includes("lag(") &&
    lower.includes("30 day")
  ) {
    addIfPresent("icu_30d_readmission_flag");
  }
  if (
    referencedTables.has("fhir_r4.fhir_observation_vitals_ed") &&
    lower.includes("8867-4") &&
    lower.includes("8480-6")
  ) {
    addIfPresent("ed_to_icu_triage_shock_index");
  }
  if (
    referencedTables.has("fhir_r4.fhir_encounter_ed") &&
    referencedTables.has("fhir_r4.fhir_encounter") &&
    (lower.includes("admitted") || lower.includes("distinct on"))
  ) {
    addIfPresent("ed_admitting_encounter_to_icu_bridge");
  }
  if (
    referencedTables.has("mimiciv_icu.procedureevents") &&
    (lower.includes("225792") || lower.includes("invasive ventilation")) &&
    (lower.includes("3600") || lower.includes("endtime"))
  ) {
    addIfPresent("invasive_ventilation_duration_hours");
  }
  if (
    referencedTables.has("mimiciv_icu.outputevents") &&
    referencedTables.has("mimiciv_icu.chartevents") &&
    (lower.includes("226512") || lower.includes("admission weight")) &&
    lower.includes("24")
  ) {
    addIfPresent("first_24h_weight_normalized_urine_output_ml_kg_hr");
  }
  if (
    referencedTables.has("mimiciv_icu.chartevents") &&
    referencedTables.has("mimiciv_hosp.labevents") &&
    lower.includes("223835") &&
    lower.includes("51265") &&
    lower.includes("50885")
  ) {
    addIfPresent("first_24h_sofa_score_breakdown");
  }
  if (
    referencedTables.has("mimiciv_hosp.microbiologyevents") &&
    (referencedTables.has("mimiciv_icu.inputevents") ||
      referencedTables.has("mimiciv_hosp.prescriptions")) &&
    lower.includes("72 hour") &&
    lower.includes("24 hour")
  ) {
    addIfPresent("sepsis3_suspected_infection_onset");
  }
  if (
    referencedTables.has("mimiciv_hosp.diagnoses_icd") &&
    (lower.includes("sofa") || lower.includes("223835")) &&
    (lower.includes("sepsis3") || lower.includes("undercoded") || lower.includes(">= 2"))
  ) {
    addIfPresent("sepsis3_physiological_vs_icd_cohort");
  }

  return Array.from(matched.values());
}

function detectActiveGuardrails(
  rawSql: string,
  referencedTables: Set<string>,
  cteCount: number,
): string | null {
  const lower = rawSql.toLowerCase();
  const guards: string[] = [];

  if (
    referencedTables.has("mimiciv_icu.inputevents") &&
    /lower\s*\(\s*(?:[a-z0-9_]+\.)?amountuom\s*\)\s*=\s*'ml'/i.test(rawSql)
  ) {
    guards.push("filters inputevents to LOWER(amountuom) = 'ml' (excluding mg/mcg/units medication rows)");
  }
  if (
    referencedTables.has("mimiciv_icu.inputevents") &&
    lower.includes("222315") &&
    (lower.includes("/ 60") || lower.includes("/60"))
  ) {
    guards.push("converts Vasopressin (units/hour) to mcg/kg/min NEE");
  }
  if (
    referencedTables.has("mimiciv_icu.outputevents") &&
    lower.includes("227488")
  ) {
    guards.push("isolates urinary outputevents itemids and subtracts GU irrigant (227488)");
  }
  if (
    referencedTables.has("mimiciv_hosp.microbiologyevents") &&
    lower.includes("micro_specimen_id") &&
    lower.includes("distinct")
  ) {
    guards.push("deduplicates microbiologyevents isolates on (micro_specimen_id, isolate_num)");
  }
  if (
    referencedTables.has("mimiciv_hosp.diagnoses_icd") &&
    referencedTables.has("mimiciv_hosp.d_icd_diagnoses") &&
    lower.includes("icd_version")
  ) {
    guards.push("joins ICD dictionary on composite (icd_code, icd_version)");
  }
  if (
    referencedTables.has("mimiciv_hosp.d_labitems") &&
    /fluid\s*=\s*'blood'/i.test(rawSql)
  ) {
    guards.push("filters d_labitems to fluid = 'Blood'");
  }
  if (
    referencedTables.has("mimiciv_hosp.labevents") &&
    lower.includes("range between interval")
  ) {
    guards.push("evaluates KDIGO 48h/7d rolling creatinine baseline windows over subject_id");
  }
  if (
    referencedTables.has("fhir_r4.fhir_encounter_ed") &&
    referencedTables.has("fhir_r4.fhir_encounter") &&
    referencedTables.has("mimiciv_icu.icustays")
  ) {
    guards.push("bridges FHIR R4 ED encounters through fhir_encounter to MIMIC-IV icustays");
  }
  if (cteCount >= 2 && (lower.includes("group by") || lower.includes("distinct"))) {
    guards.push(`pre-aggregates across ${cteCount} CTEs to prevent M:N join fan-out`);
  }

  if (guards.length === 0) return null;
  const joined = guards.join("; ");
  return joined.charAt(0).toUpperCase() + joined.slice(1) + ".";
}

export interface SqlLineageAnalysis {
  join_graph: {
    nodes: JoinGraphNode[];
    edges: JoinGraphEdge[];
  };
  definitions_used: ClinicalDefinition[];
  silent_trap_avoided: string | null;
}

export function analyzeSqlLineage(
  sqlCode: string,
  catalog: OntologyCatalog = DEFAULT_ONTOLOGY_CATALOG,
  stepThoughts: string[] = [],
): SqlLineageAnalysis {
  if (!sqlCode || !sqlCode.trim()) {
    return {
      join_graph: { nodes: [], edges: [] },
      definitions_used: [],
      silent_trap_avoided: null,
    };
  }

  const lookup = buildTableLookup(catalog);
  const cleanSql = stripCommentsAndStrings(sqlCode);
  const cteBodies = extractCteBodies(cleanSql);
  const cteNames = new Set(cteBodies.keys());

  // Map each CTE to its primary physical table (preferring non-dictionary fact/anchor table)
  const ctePrimaryTable = new Map<string, string>();
  const cteHasPreAgg = new Map<string, boolean>();
  for (const [cteName, body] of cteBodies.entries()) {
    const { physicalMentions } = scanTableMentions(body, cteNames, lookup);
    if (physicalMentions.length > 0) {
      const nonDict = physicalMentions.find(
        (m) => !m.bareTable.startsWith("d_") && m.bareTable !== "icustays",
      );
      const chosen = nonDict ?? physicalMentions[0];
      ctePrimaryTable.set(cteName, chosen.fqTable);
    }
    cteHasPreAgg.set(cteName, /\b(?:group\s+by|distinct)\b/i.test(body));
  }

  // Second pass in case a CTE references an earlier CTE
  for (const [cteName, body] of cteBodies.entries()) {
    if (!ctePrimaryTable.has(cteName)) {
      const { cteAliasToCte } = scanTableMentions(body, cteNames, lookup);
      for (const targetCte of cteAliasToCte.values()) {
        const mapped = ctePrimaryTable.get(targetCte);
        if (mapped) {
          ctePrimaryTable.set(cteName, mapped);
          break;
        }
      }
    }
  }

  const allPhysicalFqs: string[] = [];
  const seenFq = new Set<string>();
  const preAggTables = new Set<string>();

  const recordTable = (fq: string) => {
    if (!seenFq.has(fq)) {
      seenFq.add(fq);
      allPhysicalFqs.push(fq);
    }
  };

  for (const [cteName, fq] of ctePrimaryTable.entries()) {
    if (cteHasPreAgg.get(cteName)) {
      preAggTables.add(fq);
    }
  }

  const fullScan = scanTableMentions(cleanSql, cteNames, lookup);
  for (const m of fullScan.physicalMentions) {
    recordTable(m.fqTable);
  }

  // Extract explicit JOIN edges per scope (each CTE body + outer main query)
  const scopes: string[] = [...cteBodies.values()];
  // Strip leading WITH (...) block to isolate outer SELECT scope as well
  let outerSql = cleanSql;
  if (cteBodies.size > 0) {
    const lastBody = Array.from(cteBodies.values())[cteBodies.size - 1];
    const endIdx = cleanSql.lastIndexOf(lastBody);
    if (endIdx >= 0) {
      outerSql = cleanSql.slice(endIdx + lastBody.length + 1);
    }
  }
  scopes.push(outerSql);

  const edgeByPair = new Map<string, { fromFq: string; toFq: string; on: string }>();

  const addCandidateEdge = (leftFq: string, rightFq: string, onExpr: string) => {
    if (!leftFq || !rightFq || leftFq === rightFq) return;
    recordTable(leftFq);
    recordTable(rightFq);

    const pairKey = [leftFq, rightFq].sort().join("::");
    if (edgeByPair.has(pairKey)) return;

    // Orient edge from child/detail -> parent/anchor where natural
    const canonical = CANONICAL_FK_FALLBACKS.find(
      (fk) =>
        (fk.fromTable === leftFq && fk.toTable === rightFq) ||
        (fk.fromTable === rightFq && fk.toTable === leftFq),
    );
    if (canonical) {
      edgeByPair.set(pairKey, {
        fromFq: canonical.fromTable,
        toFq: canonical.toTable,
        on: onExpr || canonical.on,
      });
    } else {
      edgeByPair.set(pairKey, { fromFq: rightFq, toFq: leftFq, on: onExpr });
    }
  };

  for (const scope of scopes) {
    const { physicalMentions, aliasToFq, cteAliasToCte } = scanTableMentions(
      scope,
      cteNames,
      lookup,
    );
    const resolveTokenToFq = (tok: string): string | null => {
      const lower = tok.toLowerCase();
      if (aliasToFq.has(lower)) return aliasToFq.get(lower)!;
      if (cteAliasToCte.has(lower)) {
        return ctePrimaryTable.get(cteAliasToCte.get(lower)!) ?? null;
      }
      if (ctePrimaryTable.has(lower)) return ctePrimaryTable.get(lower)!;
      const direct = resolvePhysicalTable(lower, cteNames, lookup);
      return direct?.fqTable ?? null;
    };

    const defaultAnchorFq =
      physicalMentions[0]?.fqTable ??
      (cteAliasToCte.size > 0
        ? ctePrimaryTable.get(Array.from(cteAliasToCte.values())[0]) ?? null
        : null);

    // Match JOIN <target> [alias] ON <cond> | USING (<cols>)
    const joinClauseRegex =
      /\bjoin\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)(?:\s+(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?\s+(?:on\s+([\s\S]*?)(?=\b(?:left|right|inner|full|cross|natural)?\s*join\b|\bwhere\b|\bgroup\s+by\b|\border\s+by\b|\bhaving\b|\blimit\b|\bunion\b|$)|using\s*\(([^)]+)\))/gi;

    let jm: RegExpExecArray | null;
    while ((jm = joinClauseRegex.exec(scope)) !== null) {
      const targetRef = jm[1];
      const maybeAlias = jm[2]?.toLowerCase();
      const onClause = jm[3]?.trim();
      const usingCols = jm[4]?.trim();

      const validAlias =
        maybeAlias && !SQL_RESERVED_ALIAS_STOPWORDS.has(maybeAlias) ? maybeAlias : undefined;
      const joinedFq =
        (validAlias ? resolveTokenToFq(validAlias) : null) ?? resolveTokenToFq(targetRef);
      if (!joinedFq) continue;

      if (usingCols) {
        const cleanCols = usingCols
          .split(",")
          .map((c) => c.trim())
          .join(", ");
        if (defaultAnchorFq) {
          addCandidateEdge(defaultAnchorFq, joinedFq, cleanCols);
        }
        continue;
      }

      if (onClause) {
        const eqRegex =
          /\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)/g;
        let em: RegExpExecArray | null;
        const matchedPairs = new Map<string, string[]>();
        while ((em = eqRegex.exec(onClause)) !== null) {
          const fq1 = resolveTokenToFq(em[1]);
          const col1 = em[2].toLowerCase();
          const fq2 = resolveTokenToFq(em[3]);
          const col2 = em[4].toLowerCase();
          if (fq1 && fq2 && fq1 !== fq2) {
            const pKey = `${fq1}->${fq2}`;
            const label = col1 === col2 ? col1 : `${col1} = ${col2}`;
            const list = matchedPairs.get(pKey) ?? [];
            if (!list.includes(label)) list.push(label);
            matchedPairs.set(pKey, list);
          }
        }
        if (matchedPairs.size > 0) {
          for (const [pKey, labels] of matchedPairs.entries()) {
            const [fq1, fq2] = pKey.split("->");
            addCandidateEdge(fq1, fq2, labels.join(", "));
          }
        } else if (defaultAnchorFq && defaultAnchorFq !== joinedFq) {
          addCandidateEdge(defaultAnchorFq, joinedFq, "join condition");
        }
      }
    }
  }

  // Fallback for correlated subqueries / implicit WHERE joins when multiple tables have 0 edges
  if (allPhysicalFqs.length >= 2 && edgeByPair.size === 0) {
    for (const fk of CANONICAL_FK_FALLBACKS) {
      if (seenFq.has(fk.fromTable) && seenFq.has(fk.toTable)) {
        addCandidateEdge(fk.fromTable, fk.toTable, fk.on);
      }
    }
  }

  // Build nodes & edges
  const nodes: JoinGraphNode[] = allPhysicalFqs.map((fq, idx) => {
    const term =
      lookup.byFq.get(fq) ??
      ({
        name: fq,
        table: fq,
        schema: fq.split(".")[0] || "public",
        bareTable: fq.split(".")[1] || fq,
        grain: "table rows",
        role: idx === 0 ? "Anchor" : "Measure",
        certified: false,
        description: "",
      } satisfies OntologyCatalogTerm);

    const shortGrain = preAggTables.has(fq)
      ? `Pre-agg (${term.grain.replace(/^many rows per\s+/i, "")})`
      : term.grain.replace(/\s*\([^)]*\)\s*$/, "");

    return {
      id: term.bareTable,
      schema: term.schema,
      table: term.bareTable,
      grain: shortGrain,
      role: term.role,
    };
  });

  const nodeByFq = new Map<string, JoinGraphNode>();
  allPhysicalFqs.forEach((fq, i) => nodeByFq.set(fq, nodes[i]));

  const edges: JoinGraphEdge[] = [];
  for (const { fromFq, toFq, on } of edgeByPair.values()) {
    const srcNode = nodeByFq.get(fromFq);
    const tgtNode = nodeByFq.get(toFq);
    if (!srcNode || !tgtNode) continue;
    edges.push({
      from: srcNode.id,
      to: tgtNode.id,
      on,
      cardinality: inferCardinality(fromFq, toFq, on),
      crossSchema: srcNode.schema !== tgtNode.schema,
    });
  }

  // Assemble fresh definitions_used (SQL Attributes + Terms actually referenced)
  const definitions_used: ClinicalDefinition[] = [];
  const matchedAttrs = detectMatchingSqlAttributes(
    sqlCode,
    seenFq,
    catalog,
    stepThoughts,
  );
  for (const attr of matchedAttrs) {
    definitions_used.push({
      kind: "SQL Attribute",
      name: attr.name,
      table: attr.table,
      grain: attr.grain || "stay_id / certified expression",
      certified: attr.certified,
      description: attr.description,
    });
  }

  for (const fq of allPhysicalFqs) {
    const term = lookup.byFq.get(fq);
    if (!term) continue;
    definitions_used.push({
      kind: "Term",
      name: term.name,
      table: term.table,
      grain: term.grain,
      certified: term.certified,
      description: term.description,
    });
  }

  const silent_trap_avoided = detectActiveGuardrails(sqlCode, seenFq, cteBodies.size);

  return {
    join_graph: { nodes, edges },
    definitions_used,
    silent_trap_avoided,
  };
}

export function isIdentifierColumn(colName: string): boolean {
  return ID_COLUMN_RE.test(colName.trim());
}

function isNumericValue(val: unknown): boolean {
  if (typeof val === "number") return Number.isFinite(val);
  if (typeof val === "string" && val.trim() !== "") {
    return Number.isFinite(Number(val));
  }
  return false;
}

function inferUnitFromColumnOrQuestion(yKey: string, question: string): string {
  const col = yKey.toLowerCase();
  const q = question.toLowerCase();
  if (col.endsWith("_pct") || col.includes("percent")) return "%";
  if (col.endsWith("_ml_kg_hr") || q.includes("ml/kg/hr")) return "mL/kg/hr";
  if (col.includes("nee") || col.endsWith("mcg_kg_min") || q.includes("mcg/kg/min"))
    return "mcg/kg/min";
  if (col.endsWith("_ml") || col.includes("fluid")) return "mL";
  if (col.endsWith("_days") || col.includes("los")) return "days";
  if (col.endsWith("_hours") || col.endsWith("_hr")) return "hours";
  if (col.includes("lactate")) return "mmol/L";
  if (col.includes("creatinine")) return "mg/dL";
  if (col.endsWith("_mg")) return "mg";
  if (col.endsWith("_meq")) return "mEq";
  if (col.includes("shock_index")) return "HR/SBP";
  return "";
}

export function detectOutcomeColumn(
  columns: string[],
  rows: Record<string, unknown>[],
  xKey: string,
  yKey: string,
): string | undefined {
  if (rows.length === 0) return undefined;
  for (const col of columns) {
    if (col === xKey || col === yKey) continue;
    const nonNull = rows.map((r) => r[col]).filter((v) => v !== null && v !== undefined);
    if (nonNull.length === 0) continue;
    const allBool = nonNull.every((v) => typeof v === "boolean");
    if (allBool) return col;
    if (
      /(died|mortality|expire|aki|oliguria|shock|hypotens|readmission)/i.test(col) &&
      nonNull.every((v) => v === 0 || v === 1 || v === "0" || v === "1")
    ) {
      return col;
    }
  }
  return undefined;
}

export function selectLiveChartSpec(
  columns: string[],
  rows: Record<string, unknown>[],
  question: string,
): ChartSpec {
  if (columns.length === 0) {
    return { title: question, xKey: "result", yKey: "result", unit: "" };
  }

  const firstVal = (col: string) =>
    rows.map((r) => r[col]).find((v) => v !== null && v !== undefined);

  // Prefer identifier or categorical/string/boolean column for X-axis
  const xKey =
    columns.find((c) => {
      if (isIdentifierColumn(c)) return true;
      const v = firstVal(c);
      return typeof v === "string" && !isNumericValue(v);
    }) ??
    columns.find((c) => typeof firstVal(c) === "boolean") ??
    columns[0];

  // Exclude identifier columns & xKey when choosing numeric metric Y-axis
  const yKey =
    columns.find((c) => {
      if (c === xKey || isIdentifierColumn(c)) return false;
      const v = firstVal(c);
      return typeof v !== "boolean" && isNumericValue(v);
    }) ??
    columns.find((c) => {
      if (isIdentifierColumn(c)) return false;
      const v = firstVal(c);
      return typeof v !== "boolean" && isNumericValue(v);
    }) ??
    columns[Math.min(1, columns.length - 1)];

  const outcomeKey = detectOutcomeColumn(columns, rows, xKey, yKey);
  const unit = inferUnitFromColumnOrQuestion(yKey, question);

  return {
    title: question,
    xKey,
    yKey,
    unit,
    outcomeKey,
  };
}

export function findSqlLineMatchesForTable(sqlCode: string, node: JoinGraphNode): Set<number> {
  const matchedLines = new Set<number>();
  if (!sqlCode) return matchedLines;

  const bare = node.table.toLowerCase();
  const fq = `${node.schema}.${node.table}`.toLowerCase();

  // Discover aliases bound to this table across the query
  const aliases = new Set<string>([bare]);
  const aliasRegex = new RegExp(
    `\\b(?:from|join)\\s+(?:${node.schema}\\.)?${node.table}(?:\\s+(?:as\\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?\\b`,
    "gi",
  );
  let m: RegExpExecArray | null;
  while ((m = aliasRegex.exec(sqlCode)) !== null) {
    const candidate = m[1]?.toLowerCase();
    if (candidate && !SQL_RESERVED_ALIAS_STOPWORDS.has(candidate)) {
      aliases.add(candidate);
    }
  }

  const lines = sqlCode.split("\n");
  lines.forEach((line, idx) => {
    const lower = line.toLowerCase();
    if (lower.includes(fq) || new RegExp(`\\b${bare}\\b`, "i").test(line)) {
      matchedLines.add(idx);
      return;
    }
    for (const alias of aliases) {
      if (new RegExp(`\\b${alias}\\.[a-zA-Z_]`, "i").test(line)) {
        matchedLines.add(idx);
        return;
      }
    }
  });

  return matchedLines;
}
