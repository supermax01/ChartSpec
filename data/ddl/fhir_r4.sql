-- Auto-generated from data/view_definitions/*.json via chartspec.fhir_bridge
CREATE SCHEMA IF NOT EXISTS fhir_r4;

DROP TABLE IF EXISTS fhir_r4.fhir_patient CASCADE;
CREATE TABLE fhir_r4.fhir_patient (
    fhir_id TEXT NOT NULL,
    mimic_subject_id INTEGER NOT NULL,
    gender TEXT,
    birth_date DATE,
    race TEXT,
    ethnicity TEXT,
    birth_sex TEXT,
    marital_status TEXT,
    language TEXT,
    CONSTRAINT fhir_patient_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_patient_subject_uq UNIQUE (mimic_subject_id),
    CONSTRAINT fhir_patient_mimic_fk FOREIGN KEY (mimic_subject_id) REFERENCES mimiciv_hosp.patients(subject_id)
);
COMMENT ON TABLE fhir_r4.fhir_patient IS 'FHIR R4 Patient demographics reconciled 1:1 with mimiciv_hosp.patients via mimic_subject_id.';
COMMENT ON COLUMN fhir_r4.fhir_patient.fhir_id IS 'FHIR Patient resource UUID';
COMMENT ON COLUMN fhir_r4.fhir_patient.mimic_subject_id IS 'MIMIC-IV subject_id linking FHIR Patient to mimiciv_hosp.patients';
COMMENT ON COLUMN fhir_r4.fhir_patient.gender IS 'Administrative gender';
COMMENT ON COLUMN fhir_r4.fhir_patient.birth_date IS 'De-identified anchor birth date';
COMMENT ON COLUMN fhir_r4.fhir_patient.race IS 'US Core Race text';
COMMENT ON COLUMN fhir_r4.fhir_patient.ethnicity IS 'US Core Ethnicity text';
COMMENT ON COLUMN fhir_r4.fhir_patient.birth_sex IS 'US Core Birth Sex code';
COMMENT ON COLUMN fhir_r4.fhir_patient.marital_status IS 'Marital status code';
COMMENT ON COLUMN fhir_r4.fhir_patient.language IS 'Primary communication language code';
CREATE INDEX fhir_patient_subject_idx ON fhir_r4.fhir_patient (mimic_subject_id);

DROP TABLE IF EXISTS fhir_r4.fhir_encounter CASCADE;
CREATE TABLE fhir_r4.fhir_encounter (
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    mimic_hadm_id INTEGER,
    class_code TEXT,
    status TEXT,
    service_type TEXT,
    admit_source TEXT,
    discharge_disposition TEXT,
    period_start TIMESTAMPTZ,
    period_end TIMESTAMPTZ,
    CONSTRAINT fhir_encounter_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_encounter_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id),
    CONSTRAINT fhir_encounter_hadm_fk FOREIGN KEY (mimic_hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id)
);
COMMENT ON TABLE fhir_r4.fhir_encounter IS 'FHIR R4 Hospital Encounter mapped to mimiciv_hosp.admissions via mimic_hadm_id.';
COMMENT ON COLUMN fhir_r4.fhir_encounter.fhir_id IS 'FHIR Encounter resource UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter.mimic_hadm_id IS 'MIMIC-IV hospital admission ID (hadm_id)';
COMMENT ON COLUMN fhir_r4.fhir_encounter.class_code IS 'Encounter class code (AMB, EMER, IMP, ACUTE)';
COMMENT ON COLUMN fhir_r4.fhir_encounter.status IS 'Encounter status';
COMMENT ON COLUMN fhir_r4.fhir_encounter.service_type IS 'Hospital clinical service code';
COMMENT ON COLUMN fhir_r4.fhir_encounter.admit_source IS 'Admission source';
COMMENT ON COLUMN fhir_r4.fhir_encounter.discharge_disposition IS 'Discharge disposition';
COMMENT ON COLUMN fhir_r4.fhir_encounter.period_start IS 'Hospital encounter start timestamp';
COMMENT ON COLUMN fhir_r4.fhir_encounter.period_end IS 'Hospital encounter end timestamp';
CREATE INDEX fhir_encounter_patient_idx ON fhir_r4.fhir_encounter (patient_fhir_id);
CREATE INDEX fhir_encounter_hadm_idx ON fhir_r4.fhir_encounter (mimic_hadm_id);

DROP TABLE IF EXISTS fhir_r4.fhir_encounter_ed CASCADE;
CREATE TABLE fhir_r4.fhir_encounter_ed (
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    part_of_encounter_fhir_id TEXT,
    mimic_ed_stay_id BIGINT,
    admit_source TEXT,
    discharge_disposition TEXT,
    period_start TIMESTAMPTZ,
    period_end TIMESTAMPTZ,
    CONSTRAINT fhir_encounter_ed_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_encounter_ed_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id)
);
COMMENT ON TABLE fhir_r4.fhir_encounter_ed IS 'FHIR R4 Emergency Department visit linked to parent hospital Encounter via part_of_encounter_fhir_id.';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.fhir_id IS 'FHIR ED Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.part_of_encounter_fhir_id IS 'Parent hospital FHIR Encounter UUID (links ED visit to inpatient admission)';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.mimic_ed_stay_id IS 'MIMIC-IV-ED stay_id';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.admit_source IS 'ED arrival transport / admit source';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.discharge_disposition IS 'ED disposition (ADMITTED, HOME, etc.)';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.period_start IS 'ED arrival timestamp';
COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.period_end IS 'ED departure timestamp';
CREATE INDEX fhir_encounter_ed_patient_idx ON fhir_r4.fhir_encounter_ed (patient_fhir_id);
CREATE INDEX fhir_encounter_ed_partof_idx ON fhir_r4.fhir_encounter_ed (part_of_encounter_fhir_id);

DROP TABLE IF EXISTS fhir_r4.fhir_encounter_icu CASCADE;
CREATE TABLE fhir_r4.fhir_encounter_icu (
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    part_of_encounter_fhir_id TEXT,
    mimic_stay_id INTEGER,
    period_start TIMESTAMPTZ,
    period_end TIMESTAMPTZ,
    CONSTRAINT fhir_encounter_icu_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_encounter_icu_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id),
    CONSTRAINT fhir_encounter_icu_stay_fk FOREIGN KEY (mimic_stay_id) REFERENCES mimiciv_icu.icustays(stay_id)
);
COMMENT ON TABLE fhir_r4.fhir_encounter_icu IS 'FHIR R4 ICU Encounter bridged to mimiciv_icu.icustays via mimic_stay_id.';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.fhir_id IS 'FHIR ICU Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.part_of_encounter_fhir_id IS 'Parent hospital FHIR Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.mimic_stay_id IS 'MIMIC-IV ICU stay_id';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.period_start IS 'ICU encounter start timestamp';
COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.period_end IS 'ICU encounter end timestamp';
CREATE INDEX fhir_encounter_icu_patient_idx ON fhir_r4.fhir_encounter_icu (patient_fhir_id);
CREATE INDEX fhir_encounter_icu_partof_idx ON fhir_r4.fhir_encounter_icu (part_of_encounter_fhir_id);
CREATE INDEX fhir_encounter_icu_stay_idx ON fhir_r4.fhir_encounter_icu (mimic_stay_id);

DROP TABLE IF EXISTS fhir_r4.fhir_condition CASCADE;
CREATE TABLE fhir_r4.fhir_condition (
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    encounter_fhir_id TEXT,
    code TEXT,
    code_system TEXT,
    display TEXT,
    category TEXT,
    source_profile TEXT,
    CONSTRAINT fhir_condition_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_condition_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id)
);
COMMENT ON TABLE fhir_r4.fhir_condition IS 'FHIR R4 diagnoses from inpatient admissions (MimicCondition) and ED visits (MimicConditionED).';
COMMENT ON COLUMN fhir_r4.fhir_condition.fhir_id IS 'FHIR Condition UUID';
COMMENT ON COLUMN fhir_r4.fhir_condition.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_condition.encounter_fhir_id IS 'FHIR Encounter or ED Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_condition.code IS 'ICD-9 or ICD-10 diagnosis code';
COMMENT ON COLUMN fhir_r4.fhir_condition.code_system IS 'Terminology system URI';
COMMENT ON COLUMN fhir_r4.fhir_condition.display IS 'Diagnosis text description';
COMMENT ON COLUMN fhir_r4.fhir_condition.category IS 'Condition category (e.g. encounter-diagnosis)';
COMMENT ON COLUMN fhir_r4.fhir_condition.source_profile IS 'Source NDJSON file profile (MimicCondition or MimicConditionED)';
CREATE INDEX fhir_condition_patient_idx ON fhir_r4.fhir_condition (patient_fhir_id);
CREATE INDEX fhir_condition_encounter_idx ON fhir_r4.fhir_condition (encounter_fhir_id);
CREATE INDEX fhir_condition_code_idx ON fhir_r4.fhir_condition (code);

DROP TABLE IF EXISTS fhir_r4.fhir_observation_vitals_ed CASCADE;
CREATE TABLE fhir_r4.fhir_observation_vitals_ed (
    obs_row_id TEXT NOT NULL,
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    encounter_fhir_id TEXT,
    loinc_code TEXT,
    display TEXT,
    value_num DOUBLE PRECISION,
    value_string TEXT,
    unit TEXT,
    effective_datetime TIMESTAMPTZ,
    CONSTRAINT fhir_observation_vitals_ed_pk PRIMARY KEY (obs_row_id),
    CONSTRAINT fhir_vitals_ed_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id),
    CONSTRAINT fhir_vitals_ed_enc_fk FOREIGN KEY (encounter_fhir_id) REFERENCES fhir_r4.fhir_encounter_ed(fhir_id)
);
COMMENT ON TABLE fhir_r4.fhir_observation_vitals_ed IS 'FHIR R4 ED vital signs flattened with blood pressure panels (85354-9) exploded into systolic (8480-6) and diastolic (8462-4) rows.';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.obs_row_id IS 'Deterministic flattened row ID (<fhir_id>:<component_index>)';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.fhir_id IS 'Source FHIR Observation UUID';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.encounter_fhir_id IS 'FHIR ED Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.loinc_code IS 'LOINC code (e.g. 8867-4 Heart rate, 8480-6 Systolic BP, 8462-4 Diastolic BP, 2708-6 SpO2)';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.display IS 'Vital sign LOINC display name';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.value_num IS 'Numeric vital sign measurement';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.value_string IS 'Non-numeric vital sign value if present';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.unit IS 'Measurement unit';
COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.effective_datetime IS 'Timestamp of vital sign observation in ED';
CREATE INDEX fhir_vitals_ed_patient_idx ON fhir_r4.fhir_observation_vitals_ed (patient_fhir_id);
CREATE INDEX fhir_vitals_ed_enc_idx ON fhir_r4.fhir_observation_vitals_ed (encounter_fhir_id);
CREATE INDEX fhir_vitals_ed_loinc_idx ON fhir_r4.fhir_observation_vitals_ed (loinc_code);

DROP TABLE IF EXISTS fhir_r4.fhir_med_admin_icu CASCADE;
CREATE TABLE fhir_r4.fhir_med_admin_icu (
    fhir_id TEXT NOT NULL,
    patient_fhir_id TEXT NOT NULL,
    encounter_fhir_id TEXT,
    mimic_itemid INTEGER,
    medication_display TEXT,
    category TEXT,
    dose_value DOUBLE PRECISION,
    dose_unit TEXT,
    rate_value DOUBLE PRECISION,
    rate_unit TEXT,
    method TEXT,
    effective_start TIMESTAMPTZ,
    effective_end TIMESTAMPTZ,
    CONSTRAINT fhir_med_admin_icu_pk PRIMARY KEY (fhir_id),
    CONSTRAINT fhir_med_icu_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id),
    CONSTRAINT fhir_med_icu_enc_fk FOREIGN KEY (encounter_fhir_id) REFERENCES fhir_r4.fhir_encounter_icu(fhir_id)
);
COMMENT ON TABLE fhir_r4.fhir_med_admin_icu IS 'FHIR R4 ICU medication administrations mapped from MimicMedicationAdministrationICU.';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.fhir_id IS 'FHIR MedicationAdministration UUID';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.patient_fhir_id IS 'FHIR Patient UUID';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.encounter_fhir_id IS 'FHIR ICU Encounter UUID';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.mimic_itemid IS 'MIMIC-IV d_items itemid';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.medication_display IS 'Medication / fluid display label';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.category IS 'ICU medication administration category';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.dose_value IS 'Delivered dose amount';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.dose_unit IS 'Delivered dose unit';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.rate_value IS 'Infusion rate value';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.rate_unit IS 'Infusion rate unit';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.method IS 'Administration method (e.g. Bolus, Continuous IV)';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.effective_start IS 'Administration start or event timestamp';
COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.effective_end IS 'Administration end timestamp for continuous infusions';
CREATE INDEX fhir_med_icu_patient_idx ON fhir_r4.fhir_med_admin_icu (patient_fhir_id);
CREATE INDEX fhir_med_icu_enc_idx ON fhir_r4.fhir_med_admin_icu (encounter_fhir_id);
CREATE INDEX fhir_med_icu_itemid_idx ON fhir_r4.fhir_med_admin_icu (mimic_itemid);
