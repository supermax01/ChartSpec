import { NextRequest, NextResponse } from "next/server";
import ehrDemoCharts from "@/data/ehrDemoCharts.json";

interface RawDiagnosis {
  long_title: string;
}

interface RawAdmission {
  hadm_id: number;
  diagnoses: RawDiagnosis[];
}

interface RawIcuStay {
  stay_id: number;
  first_careunit: string;
}

interface RawPatient {
  subject_id: number;
  gender: string;
  anchor_age: number;
  dod: string;
  birth_date: string;
  flags: {
    any_sepsis3: boolean;
    any_icd_sepsis: boolean;
    any_kdigo_aki: boolean;
    has_vasopressor: boolean;
    has_iv_antibiotics: boolean;
    hospital_expire_any: boolean;
    max_sofa_24h: number;
  };
  admissions: RawAdmission[];
  icu_stays: RawIcuStay[];
  fhir: {
    patient_fhir_id: string;
  };
}

const patients = ehrDemoCharts.patients as RawPatient[];
const patientById = new Map<number, RawPatient>(
  patients.map((p) => [p.subject_id, p]),
);

const patientIndex = patients.map((p) => {
  const careunits = Array.from(
    new Set(p.icu_stays.map((s) => s.first_careunit).filter(Boolean)),
  );
  const primaryDiagnoses = Array.from(
    new Set(
      p.admissions
        .flatMap((a) => a.diagnoses.slice(0, 2).map((d) => d.long_title))
        .filter(Boolean),
    ),
  );
  return {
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
    careunits,
    primary_diagnoses: primaryDiagnoses,
    fhir_patient_id: p.fhir.patient_fhir_id,
  };
});

export async function GET(request: NextRequest) {
  const subjectParam = request.nextUrl.searchParams.get("subject_id");

  if (subjectParam !== null) {
    const trimmed = subjectParam.trim();
    const subjectId = /^\d+$/.test(trimmed) ? Number(trimmed) : NaN;
    const patient = Number.isFinite(subjectId)
      ? patientById.get(subjectId)
      : undefined;

    if (!patient) {
      return NextResponse.json(
        { error: `Patient subject_id ${trimmed || "(empty)"} not found` },
        { status: 404 },
      );
    }

    return NextResponse.json({
      cohort_summary: ehrDemoCharts.cohort_summary,
      phi_policy: ehrDemoCharts.phi_policy,
      patient,
    });
  }

  return NextResponse.json({
    cohort_summary: ehrDemoCharts.cohort_summary,
    phi_policy: ehrDemoCharts.phi_policy,
    patients: patientIndex,
  });
}
