"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Droplets,
  FileJson2,
  FlaskConical,
  HeartPulse,
  Lock,
  Pill,
  Search,
  ShieldCheck,
  Stethoscope,
  UserRound,
} from "lucide-react";

export type EhrTabId =
  | "overview"
  | "vitals"
  | "labs"
  | "meds"
  | "fluids"
  | "sepsis"
  | "fhir";

export interface EhrPhiPolicy {
  db_role: string;
  redaction_marker: string;
  withheld_fields: string[];
  banner_text: string;
}

export interface EhrCohortSummary {
  patient_count: number;
  admission_count: number;
  hospital_expire_admission_count: number;
  icu_stay_count: number;
  sepsis3_stay_count: number;
  sepsis3_patient_count: number;
  icd_sepsis_stay_count: number;
  kdigo_aki_stay_count: number;
  kdigo_aki_patient_count: number;
  vasopressor_stay_count: number;
  iv_antibiotic_patient_count: number;
  fhir_ed_encounter_count: number;
  fhir_icu_encounter_count: number;
  fhir_condition_count: number;
  fhir_med_admin_count: number;
}

export interface EhrPatientFlags {
  any_sepsis3: boolean;
  any_icd_sepsis: boolean;
  any_kdigo_aki: boolean;
  has_vasopressor: boolean;
  has_iv_antibiotics: boolean;
  hospital_expire_any: boolean;
  max_sofa_24h: number;
}

export interface EhrPatientIndexItem {
  subject_id: number;
  gender: string;
  anchor_age: number;
  dod: string;
  birth_date: string;
  flags: EhrPatientFlags;
  admission_count: number;
  icu_stay_count: number;
  hadm_ids: number[];
  stay_ids: number[];
  careunits: string[];
  primary_diagnoses: string[];
  fhir_patient_id: string;
}

export interface EhrDiagnosis {
  seq_num: number;
  icd_code: string;
  icd_version: number;
  long_title: string;
}

export interface EhrAdmission {
  hadm_id: number;
  admission_type: string;
  hospital_expire_flag: number;
  deathtime: string;
  diagnoses_count: number;
  diagnoses: EhrDiagnosis[];
}

export interface EhrIcuStay {
  stay_id: number;
  hadm_id: number;
  first_careunit: string;
  last_careunit: string;
  los: number;
  invasive_vent_hours: number;
}

export interface EhrIcuStayVitals {
  stay_id: number;
  arterial_map_min: number | null;
  arterial_map_max: number | null;
  arterial_map_mean: number | null;
  map_any_min: number | null;
  map_any_max: number | null;
  hr_min: number | null;
  hr_max: number | null;
  hr_mean: number | null;
  fio2_min: number | null;
  fio2_max: number | null;
  spo2_min: number | null;
  spo2_max: number | null;
}

export interface EhrEdTriageVitals {
  encounter_fhir_id: string;
  hadm_id: number | null;
  admit_source: string;
  discharge_disposition: string;
  sbp_mean: number | null;
  dbp_mean: number | null;
  hr_mean: number | null;
  spo2_mean: number | null;
  temp_f_mean: number | null;
  rr_mean: number | null;
  shock_index: number | null;
}

export interface EhrStayLabs {
  stay_id: number;
  creatinine_baseline_7d: number | null;
  creatinine_peak: number | null;
  kdigo_aki_flag: boolean;
  lactate_peak: number | null;
  platelets_min: number | null;
  bilirubin_max: number | null;
  pao2_min: number | null;
}

export interface EhrVasopressor {
  stay_id: number;
  itemid: number;
  agent: string;
  raw_rate_unit: string;
  raw_mean_rate: number | null;
  raw_max_rate: number | null;
  mean_nee_mcg_kg_min: number | null;
  max_nee_mcg_kg_min: number | null;
  event_count: number;
}

export interface EhrStayFluids {
  stay_id: number;
  intake_24h_ml: number;
  output_24h_ml: number;
  net_fluid_24h_ml: number;
  urine_output_24h_ml: number;
  gu_irrigant_24h_ml: number;
}

export interface EhrStaySepsis {
  stay_id: number;
  sofa_24h_total: number;
  resp: number;
  coag: number;
  liver: number;
  cardio: number;
  cns: number;
  renal: number;
  suspected_infection: boolean;
  icd_sepsis_flag: boolean;
  sepsis3_flag: boolean;
  concordance_category: string;
}

