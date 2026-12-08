import { Suspense } from "react";
import ehrDemoCharts from "@/data/ehrDemoCharts.json";
import {
  EhrChartExplorer,
  type EhrCohortSummary,
  type EhrPatientChart,
  type EhrPatientIndexItem,
  type EhrPhiPolicy,
} from "@/components/EhrChartExplorer";

interface PageProps {
  searchParams: Promise<{ subject_id?: string; tab?: string }>;
}

const patients = ehrDemoCharts.patients as EhrPatientChart[];
const patientById = new Map<number, EhrPatientChart>(
  patients.map((p) => [p.subject_id, p]),
);

const patientIndex: EhrPatientIndexItem[] = patients.map((p) => ({
  subject_id: p.subject_id,
  gender: p.gender,
  anchor_age: p.anchor_age,
  dod: p.dod,
  birth_date: p.birth_date,
  flags: p.flags,
  admission_count: p.admissions.length,
  icu_stay_count: p.icu_stays.length,
  hadm_ids: p.admissions.map((a) => a.hadm_id),
  stay_ids: p.icu_stays.map((s) => s.stay_id),
  careunits: Array.from(
    new Set(p.icu_stays.map((s) => s.first_careunit).filter(Boolean)),
  ),
  primary_diagnoses: Array.from(
    new Set(
      p.admissions
        .flatMap((a) => a.diagnoses.slice(0, 2).map((d) => d.long_title))
        .filter(Boolean),
    ),
  ),
  fhir_patient_id: p.fhir.patient_fhir_id,
}));

export default async function EhrPage({ searchParams }: PageProps) {
  const resolved = await searchParams;
  const rawSubj = resolved.subject_id?.trim() ?? "";
  let initialPatient = patients[0];
  let initialNotFoundSubjectId: string | null = null;

  if (rawSubj) {
    const parsed = /^\d+$/.test(rawSubj) ? Number(rawSubj) : NaN;
    const matched = Number.isFinite(parsed)
      ? patientById.get(parsed)
      : undefined;
    if (matched) {
      initialPatient = matched;
    } else {
      initialNotFoundSubjectId = rawSubj;
    }
  }

  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-slate-50 text-xs text-slate-600">
          Loading Read-Only EHR Chart Sandbox…
        </div>
      }
    >
      <EhrChartExplorer
        cohortSummary={ehrDemoCharts.cohort_summary as EhrCohortSummary}
        phiPolicy={ehrDemoCharts.phi_policy as EhrPhiPolicy}
        patientIndex={patientIndex}
        initialPatient={initialPatient}
        initialNotFoundSubjectId={initialNotFoundSubjectId}
      />
    </Suspense>
  );
}