export interface EhrPatientChart {
  subject_id: number;
  gender: string;
  anchor_age: number;
  dod: string;
  birth_date: string;
  flags: EhrPatientFlags;
  admissions: EhrAdmission[];
  icu_stays: EhrIcuStay[];
  vitals: {
    summary: {
      arterial_map_min: number | null;
      arterial_map_max: number | null;
      hr_min: number | null;
      hr_max: number | null;
      fio2_min: number | null;
      fio2_max: number | null;
      max_ed_shock_index: number | null;
    };
    icu_stays: EhrIcuStayVitals[];
    ed_triage: EhrEdTriageVitals[];
  };
  labs: {
    summary: {
      creatinine_baseline_7d_min: number | null;
      creatinine_peak: number | null;
      any_kdigo_aki: boolean;
      lactate_peak: number | null;
      lactate_count: number;
    };
    icu_stays: EhrStayLabs[];
  };
  meds: {
    has_vasopressor: boolean;
    has_iv_antibiotics: boolean;
    max_nee_mcg_kg_min: number | null;
    vasopressors: EhrVasopressor[];
    iv_antibiotic_agents: string[];
  };
  fluids: {
    icu_stays: EhrStayFluids[];
  };
  sepsis: {
    any_sepsis3: boolean;
    any_icd_sepsis: boolean;
    max_sofa_24h: number;
    icu_stays: EhrStaySepsis[];
  };
  fhir: {
    patient_fhir_id: string;
    ed_encounters_count: number;
    icu_encounters_count: number;
    conditions_count: number;
    med_admin_count: number;
    ed_vitals_count: number;
    top_conditions: Array<{
      code: string;
      display: string;
      category: string;
      occurrences: number;
    }>;
    top_med_admins: Array<{
      medication_display: string;
      category: string;
      method: string;
      occurrences: number;
    }>;
  };
}

interface Props {
  cohortSummary: EhrCohortSummary;
  phiPolicy: EhrPhiPolicy;
  patientIndex: EhrPatientIndexItem[];
  initialPatient: EhrPatientChart;
  initialNotFoundSubjectId?: string | null;
}

const VALID_TABS: ReadonlyArray<{
  id: EhrTabId;
  label: string;
  icon: typeof UserRound;
}> = [
  { id: "overview", label: "Overview", icon: UserRound },
  { id: "vitals", label: "Vitals", icon: HeartPulse },
  { id: "labs", label: "Labs", icon: FlaskConical },
  { id: "meds", label: "Meds", icon: Pill },
  { id: "fluids", label: "Fluids", icon: Droplets },
  { id: "sepsis", label: "Sepsis-3", icon: Stethoscope },
  { id: "fhir", label: "FHIR R4", icon: FileJson2 },
];

function parseTab(raw: string | null): EhrTabId {
  if (
    raw &&
    VALID_TABS.some((t) => t.id === (raw.toLowerCase() as EhrTabId))
  ) {
    return raw.toLowerCase() as EhrTabId;
  }
  return "overview";
}

function fmtNum(val: number | null | undefined, suffix = ""): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  return `${val}${suffix}`;
}

function fmtRange(
  minVal: number | null | undefined,
  maxVal: number | null | undefined,
  unit = "",
): string {
  if (minVal === null || minVal === undefined) {
    if (maxVal === null || maxVal === undefined) return "—";
    return `${maxVal}${unit}`;
  }
  if (maxVal === null || maxVal === undefined || minVal === maxVal) {
    return `${minVal}${unit}`;
  }
  return `${minVal} – ${maxVal}${unit}`;
}

function concordanceBadgeClass(category: string): string {
  if (category.startsWith("Undercoded")) {
    return "border-amber-200 bg-amber-50 text-amber-900";
  }
  if (category.startsWith("Concordant")) {
    return "border-rose-200 bg-rose-50 text-rose-900";
  }
  if (category.startsWith("ICD-Only")) {
    return "border-violet-200 bg-violet-50 text-violet-900";
  }
  return "border-slate-200 bg-slate-50 text-slate-700";
}

export function EhrChartExplorer({
  cohortSummary,
  phiPolicy,
  patientIndex,
  initialPatient,
  initialNotFoundSubjectId = null,
}: Props) {
  const router = useRouter();
  const searchParams = useSearchParams();

  const [searchQuery, setSearchQuery] = useState("");
  const [filterSepsis, setFilterSepsis] = useState(false);
  const [filterAki, setFilterAki] = useState(false);
  const [activeTab, setActiveTab] = useState<EhrTabId>(() =>
    parseTab(searchParams.get("tab")),
  );
  const [selectedSubjectId, setSelectedSubjectId] = useState<number>(
    initialPatient.subject_id,
  );
  const [patientCache, setPatientCache] = useState<
    Record<number, EhrPatientChart>
  >(() => ({
    [initialPatient.subject_id]: initialPatient,
  }));
  const [loadingPatient, setLoadingPatient] = useState(false);
  const [lookupError, setLookupError] = useState<string | null>(
    initialNotFoundSubjectId
      ? `Patient subject_id ${initialNotFoundSubjectId} was not found in chartspec_clinical.`
      : null,
  );

  const loadPatient = useCallback(
    async (subjectId: number) => {
      if (patientCache[subjectId]) {
        setSelectedSubjectId(subjectId);
        setLookupError(null);
        return;
      }
      setLoadingPatient(true);
      setLookupError(null);
      try {
        const res = await fetch(`/api/ehr?subject_id=${subjectId}`);
        if (!res.ok) {
          setLookupError(`Patient subject_id ${subjectId} not found.`);
          return;
        }
        const data = (await res.json()) as { patient: EhrPatientChart };
        if (data.patient) {
          setPatientCache((prev) => ({
            ...prev,
            [data.patient.subject_id]: data.patient,
          }));
          setSelectedSubjectId(data.patient.subject_id);
        }
      } catch {
        setLookupError(
          `Failed to load chart for subject_id ${subjectId} from /api/ehr.`,
        );
      } finally {
        setLoadingPatient(false);
      }
    },
    [patientCache],
  );

  useEffect(() => {
    const paramTab = parseTab(searchParams.get("tab"));
    setActiveTab(paramTab);

    const rawSubj = searchParams.get("subject_id");
    if (rawSubj) {
      const trimmed = rawSubj.trim();
      const parsed = /^\d+$/.test(trimmed) ? Number(trimmed) : NaN;
      const exists = patientIndex.some((p) => p.subject_id === parsed);
      if (exists && parsed !== selectedSubjectId) {
        void loadPatient(parsed);
      } else if (!exists) {
        setLookupError(
          `Patient subject_id ${trimmed} was not found in chartspec_clinical.`,
        );
      }
    }
  }, [searchParams, patientIndex, selectedSubjectId, loadPatient]);

  const updateUrlParams = (subjectId: number, tab: EhrTabId) => {
    const params = new URLSearchParams();
    params.set("subject_id", String(subjectId));
    params.set("tab", tab);
    router.replace(`/ehr?${params.toString()}`, { scroll: false });
  };

  const handleSelectPatient = (subjectId: number) => {
    updateUrlParams(subjectId, activeTab);
    void loadPatient(subjectId);
  };

  const handleSelectTab = (tab: EhrTabId) => {
    setActiveTab(tab);
    updateUrlParams(selectedSubjectId, tab);
  };

  const filteredPatients = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return patientIndex.filter((p) => {
      if (filterSepsis && !p.flags.any_sepsis3) return false;
      if (filterAki && !p.flags.any_kdigo_aki) return false;
      if (!q) return true;
      if (String(p.subject_id).includes(q)) return true;
      if (p.hadm_ids.some((id) => String(id).includes(q))) return true;
      if (p.stay_ids.some((id) => String(id).includes(q))) return true;
      if (p.careunits.some((cu) => cu.toLowerCase().includes(q))) return true;
      if (p.primary_diagnoses.some((dx) => dx.toLowerCase().includes(q))) {
        return true;
      }
      if (p.fhir_patient_id.toLowerCase().includes(q)) return true;
      return false;
    });
  }, [patientIndex, searchQuery, filterSepsis, filterAki]);

  const activePatient =
    patientCache[selectedSubjectId] ?? initialPatient;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Clinical Navigation Bar */}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4 px-6 py-3.5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-900 text-white">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-slate-900">
                ChartSpec Read-Only EHR Chart Sandbox
              </h1>
              <p className="text-xs text-slate-500">
                Sanitized MIMIC-IV Demo v2.2 + FHIR R4 v2.1.0 Patient Charts •
                Computer-Use Agent & Clinician Inspector
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              data-testid="ehr-phi-banner"
              className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 font-medium text-emerald-900"
            >
              <Lock className="h-3.5 w-3.5 text-emerald-700" />
              <span>
                {phiPolicy.db_role} • PHI Redacted (dod, deathtime, birth_date
                withheld)
              </span>
            </span>

            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-100 px-3 py-1 font-medium text-slate-800 transition hover:bg-slate-200"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              3-Pane Workspace
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] space-y-4 px-6 py-4">
        {/* Cohort Summary KPI Strip */}
        <section
          data-testid="ehr-cohort-summary"
          className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6"
        >
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Patients
            </p>
            <p className="mt-1 text-xl font-bold text-slate-900">
              {cohortSummary.patient_count}
            </p>
            <p className="text-[11px] text-slate-500">MIMIC-IV + FHIR R4</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Admissions
            </p>
            <p className="mt-1 text-xl font-bold text-slate-900">
              {cohortSummary.admission_count}
            </p>
            <p className="text-[11px] text-slate-500">
              {cohortSummary.hospital_expire_admission_count} in-hosp expire
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              ICU Stays
            </p>
            <p className="mt-1 text-xl font-bold text-slate-900">
              {cohortSummary.icu_stay_count}
            </p>
            <p className="text-[11px] text-slate-500">
              {cohortSummary.vasopressor_stay_count} vasopressor stays
            </p>
          </div>
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-800">
              Sepsis-3 (SOFA≥2)
            </p>
            <p className="mt-1 text-xl font-bold text-amber-950">
              {cohortSummary.sepsis3_stay_count}
            </p>
            <p className="text-[11px] text-amber-800">
              {cohortSummary.sepsis3_patient_count} patients
            </p>
          </div>
          <div className="rounded-xl border border-violet-200 bg-violet-50/70 px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-violet-800">
              ICD-Coded Sepsis
            </p>
            <p className="mt-1 text-xl font-bold text-violet-950">
              {cohortSummary.icd_sepsis_stay_count}
            </p>
            <p className="text-[11px] text-violet-800">
              Administrative billing
            </p>
          </div>
          <div className="rounded-xl border border-sky-200 bg-sky-50/70 px-4 py-3 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-sky-800">
              KDIGO AKI Stays
            </p>
            <p className="mt-1 text-xl font-bold text-sky-950">
              {cohortSummary.kdigo_aki_stay_count}
            </p>
            <p className="text-[11px] text-sky-800">
              {cohortSummary.kdigo_aki_patient_count} patients (7d baseline)
            </p>
          </div>
        </section>

        {lookupError && (
          <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>{lookupError}</span>
          </div>
        )}

        {/* Two-Column EHR Explorer: Patient Directory + Active Chart */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Left Sidebar: Patient Directory */}
          <aside className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-4 xl:col-span-3">
            <div className="border-b border-slate-200 p-3.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  data-testid="ehr-patient-search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search subject_id, stay_id, hadm_id, unit, dx..."
                  className="w-full rounded-lg border border-slate-300 bg-slate-50 py-2 pl-9 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  data-testid="ehr-filter-sepsis"
                  aria-pressed={filterSepsis}
                  onClick={() => setFilterSepsis((v) => !v)}
                  className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                    filterSepsis
                      ? "border-amber-600 bg-amber-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  Sepsis-3 ({cohortSummary.sepsis3_patient_count})
                </button>
                <button
                  type="button"
                  data-testid="ehr-filter-aki"
                  aria-pressed={filterAki}
                  onClick={() => setFilterAki((v) => !v)}
                  className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                    filterAki
                      ? "border-sky-600 bg-sky-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  KDIGO AKI ({cohortSummary.kdigo_aki_patient_count})
                </button>
                <span className="ml-auto text-[11px] font-medium text-slate-500">
                  {filteredPatients.length} / {patientIndex.length}
                </span>
              </div>
            </div>

            <div className="max-h-[680px] divide-y divide-slate-100 overflow-y-auto">
              {filteredPatients.map((p) => {
                const isSelected = p.subject_id === activePatient.subject_id;
                return (
                  <button
                    key={p.subject_id}
                    type="button"
                    data-testid={`ehr-patient-row-${p.subject_id}`}
                    onClick={() => handleSelectPatient(p.subject_id)}
                    className={`w-full px-3.5 py-2.5 text-left transition ${
                      isSelected
                        ? "border-l-4 border-l-sky-600 bg-sky-50/70"
                        : "hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">
                        {p.subject_id}
                      </span>
                      <span className="text-[11px] text-slate-600">
                        {p.gender} • {p.anchor_age}y • {p.icu_stay_count} ICU
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1">
                      {p.flags.any_sepsis3 && (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                          Sepsis-3
                        </span>
                      )}
                      {p.flags.any_kdigo_aki && (
                        <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-900">
                          KDIGO AKI
                        </span>
                      )}
                      {p.flags.has_vasopressor && (
                        <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-900">
                          Vaso
                        </span>
                      )}
                      {p.flags.any_icd_sepsis && (
                        <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-semibold text-violet-900">
                          ICD Sepsis
                        </span>
                      )}
                      <span className="ml-auto font-mono text-[10px] text-slate-500">
                        SOFA {p.flags.max_sofa_24h}
                      </span>
                    </div>
                    {p.primary_diagnoses[0] && (
                      <p className="mt-1 truncate text-[11px] text-slate-500">
                        {p.primary_diagnoses[0]}
                      </p>
                    )}
                  </button>
                );
              })}

              {filteredPatients.length === 0 && (
                <div className="p-6 text-center text-xs text-slate-500">
                  No patients match the current search or filter criteria.
                </div>
              )}
            </div>
          </aside>

          {/* Right Pane: Active Patient Chart */}
          <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-8 xl:col-span-9">
            {/* Patient Header Banner */}
            <div className="border-b border-slate-200 px-5 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <h2 className="font-mono text-lg font-bold text-slate-900">
                      Patient {activePatient.subject_id}
                    </h2>
                    <span className="rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-800">
                      {activePatient.gender === "F" ? "Female" : "Male"} • Age{" "}
                      {activePatient.anchor_age}
                    </span>
                    {activePatient.flags.any_sepsis3 && (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
                        Sepsis-3 Positive
                      </span>
                    )}
                    {activePatient.flags.any_kdigo_aki && (
                      <span className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-900">
                        KDIGO AKI ≥ Stage 1
                      </span>
                    )}
                    {activePatient.flags.hospital_expire_any && (
                      <span className="rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-900">
                        Hospital Expire Flag
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                    <span>
                      DOB:{" "}
                      <strong className="font-mono text-emerald-800">
                        {activePatient.birth_date}
                      </strong>
                    </span>
                    <span>
                      DOD:{" "}
                      <strong className="font-mono text-emerald-800">
                        {activePatient.dod}
                      </strong>
                    </span>
                    <span>
                      FHIR UUID:{" "}
                      <strong className="font-mono text-slate-700">
                        {activePatient.fhir.patient_fhir_id}
                      </strong>
                    </span>
                  </div>
                </div>

                {loadingPatient && (
                  <span className="rounded-md bg-sky-50 px-2.5 py-1 text-xs font-medium text-sky-700">
                    Loading chart…
                  </span>
                )}
              </div>

              {/* Chart Section Tabs */}
              <nav
                aria-label="Patient chart sections"
                className="mt-4 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3"
              >
                {VALID_TABS.map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      data-testid={`ehr-tab-${tab.id}`}
                      onClick={() => handleSelectTab(tab.id)}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                        isActive
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {tab.label}
                    </button>
                  );
                })}
              </nav>
            </div>

            {/* Tab Content Area */}
            <div className="p-5">
              {activeTab === "overview" && (
                <div className="space-y-5">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Admissions
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.admissions.length}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        ICU Stays
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.icu_stays.length}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Max 24h SOFA
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.sepsis.max_sofa_24h} / 24
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Peak Lactate / Cr
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {fmtNum(activePatient.labs.summary.lactate_peak, " mmol/L")}{" "}
                        /{" "}
                        {fmtNum(
                          activePatient.labs.summary.creatinine_peak,
                          " mg/dL",
                        )}
                      </p>
                    </div>
                  </div>

                  {/* ICU Stays Table */}
                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      ICU Stays ({activePatient.icu_stays.length})
                    </h3>
                    <div className="overflow-x-auto rounded-lg border border-slate-200">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                          <tr>
                            <th className="px-3 py-2">stay_id</th>
                            <th className="px-3 py-2">hadm_id</th>
                            <th className="px-3 py-2">First Care Unit</th>
                            <th className="px-3 py-2">Last Care Unit</th>
                            <th className="px-3 py-2 text-right">LOS (days)</th>
                            <th className="px-3 py-2 text-right">
                              Invasive Vent (hrs)
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {activePatient.icu_stays.map((stay) => (
                            <tr key={stay.stay_id} className="hover:bg-slate-50">
                              <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                                {stay.stay_id}
                              </td>
                              <td className="px-3 py-2 font-mono text-slate-700">
                                {stay.hadm_id}
                              </td>
                              <td className="px-3 py-2 text-slate-800">
                                {stay.first_careunit}
                              </td>
                              <td className="px-3 py-2 text-slate-600">
                                {stay.last_careunit}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {stay.los}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {stay.invasive_vent_hours}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Admissions & Top Diagnoses */}
                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      Hospital Admissions & Top ICD-9/ICD-10 Diagnoses (
                      {activePatient.admissions.length})
                    </h3>
                    <div className="space-y-3">
                      {activePatient.admissions.map((adm) => (
                        <div
                          key={adm.hadm_id}
                          className="rounded-lg border border-slate-200 p-3.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-bold text-slate-900">
                                hadm_id {adm.hadm_id}
                              </span>
                              <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                                {adm.admission_type}
                              </span>
                              {adm.hospital_expire_flag === 1 && (
                                <span className="rounded bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-900">
                                  In-Hospital Expire (deathtime: {adm.deathtime})
                                </span>
                              )}
                            </div>
                            <span className="text-[11px] text-slate-500">
                              {adm.diagnoses_count} total coded diagnoses
                            </span>
                          </div>
                          {adm.diagnoses.length > 0 && (
                            <ul className="mt-2.5 space-y-1">
                              {adm.diagnoses.map((dx) => (
                                <li
                                  key={`${adm.hadm_id}-${dx.seq_num}-${dx.icd_code}`}
                                  className="flex items-start gap-2 text-xs"
                                >
                                  <span className="w-5 shrink-0 font-mono text-[11px] text-slate-400">
                                    #{dx.seq_num}
                                  </span>
                                  <span className="shrink-0 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700">
                                    ICD-{dx.icd_version}: {dx.icd_code}
                                  </span>
                                  <span className="text-slate-800">
                                    {dx.long_title}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {activeTab === "vitals" && (
                <div className="space-y-5">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Arterial MAP (220052)
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {fmtRange(
                          activePatient.vitals.summary.arterial_map_min,
                          activePatient.vitals.summary.arterial_map_max,
                          " mmHg",
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Heart Rate (220045)
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {fmtRange(
                          activePatient.vitals.summary.hr_min,
                          activePatient.vitals.summary.hr_max,
                          " bpm",
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Normalized FiO2 (223835)
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {fmtRange(
                          activePatient.vitals.summary.fio2_min,
                          activePatient.vitals.summary.fio2_max,
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Max ED Shock Index
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {fmtNum(activePatient.vitals.summary.max_ed_shock_index)}
                      </p>
                    </div>
                  </div>

                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      ICU Stay Vital Ranges (mimiciv_icu.chartevents)
                    </h3>
                    <div className="overflow-x-auto rounded-lg border border-slate-200">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                          <tr>
                            <th className="px-3 py-2">stay_id</th>
                            <th className="px-3 py-2">Arterial MAP (220052)</th>
                            <th className="px-3 py-2">Any MAP (220052/220181)</th>
                            <th className="px-3 py-2">HR (bpm)</th>
                            <th className="px-3 py-2">FiO2 (0.21–1.0)</th>
                            <th className="px-3 py-2">SpO2 (%)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {activePatient.vitals.icu_stays.map((v) => (
                            <tr key={v.stay_id} className="hover:bg-slate-50">
                              <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                                {v.stay_id}
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {fmtRange(
                                  v.arterial_map_min,
                                  v.arterial_map_max,
                                  " mmHg",
                                )}
                                {v.arterial_map_mean !== null && (
                                  <span className="ml-1 text-[11px] text-slate-500">
                                    (μ {v.arterial_map_mean})
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {fmtRange(v.map_any_min, v.map_any_max, " mmHg")}
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {fmtRange(v.hr_min, v.hr_max)}
                                {v.hr_mean !== null && (
                                  <span className="ml-1 text-[11px] text-slate-500">
                                    (μ {v.hr_mean})
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {fmtRange(v.fio2_min, v.fio2_max)}
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {fmtRange(v.spo2_min, v.spo2_max, "%")}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      FHIR R4 ED Triage Vitals & Shock Index (
                      {activePatient.vitals.ed_triage.length})
                    </h3>
                    {activePatient.vitals.ed_triage.length === 0 ? (
                      <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
                        No FHIR R4 ED triage vital observations recorded for this
                        patient.
                      </p>
                    ) : (
                      <div className="overflow-x-auto rounded-lg border border-slate-200">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                            <tr>
                              <th className="px-3 py-2">hadm_id</th>
                              <th className="px-3 py-2">Disposition</th>
                              <th className="px-3 py-2">Admit Source</th>
                              <th className="px-3 py-2 text-right">
                                SBP (8480-6)
                              </th>
                              <th className="px-3 py-2 text-right">
                                DBP (8462-4)
                              </th>
                              <th className="px-3 py-2 text-right">
                                HR (8867-4)
                              </th>
                              <th className="px-3 py-2 text-right">SpO2</th>
                              <th className="px-3 py-2 text-right">
                                Shock Index
                              </th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activePatient.vitals.ed_triage.map((ed) => (
                              <tr
                                key={ed.encounter_fhir_id}
                                className="hover:bg-slate-50"
                              >
                                <td className="px-3 py-2 font-mono text-slate-900">
                                  {ed.hadm_id ?? "Outpatient ED"}
                                </td>
                                <td className="px-3 py-2">
                                  <span
                                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                      ed.discharge_disposition === "ADMITTED"
                                        ? "bg-emerald-100 text-emerald-900"
                                        : "bg-slate-100 text-slate-700"
                                    }`}
                                  >
                                    {ed.discharge_disposition || "—"}
                                  </span>
                                </td>
                                <td className="px-3 py-2 text-slate-700">
                                  {ed.admit_source || "—"}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {fmtNum(ed.sbp_mean)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {fmtNum(ed.dbp_mean)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {fmtNum(ed.hr_mean)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {fmtNum(ed.spo2_mean, "%")}
                                </td>
                                <td className="px-3 py-2 text-right font-mono font-semibold">
                                  {ed.shock_index !== null ? (
                                    <span
                                      className={
                                        ed.shock_index >= 1.0
                                          ? "text-rose-700"
                                          : "text-slate-900"
                                      }
                                    >
                                      {ed.shock_index}
                                    </span>
                                  ) : (
                                    "—"
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {activeTab === "labs" && (
                <div className="space-y-5">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        7d Cr Baseline Min
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {fmtNum(
                          activePatient.labs.summary.creatinine_baseline_7d_min,
                          " mg/dL",
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Peak Creatinine (50912)
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {fmtNum(
                          activePatient.labs.summary.creatinine_peak,
                          " mg/dL",
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        KDIGO AKI Status
                      </p>
                      <p className="mt-1 text-sm font-bold text-slate-900">
                        {activePatient.labs.summary.any_kdigo_aki
                          ? "KDIGO AKI Stage ≥ 1"
                          : "No KDIGO AKI"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Peak Lactate (50813)
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {fmtNum(
                          activePatient.labs.summary.lactate_peak,
                          " mmol/L",
                        )}
                      </p>
                    </div>
                  </div>

                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      ICU Stay 7-Day KDIGO Creatinine & Critical Labs
                    </h3>
                    <div className="overflow-x-auto rounded-lg border border-slate-200">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                          <tr>
                            <th className="px-3 py-2">stay_id</th>
                            <th className="px-3 py-2 text-right">
                              7d Cr Baseline
                            </th>
                            <th className="px-3 py-2 text-right">Cr Peak</th>
                            <th className="px-3 py-2">KDIGO AKI</th>
                            <th className="px-3 py-2 text-right">
                              Lactate Peak (50813)
                            </th>
                            <th className="px-3 py-2 text-right">
                              Plt Min (51265)
                            </th>
                            <th className="px-3 py-2 text-right">
                              Bili Max (50885)
                            </th>
                            <th className="px-3 py-2 text-right">
                              PaO2 Min (50821)
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {activePatient.labs.icu_stays.map((lab) => (
                            <tr key={lab.stay_id} className="hover:bg-slate-50">
                              <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                                {lab.stay_id}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.creatinine_baseline_7d)}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.creatinine_peak)}
                              </td>
                              <td className="px-3 py-2">
                                <span
                                  className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                                    lab.kdigo_aki_flag
                                      ? "bg-sky-100 text-sky-900"
                                      : "bg-slate-100 text-slate-700"
                                  }`}
                                >
                                  {lab.kdigo_aki_flag ? "AKI Stage ≥ 1" : "No AKI"}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.lactate_peak)}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.platelets_min)}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.bilirubin_max)}
                              </td>
                              <td className="px-3 py-2 text-right font-mono">
                                {fmtNum(lab.pao2_min)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              )}

              {activeTab === "meds" && (
                <div className="space-y-5">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Vasopressor Exposure
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {activePatient.meds.has_vasopressor ? "Yes" : "None"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Max Normalized NEE
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {fmtNum(
                          activePatient.meds.max_nee_mcg_kg_min,
                          " mcg/kg/min",
                        )}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        IV Antibiotics (08-Antibiotics)
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {activePatient.meds.has_iv_antibiotics
                          ? `${activePatient.meds.iv_antibiotic_agents.length} agents`
                          : "None"}
                      </p>
                    </div>
                  </div>

                  <div>
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
                        Normalized Vasopressor NEE Summary (Itemids 221906,
                        221289, 221749, 221662, 222315)
                      </h3>
                      <span className="text-[11px] text-slate-500">
                        Vasopressin (rate/60)×2.5 • Phenylephrine ×0.1 • Dopamine
                        ×0.01
                      </span>
                    </div>
                    {activePatient.meds.vasopressors.length === 0 ? (
                      <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
                        No vasopressor infusions recorded across this patient’s
                        ICU stays.
                      </p>
                    ) : (
                      <div className="overflow-x-auto rounded-lg border border-slate-200">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                            <tr>
                              <th className="px-3 py-2">stay_id</th>
                              <th className="px-3 py-2">Agent (itemid)</th>
                              <th className="px-3 py-2">Raw Unit</th>
                              <th className="px-3 py-2 text-right">
                                Raw Mean / Max
                              </th>
                              <th className="px-3 py-2 text-right">
                                Mean NEE (mcg/kg/min)
                              </th>
                              <th className="px-3 py-2 text-right">
                                Max NEE (mcg/kg/min)
                              </th>
                              <th className="px-3 py-2 text-right">Events</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activePatient.meds.vasopressors.map((v) => (
                              <tr
                                key={`${v.stay_id}-${v.itemid}`}
                                className="hover:bg-slate-50"
                              >
                                <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                                  {v.stay_id}
                                </td>
                                <td className="px-3 py-2 font-medium text-slate-900">
                                  {v.agent}{" "}
                                  <span className="font-mono text-[11px] text-slate-500">
                                    ({v.itemid})
                                  </span>
                                </td>
                                <td className="px-3 py-2 font-mono text-slate-600">
                                  {v.raw_rate_unit}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {fmtNum(v.raw_mean_rate)} /{" "}
                                  {fmtNum(v.raw_max_rate)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono font-semibold text-slate-900">
                                  {fmtNum(v.mean_nee_mcg_kg_min)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono font-semibold text-rose-700">
                                  {fmtNum(v.max_nee_mcg_kg_min)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {v.event_count}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  <div>
                    <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                      IV Antibiotics Administered (08-Antibiotics (IV))
                    </h3>
                    {activePatient.meds.iv_antibiotic_agents.length === 0 ? (
                      <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
                        No ICU IV antibiotics recorded for this patient.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {activePatient.meds.iv_antibiotic_agents.map((abx) => (
                          <span
                            key={abx}
                            className="rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-900"
                          >
                            {abx}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {activeTab === "fluids" && (
                <div className="space-y-4">
                  <div className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3.5 py-2.5 text-xs text-sky-900">
                    <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-sky-700" />
                    <span>
                      Certified Fluid Balance Rules: Intake filtered strictly to{" "}
                      <code className="font-mono font-semibold">
                        LOWER(amountuom) = &apos;ml&apos;
                      </code>{" "}
                      (excluding mg/mcg/units medications), pre-aggregated per{" "}
                      <code className="font-mono">stay_id</code>, and MIT-LCP
                      12-itemid urine output subtracts GU irrigant{" "}
                      <code className="font-mono font-semibold">227488</code>.
                    </span>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2">stay_id</th>
                          <th className="px-3 py-2 text-right">
                            First-24h Intake (mL)
                          </th>
                          <th className="px-3 py-2 text-right">
                            First-24h Output (mL)
                          </th>
                          <th className="px-3 py-2 text-right">
                            Net Fluid Balance (mL)
                          </th>
                          <th className="px-3 py-2 text-right">
                            MIT-LCP Urine Output (mL)
                          </th>
                          <th className="px-3 py-2 text-right">
                            GU Irrigant 227488 (mL)
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {activePatient.fluids.icu_stays.map((f) => (
                          <tr key={f.stay_id} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                              {f.stay_id}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {f.intake_24h_ml.toLocaleString("en-US", {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {f.output_24h_ml.toLocaleString("en-US", {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}
                            </td>
                            <td
                              className={`px-3 py-2 text-right font-mono font-bold ${
                                f.net_fluid_24h_ml >= 0
                                  ? "text-sky-800"
                                  : "text-emerald-800"
                              }`}
                            >
                              {f.net_fluid_24h_ml >= 0 ? "+" : ""}
                              {f.net_fluid_24h_ml.toLocaleString("en-US", {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {f.urine_output_24h_ml.toLocaleString("en-US", {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}
                            </td>
                            <td className="px-3 py-2 text-right font-mono text-slate-600">
                              {f.gu_irrigant_24h_ml.toLocaleString("en-US", {
                                minimumFractionDigits: 2,
                                maximumFractionDigits: 2,
                              })}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {activeTab === "sepsis" && (
                <div className="space-y-4">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Physiological Sepsis-3
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {activePatient.sepsis.any_sepsis3
                          ? "Positive (SOFA ≥ 2 + Infection)"
                          : "Negative"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Administrative ICD Sepsis
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {activePatient.sepsis.any_icd_sepsis
                          ? "ICD-Coded Sepsis"
                          : "No Sepsis ICD Code"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        Max First-24h SOFA Total
                      </p>
                      <p className="mt-1 text-base font-bold text-slate-900">
                        {activePatient.sepsis.max_sofa_24h} / 24
                      </p>
                    </div>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2">stay_id</th>
                          <th className="px-3 py-2 text-right">SOFA Total</th>
                          <th className="px-3 py-2 text-right">Resp</th>
                          <th className="px-3 py-2 text-right">Coag</th>
                          <th className="px-3 py-2 text-right">Liver</th>
                          <th className="px-3 py-2 text-right">Cardio</th>
                          <th className="px-3 py-2 text-right">CNS</th>
                          <th className="px-3 py-2 text-right">Renal</th>
                          <th className="px-3 py-2">Susp. Inf.</th>
                          <th className="px-3 py-2">ICD Sepsis</th>
                          <th className="px-3 py-2">Concordance Category</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {activePatient.sepsis.icu_stays.map((s) => (
                          <tr key={s.stay_id} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                              {s.stay_id}
                            </td>
                            <td className="px-3 py-2 text-right font-mono font-bold text-slate-900">
                              {s.sofa_24h_total}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.resp}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.coag}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.liver}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.cardio}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.cns}
                            </td>
                            <td className="px-3 py-2 text-right font-mono">
                              {s.renal}
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                  s.suspected_infection
                                    ? "bg-amber-100 text-amber-900"
                                    : "bg-slate-100 text-slate-600"
                                }`}
                              >
                                {s.suspected_infection ? "Yes" : "No"}
                              </span>
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                  s.icd_sepsis_flag
                                    ? "bg-violet-100 text-violet-900"
                                    : "bg-slate-100 text-slate-600"
                                }`}
                              >
                                {s.icd_sepsis_flag ? "Yes" : "No"}
                              </span>
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${concordanceBadgeClass(
                                  s.concordance_category,
                                )}`}
                              >
                                {s.concordance_category}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {activeTab === "fhir" && (
                <div className="space-y-5">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-xs">
                    <span className="font-semibold text-slate-600">
                      Linked FHIR R4 Patient Resource ID:{" "}
                    </span>
                    <span className="font-mono font-bold text-slate-900">
                      {activePatient.fhir.patient_fhir_id}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        ED Encounters
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.fhir.ed_encounters_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        ICU Encounters
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.fhir.icu_encounters_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        FHIR Conditions
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.fhir.conditions_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        FHIR Med Admins
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.fhir.med_admin_count}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <p className="text-[11px] font-semibold uppercase text-slate-500">
                        ED Vitals Obs
                      </p>
                      <p className="mt-1 text-lg font-bold text-slate-900">
                        {activePatient.fhir.ed_vitals_count}
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
                    <div>
                      <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                        Top FHIR Conditions (fhir_r4.fhir_condition)
                      </h3>
                      <div className="overflow-x-auto rounded-lg border border-slate-200">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                            <tr>
                              <th className="px-3 py-2">Code</th>
                              <th className="px-3 py-2">Display</th>
                              <th className="px-3 py-2">Category</th>
                              <th className="px-3 py-2 text-right">Count</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activePatient.fhir.top_conditions.map((c, idx) => (
                              <tr
                                key={`${c.code}-${idx}`}
                                className="hover:bg-slate-50"
                              >
                                <td className="px-3 py-2 font-mono text-slate-700">
                                  {c.code}
                                </td>
                                <td className="px-3 py-2 text-slate-900">
                                  {c.display}
                                </td>
                                <td className="px-3 py-2 text-slate-600">
                                  {c.category}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {c.occurrences}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    <div>
                      <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                        Top FHIR ICU Med Admins (fhir_r4.fhir_med_admin_icu)
                      </h3>
                      <div className="overflow-x-auto rounded-lg border border-slate-200">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                            <tr>
                              <th className="px-3 py-2">Medication</th>
                              <th className="px-3 py-2">Category</th>
                              <th className="px-3 py-2">Method</th>
                              <th className="px-3 py-2 text-right">Count</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activePatient.fhir.top_med_admins.map((m, idx) => (
                              <tr
                                key={`${m.medication_display}-${idx}`}
                                className="hover:bg-slate-50"
                              >
                                <td className="px-3 py-2 text-slate-900">
                                  {m.medication_display}
                                </td>
                                <td className="px-3 py-2 text-slate-600">
                                  {m.category}
                                </td>
                                <td className="px-3 py-2 text-slate-600">
                                  {m.method}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {m.occurrences}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
