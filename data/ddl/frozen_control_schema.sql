--
-- PostgreSQL database dump
--

\restrict ceMjbcbgS2UqSyYtYnSXJmrdIeZT8RrtxcHTuy08BcDCEJSvXBcoA0BamkdI4B6

-- Dumped from database version 17.12 (Debian 17.12-1.pgdg12+1)
-- Dumped by pg_dump version 17.12 (Debian 17.12-1.pgdg12+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: fhir_r4; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA fhir_r4;


--
-- Name: mimiciv_hosp; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA mimiciv_hosp;


--
-- Name: mimiciv_icu; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA mimiciv_icu;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: fhir_condition; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_condition (
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    encounter_fhir_id text,
    code text,
    code_system text,
    display text,
    category text,
    source_profile text
);


--
-- Name: TABLE fhir_condition; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_condition IS 'FHIR R4 diagnoses from inpatient admissions (MimicCondition) and ED visits (MimicConditionED).';


--
-- Name: COLUMN fhir_condition.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.fhir_id IS 'FHIR Condition UUID';


--
-- Name: COLUMN fhir_condition.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_condition.encounter_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.encounter_fhir_id IS 'FHIR Encounter or ED Encounter UUID';


--
-- Name: COLUMN fhir_condition.code; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.code IS 'ICD-9 or ICD-10 diagnosis code';


--
-- Name: COLUMN fhir_condition.code_system; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.code_system IS 'Terminology system URI';


--
-- Name: COLUMN fhir_condition.display; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.display IS 'Diagnosis text description';


--
-- Name: COLUMN fhir_condition.category; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.category IS 'Condition category (e.g. encounter-diagnosis)';


--
-- Name: COLUMN fhir_condition.source_profile; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_condition.source_profile IS 'Source NDJSON file profile (MimicCondition or MimicConditionED)';


--
-- Name: fhir_encounter; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_encounter (
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    mimic_hadm_id integer,
    class_code text,
    status text,
    service_type text,
    admit_source text,
    discharge_disposition text,
    period_start timestamp with time zone,
    period_end timestamp with time zone
);


--
-- Name: TABLE fhir_encounter; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_encounter IS 'FHIR R4 Hospital Encounter mapped to mimiciv_hosp.admissions via mimic_hadm_id.';


--
-- Name: COLUMN fhir_encounter.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.fhir_id IS 'FHIR Encounter resource UUID';


--
-- Name: COLUMN fhir_encounter.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_encounter.mimic_hadm_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.mimic_hadm_id IS 'MIMIC-IV hospital admission ID (hadm_id)';


--
-- Name: COLUMN fhir_encounter.class_code; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.class_code IS 'Encounter class code (AMB, EMER, IMP, ACUTE)';


--
-- Name: COLUMN fhir_encounter.status; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.status IS 'Encounter status';


--
-- Name: COLUMN fhir_encounter.service_type; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.service_type IS 'Hospital clinical service code';


--
-- Name: COLUMN fhir_encounter.admit_source; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.admit_source IS 'Admission source';


--
-- Name: COLUMN fhir_encounter.discharge_disposition; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.discharge_disposition IS 'Discharge disposition';


--
-- Name: COLUMN fhir_encounter.period_start; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.period_start IS 'Hospital encounter start timestamp';


--
-- Name: COLUMN fhir_encounter.period_end; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter.period_end IS 'Hospital encounter end timestamp';


--
-- Name: fhir_encounter_ed; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_encounter_ed (
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    part_of_encounter_fhir_id text,
    mimic_ed_stay_id bigint,
    admit_source text,
    discharge_disposition text,
    period_start timestamp with time zone,
    period_end timestamp with time zone
);


--
-- Name: TABLE fhir_encounter_ed; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_encounter_ed IS 'FHIR R4 Emergency Department visit linked to parent hospital Encounter via part_of_encounter_fhir_id.';


--
-- Name: COLUMN fhir_encounter_ed.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.fhir_id IS 'FHIR ED Encounter UUID';


--
-- Name: COLUMN fhir_encounter_ed.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_encounter_ed.part_of_encounter_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.part_of_encounter_fhir_id IS 'Parent hospital FHIR Encounter UUID (links ED visit to inpatient admission)';


--
-- Name: COLUMN fhir_encounter_ed.mimic_ed_stay_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.mimic_ed_stay_id IS 'MIMIC-IV-ED stay_id';


--
-- Name: COLUMN fhir_encounter_ed.admit_source; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.admit_source IS 'ED arrival transport / admit source';


--
-- Name: COLUMN fhir_encounter_ed.discharge_disposition; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.discharge_disposition IS 'ED disposition (ADMITTED, HOME, etc.)';


--
-- Name: COLUMN fhir_encounter_ed.period_start; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.period_start IS 'ED arrival timestamp';


--
-- Name: COLUMN fhir_encounter_ed.period_end; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_ed.period_end IS 'ED departure timestamp';


--
-- Name: fhir_encounter_icu; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_encounter_icu (
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    part_of_encounter_fhir_id text,
    mimic_stay_id integer,
    period_start timestamp with time zone,
    period_end timestamp with time zone
);


--
-- Name: TABLE fhir_encounter_icu; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_encounter_icu IS 'FHIR R4 ICU Encounter bridged to mimiciv_icu.icustays via mimic_stay_id.';


--
-- Name: COLUMN fhir_encounter_icu.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.fhir_id IS 'FHIR ICU Encounter UUID';


--
-- Name: COLUMN fhir_encounter_icu.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_encounter_icu.part_of_encounter_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.part_of_encounter_fhir_id IS 'Parent hospital FHIR Encounter UUID';


--
-- Name: COLUMN fhir_encounter_icu.mimic_stay_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.mimic_stay_id IS 'MIMIC-IV ICU stay_id';


--
-- Name: COLUMN fhir_encounter_icu.period_start; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.period_start IS 'ICU encounter start timestamp';


--
-- Name: COLUMN fhir_encounter_icu.period_end; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_encounter_icu.period_end IS 'ICU encounter end timestamp';


--
-- Name: fhir_med_admin_icu; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_med_admin_icu (
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    encounter_fhir_id text,
    mimic_itemid integer,
    medication_display text,
    category text,
    dose_value double precision,
    dose_unit text,
    rate_value double precision,
    rate_unit text,
    method text,
    effective_start timestamp with time zone,
    effective_end timestamp with time zone
);


--
-- Name: TABLE fhir_med_admin_icu; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_med_admin_icu IS 'FHIR R4 ICU medication administrations mapped from MimicMedicationAdministrationICU.';


--
-- Name: COLUMN fhir_med_admin_icu.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.fhir_id IS 'FHIR MedicationAdministration UUID';


--
-- Name: COLUMN fhir_med_admin_icu.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_med_admin_icu.encounter_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.encounter_fhir_id IS 'FHIR ICU Encounter UUID';


--
-- Name: COLUMN fhir_med_admin_icu.mimic_itemid; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.mimic_itemid IS 'MIMIC-IV d_items itemid';


--
-- Name: COLUMN fhir_med_admin_icu.medication_display; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.medication_display IS 'Medication / fluid display label';


--
-- Name: COLUMN fhir_med_admin_icu.category; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.category IS 'ICU medication administration category';


--
-- Name: COLUMN fhir_med_admin_icu.dose_value; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.dose_value IS 'Delivered dose amount';


--
-- Name: COLUMN fhir_med_admin_icu.dose_unit; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.dose_unit IS 'Delivered dose unit';


--
-- Name: COLUMN fhir_med_admin_icu.rate_value; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.rate_value IS 'Infusion rate value';


--
-- Name: COLUMN fhir_med_admin_icu.rate_unit; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.rate_unit IS 'Infusion rate unit';


--
-- Name: COLUMN fhir_med_admin_icu.method; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.method IS 'Administration method (e.g. Bolus, Continuous IV)';


--
-- Name: COLUMN fhir_med_admin_icu.effective_start; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.effective_start IS 'Administration start or event timestamp';


--
-- Name: COLUMN fhir_med_admin_icu.effective_end; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_med_admin_icu.effective_end IS 'Administration end timestamp for continuous infusions';


--
-- Name: fhir_observation_vitals_ed; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_observation_vitals_ed (
    obs_row_id text NOT NULL,
    fhir_id text NOT NULL,
    patient_fhir_id text NOT NULL,
    encounter_fhir_id text,
    loinc_code text,
    display text,
    value_num double precision,
    value_string text,
    unit text,
    effective_datetime timestamp with time zone
);


--
-- Name: TABLE fhir_observation_vitals_ed; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_observation_vitals_ed IS 'FHIR R4 ED vital signs flattened with blood pressure panels (85354-9) exploded into systolic (8480-6) and diastolic (8462-4) rows.';


--
-- Name: COLUMN fhir_observation_vitals_ed.obs_row_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.obs_row_id IS 'Deterministic flattened row ID (<fhir_id>:<component_index>)';


--
-- Name: COLUMN fhir_observation_vitals_ed.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.fhir_id IS 'Source FHIR Observation UUID';


--
-- Name: COLUMN fhir_observation_vitals_ed.patient_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.patient_fhir_id IS 'FHIR Patient UUID';


--
-- Name: COLUMN fhir_observation_vitals_ed.encounter_fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.encounter_fhir_id IS 'FHIR ED Encounter UUID';


--
-- Name: COLUMN fhir_observation_vitals_ed.loinc_code; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.loinc_code IS 'LOINC code (e.g. 8867-4 Heart rate, 8480-6 Systolic BP, 8462-4 Diastolic BP, 2708-6 SpO2)';


--
-- Name: COLUMN fhir_observation_vitals_ed.display; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.display IS 'Vital sign LOINC display name';


--
-- Name: COLUMN fhir_observation_vitals_ed.value_num; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.value_num IS 'Numeric vital sign measurement';


--
-- Name: COLUMN fhir_observation_vitals_ed.value_string; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.value_string IS 'Non-numeric vital sign value if present';


--
-- Name: COLUMN fhir_observation_vitals_ed.unit; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.unit IS 'Measurement unit';


--
-- Name: COLUMN fhir_observation_vitals_ed.effective_datetime; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_observation_vitals_ed.effective_datetime IS 'Timestamp of vital sign observation in ED';


--
-- Name: fhir_patient; Type: TABLE; Schema: fhir_r4; Owner: -
--

CREATE TABLE fhir_r4.fhir_patient (
    fhir_id text NOT NULL,
    mimic_subject_id integer NOT NULL,
    gender text,
    birth_date date,
    race text,
    ethnicity text,
    birth_sex text,
    marital_status text,
    language text
);


--
-- Name: TABLE fhir_patient; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON TABLE fhir_r4.fhir_patient IS 'FHIR R4 Patient demographics reconciled 1:1 with mimiciv_hosp.patients via mimic_subject_id.';


--
-- Name: COLUMN fhir_patient.fhir_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.fhir_id IS 'FHIR Patient resource UUID';


--
-- Name: COLUMN fhir_patient.mimic_subject_id; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.mimic_subject_id IS 'MIMIC-IV subject_id linking FHIR Patient to mimiciv_hosp.patients';


--
-- Name: COLUMN fhir_patient.gender; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.gender IS 'Administrative gender';


--
-- Name: COLUMN fhir_patient.birth_date; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.birth_date IS 'De-identified anchor birth date';


--
-- Name: COLUMN fhir_patient.race; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.race IS 'US Core Race text';


--
-- Name: COLUMN fhir_patient.ethnicity; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.ethnicity IS 'US Core Ethnicity text';


--
-- Name: COLUMN fhir_patient.birth_sex; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.birth_sex IS 'US Core Birth Sex code';


--
-- Name: COLUMN fhir_patient.marital_status; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.marital_status IS 'Marital status code';


--
-- Name: COLUMN fhir_patient.language; Type: COMMENT; Schema: fhir_r4; Owner: -
--

COMMENT ON COLUMN fhir_r4.fhir_patient.language IS 'Primary communication language code';


--
-- Name: admissions; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.admissions (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    admittime timestamp without time zone NOT NULL,
    dischtime timestamp without time zone,
    deathtime timestamp without time zone,
    admission_type character varying(40) NOT NULL,
    admit_provider_id character varying(10),
    admission_location character varying(60),
    discharge_location character varying(60),
    insurance character varying(255),
    language character varying(25),
    marital_status character varying(30),
    race character varying(80),
    edregtime timestamp without time zone,
    edouttime timestamp without time zone,
    hospital_expire_flag smallint
);


--
-- Name: d_hcpcs; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.d_hcpcs (
    code character(5) NOT NULL,
    category smallint,
    long_description text,
    short_description character varying(180)
);


--
-- Name: d_icd_diagnoses; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.d_icd_diagnoses (
    icd_code character(7) NOT NULL,
    icd_version smallint NOT NULL,
    long_title character varying(255)
);


--
-- Name: d_icd_procedures; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.d_icd_procedures (
    icd_code character(7) NOT NULL,
    icd_version smallint NOT NULL,
    long_title character varying(222)
);


--
-- Name: d_labitems; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.d_labitems (
    itemid integer NOT NULL,
    label character varying(50),
    fluid character varying(50),
    category character varying(50)
);


--
-- Name: diagnoses_icd; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.diagnoses_icd (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    seq_num integer NOT NULL,
    icd_code character(7),
    icd_version smallint
);


--
-- Name: drgcodes; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.drgcodes (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    drg_type character varying(4),
    drg_code character varying(10) NOT NULL,
    description character varying(195),
    drg_severity smallint,
    drg_mortality smallint
);


--
-- Name: emar; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.emar (
    subject_id integer NOT NULL,
    hadm_id integer,
    emar_id character varying(25) NOT NULL,
    emar_seq integer NOT NULL,
    poe_id character varying(25) NOT NULL,
    pharmacy_id integer,
    enter_provider_id character varying(10),
    charttime timestamp without time zone NOT NULL,
    medication text,
    event_txt character varying(100),
    scheduletime timestamp without time zone,
    storetime timestamp without time zone NOT NULL
);


--
-- Name: emar_detail; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.emar_detail (
    subject_id integer NOT NULL,
    emar_id character varying(25) NOT NULL,
    emar_seq integer NOT NULL,
    parent_field_ordinal character varying(10),
    administration_type character varying(50),
    pharmacy_id integer,
    barcode_type character varying(4),
    reason_for_no_barcode text,
    complete_dose_not_given character varying(5),
    dose_due character varying(100),
    dose_due_unit character varying(50),
    dose_given character varying(255),
    dose_given_unit character varying(50),
    will_remainder_of_dose_be_given character varying(5),
    product_amount_given character varying(30),
    product_unit character varying(30),
    product_code character varying(30),
    product_description character varying(255),
    product_description_other character varying(255),
    prior_infusion_rate character varying(40),
    infusion_rate character varying(40),
    infusion_rate_adjustment character varying(50),
    infusion_rate_adjustment_amount character varying(30),
    infusion_rate_unit character varying(30),
    route character varying(10),
    infusion_complete character varying(1),
    completion_interval character varying(50),
    new_iv_bag_hung character varying(1),
    continued_infusion_in_other_location character varying(1),
    restart_interval character varying(2305),
    side character varying(10),
    site character varying(255),
    non_formulary_visual_verification character varying(1)
);


--
-- Name: hcpcsevents; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.hcpcsevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    chartdate date,
    hcpcs_cd character(5) NOT NULL,
    seq_num integer NOT NULL,
    short_description character varying(180)
);


--
-- Name: labevents; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.labevents (
    labevent_id integer NOT NULL,
    subject_id integer NOT NULL,
    hadm_id integer,
    specimen_id integer NOT NULL,
    itemid integer NOT NULL,
    order_provider_id character varying(10),
    charttime timestamp(0) without time zone,
    storetime timestamp(0) without time zone,
    value character varying(200),
    valuenum double precision,
    valueuom character varying(20),
    ref_range_lower double precision,
    ref_range_upper double precision,
    flag character varying(10),
    priority character varying(7),
    comments text
);


--
-- Name: microbiologyevents; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.microbiologyevents (
    microevent_id integer NOT NULL,
    subject_id integer NOT NULL,
    hadm_id integer,
    micro_specimen_id integer NOT NULL,
    order_provider_id character varying(10),
    chartdate timestamp(0) without time zone NOT NULL,
    charttime timestamp(0) without time zone,
    spec_itemid integer NOT NULL,
    spec_type_desc character varying(100),
    test_seq integer NOT NULL,
    storedate timestamp(0) without time zone,
    storetime timestamp(0) without time zone,
    test_itemid integer,
    test_name character varying(100),
    org_itemid integer,
    org_name character varying(100),
    isolate_num smallint,
    quantity character varying(50),
    ab_itemid integer,
    ab_name character varying(30),
    dilution_text character varying(10),
    dilution_comparison character varying(20),
    dilution_value double precision,
    interpretation character varying(5),
    comments text
);


--
-- Name: omr; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.omr (
    subject_id integer NOT NULL,
    chartdate date NOT NULL,
    seq_num integer NOT NULL,
    result_name character varying(100) NOT NULL,
    result_value text NOT NULL
);


--
-- Name: patients; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.patients (
    subject_id integer NOT NULL,
    gender character varying(1) NOT NULL,
    anchor_age smallint,
    anchor_year smallint NOT NULL,
    anchor_year_group character varying(20) NOT NULL,
    dod date
);


--
-- Name: pharmacy; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.pharmacy (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    poe_id character varying(25),
    starttime timestamp(0) without time zone,
    stoptime timestamp(0) without time zone,
    medication text,
    proc_type character varying(50),
    status character varying(50),
    entertime timestamp(0) without time zone NOT NULL,
    verifiedtime timestamp(0) without time zone,
    route character varying(50),
    frequency character varying(50),
    disp_sched character varying(255),
    infusion_type character varying(15),
    sliding_scale character varying(1),
    lockout_interval character varying(50),
    basal_rate double precision,
    one_hr_max character varying(10),
    doses_per_24_hrs double precision,
    duration double precision,
    duration_interval character varying(50),
    expiration_value integer,
    expiration_unit character varying(50),
    expirationdate timestamp(0) without time zone,
    dispensation character varying(50),
    fill_quantity character varying(50)
);


--
-- Name: poe; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.poe (
    poe_id character varying(25) NOT NULL,
    poe_seq integer NOT NULL,
    subject_id integer NOT NULL,
    hadm_id integer,
    ordertime timestamp without time zone NOT NULL,
    order_type character varying(25) NOT NULL,
    order_subtype character varying(50),
    transaction_type character varying(15),
    discontinue_of_poe_id character varying(25),
    discontinued_by_poe_id character varying(25),
    order_provider_id character varying(10),
    order_status character varying(15)
);


--
-- Name: poe_detail; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.poe_detail (
    poe_id character varying(25) NOT NULL,
    poe_seq integer NOT NULL,
    subject_id integer NOT NULL,
    field_name character varying(255) NOT NULL,
    field_value text
);


--
-- Name: prescriptions; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.prescriptions (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    poe_id character varying(25),
    poe_seq integer,
    order_provider_id character varying(10),
    starttime timestamp(0) without time zone,
    stoptime timestamp(0) without time zone,
    drug_type character varying(10) NOT NULL,
    drug character varying(255) NOT NULL,
    formulary_drug_cd character varying(50),
    gsn character varying(255),
    ndc character varying(25),
    prod_strength character varying(255),
    form_rx character varying(25),
    dose_val_rx character varying(100),
    dose_unit_rx character varying(50),
    form_val_disp character varying(50),
    form_unit_disp character varying(50),
    doses_per_24_hrs double precision,
    route character varying(50)
);


--
-- Name: procedures_icd; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.procedures_icd (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    seq_num integer NOT NULL,
    chartdate date NOT NULL,
    icd_code character varying(7),
    icd_version smallint
);


--
-- Name: provider; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.provider (
    provider_id character varying(10) NOT NULL
);


--
-- Name: services; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.services (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    transfertime timestamp without time zone NOT NULL,
    prev_service character varying(10),
    curr_service character varying(10)
);


--
-- Name: transfers; Type: TABLE; Schema: mimiciv_hosp; Owner: -
--

CREATE TABLE mimiciv_hosp.transfers (
    subject_id integer NOT NULL,
    hadm_id integer,
    transfer_id integer NOT NULL,
    eventtype character varying(10),
    careunit character varying(255),
    intime timestamp without time zone,
    outtime timestamp without time zone
);


--
-- Name: caregiver; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.caregiver (
    caregiver_id integer NOT NULL
);


--
-- Name: chartevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.chartevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    charttime timestamp without time zone NOT NULL,
    storetime timestamp without time zone,
    itemid integer NOT NULL,
    value character varying(200),
    valuenum double precision,
    valueuom character varying(20),
    warning smallint
);


--
-- Name: d_items; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.d_items (
    itemid integer NOT NULL,
    label character varying(100) NOT NULL,
    abbreviation character varying(50) NOT NULL,
    linksto character varying(30) NOT NULL,
    category character varying(50) NOT NULL,
    unitname character varying(50),
    param_type character varying(20) NOT NULL,
    lownormalvalue double precision,
    highnormalvalue double precision
);


--
-- Name: datetimeevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.datetimeevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    charttime timestamp without time zone NOT NULL,
    storetime timestamp without time zone,
    itemid integer NOT NULL,
    value timestamp without time zone NOT NULL,
    valueuom character varying(20) NOT NULL,
    warning smallint
);


--
-- Name: icustays; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.icustays (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer NOT NULL,
    first_careunit character varying(255) NOT NULL,
    last_careunit character varying(255) NOT NULL,
    intime timestamp without time zone NOT NULL,
    outtime timestamp without time zone,
    los double precision
);


--
-- Name: ingredientevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.ingredientevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    starttime timestamp without time zone NOT NULL,
    endtime timestamp without time zone NOT NULL,
    storetime timestamp without time zone,
    itemid integer NOT NULL,
    amount double precision,
    amountuom character varying(20),
    rate double precision,
    rateuom character varying(20),
    orderid integer NOT NULL,
    linkorderid integer,
    statusdescription character varying(20),
    originalamount double precision,
    originalrate double precision
);


--
-- Name: inputevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.inputevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    starttime timestamp without time zone NOT NULL,
    endtime timestamp without time zone NOT NULL,
    storetime timestamp without time zone,
    itemid integer NOT NULL,
    amount double precision,
    amountuom character varying(20),
    rate double precision,
    rateuom character varying(20),
    orderid integer NOT NULL,
    linkorderid integer,
    ordercategoryname character varying(50),
    secondaryordercategoryname character varying(50),
    ordercomponenttypedescription character varying(100),
    ordercategorydescription character varying(50),
    patientweight double precision,
    totalamount double precision,
    totalamountuom character varying(50),
    isopenbag smallint,
    continueinnextdept smallint,
    statusdescription character varying(20),
    originalamount double precision,
    originalrate double precision
);


--
-- Name: outputevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.outputevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    charttime timestamp(0) without time zone NOT NULL,
    storetime timestamp(0) without time zone NOT NULL,
    itemid integer NOT NULL,
    value double precision NOT NULL,
    valueuom character varying(20) NOT NULL
);


--
-- Name: procedureevents; Type: TABLE; Schema: mimiciv_icu; Owner: -
--

CREATE TABLE mimiciv_icu.procedureevents (
    subject_id integer NOT NULL,
    hadm_id integer NOT NULL,
    stay_id integer,
    caregiver_id integer,
    starttime timestamp without time zone NOT NULL,
    endtime timestamp without time zone NOT NULL,
    storetime timestamp without time zone,
    itemid integer NOT NULL,
    value double precision,
    valueuom character varying(20),
    location character varying(100),
    locationcategory character varying(50),
    orderid integer NOT NULL,
    linkorderid integer,
    ordercategoryname character varying(50),
    ordercategorydescription character varying(50),
    patientweight double precision,
    isopenbag smallint,
    continueinnextdept smallint,
    statusdescription character varying(20),
    originalamount double precision,
    originalrate double precision
);


--
-- Name: fhir_condition fhir_condition_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_condition
    ADD CONSTRAINT fhir_condition_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_encounter_ed fhir_encounter_ed_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter_ed
    ADD CONSTRAINT fhir_encounter_ed_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_encounter_icu fhir_encounter_icu_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter_icu
    ADD CONSTRAINT fhir_encounter_icu_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_encounter fhir_encounter_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter
    ADD CONSTRAINT fhir_encounter_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_med_admin_icu fhir_med_admin_icu_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_med_admin_icu
    ADD CONSTRAINT fhir_med_admin_icu_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_observation_vitals_ed fhir_observation_vitals_ed_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_observation_vitals_ed
    ADD CONSTRAINT fhir_observation_vitals_ed_pk PRIMARY KEY (obs_row_id);


--
-- Name: fhir_patient fhir_patient_pk; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_patient
    ADD CONSTRAINT fhir_patient_pk PRIMARY KEY (fhir_id);


--
-- Name: fhir_patient fhir_patient_subject_uq; Type: CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_patient
    ADD CONSTRAINT fhir_patient_subject_uq UNIQUE (mimic_subject_id);


--
-- Name: admissions admissions_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.admissions
    ADD CONSTRAINT admissions_pk PRIMARY KEY (hadm_id);


--
-- Name: d_hcpcs d_hcpcs_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.d_hcpcs
    ADD CONSTRAINT d_hcpcs_pk PRIMARY KEY (code);


--
-- Name: d_icd_diagnoses d_icd_diagnoses_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.d_icd_diagnoses
    ADD CONSTRAINT d_icd_diagnoses_pk PRIMARY KEY (icd_code, icd_version);


--
-- Name: d_icd_procedures d_icd_procedures_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.d_icd_procedures
    ADD CONSTRAINT d_icd_procedures_pk PRIMARY KEY (icd_code, icd_version);


--
-- Name: d_labitems d_labitems_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.d_labitems
    ADD CONSTRAINT d_labitems_pk PRIMARY KEY (itemid);


--
-- Name: diagnoses_icd diagnoses_icd_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.diagnoses_icd
    ADD CONSTRAINT diagnoses_icd_pk PRIMARY KEY (hadm_id, seq_num);


--
-- Name: emar emar_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.emar
    ADD CONSTRAINT emar_pk PRIMARY KEY (emar_id);


--
-- Name: labevents labevents_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.labevents
    ADD CONSTRAINT labevents_pk PRIMARY KEY (labevent_id);


--
-- Name: microbiologyevents microbiologyevents_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.microbiologyevents
    ADD CONSTRAINT microbiologyevents_pk PRIMARY KEY (microevent_id);


--
-- Name: patients patients_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.patients
    ADD CONSTRAINT patients_pk PRIMARY KEY (subject_id);


--
-- Name: pharmacy pharmacy_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.pharmacy
    ADD CONSTRAINT pharmacy_pk PRIMARY KEY (pharmacy_id);


--
-- Name: poe poe_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.poe
    ADD CONSTRAINT poe_pk PRIMARY KEY (poe_id);


--
-- Name: procedures_icd procedures_icd_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.procedures_icd
    ADD CONSTRAINT procedures_icd_pk PRIMARY KEY (hadm_id, seq_num, chartdate);


--
-- Name: provider provider_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.provider
    ADD CONSTRAINT provider_pk PRIMARY KEY (provider_id);


--
-- Name: transfers transfers_pk; Type: CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.transfers
    ADD CONSTRAINT transfers_pk PRIMARY KEY (transfer_id);


--
-- Name: caregiver caregiver_pk; Type: CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.caregiver
    ADD CONSTRAINT caregiver_pk PRIMARY KEY (caregiver_id);


--
-- Name: d_items d_items_pk; Type: CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.d_items
    ADD CONSTRAINT d_items_pk PRIMARY KEY (itemid);


--
-- Name: icustays icustays_pk; Type: CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.icustays
    ADD CONSTRAINT icustays_pk PRIMARY KEY (stay_id);


--
-- Name: fhir_condition_code_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_condition_code_idx ON fhir_r4.fhir_condition USING btree (code);


--
-- Name: fhir_condition_encounter_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_condition_encounter_idx ON fhir_r4.fhir_condition USING btree (encounter_fhir_id);


--
-- Name: fhir_condition_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_condition_patient_idx ON fhir_r4.fhir_condition USING btree (patient_fhir_id);


--
-- Name: fhir_encounter_ed_partof_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_ed_partof_idx ON fhir_r4.fhir_encounter_ed USING btree (part_of_encounter_fhir_id);


--
-- Name: fhir_encounter_ed_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_ed_patient_idx ON fhir_r4.fhir_encounter_ed USING btree (patient_fhir_id);


--
-- Name: fhir_encounter_hadm_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_hadm_idx ON fhir_r4.fhir_encounter USING btree (mimic_hadm_id);


--
-- Name: fhir_encounter_icu_partof_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_icu_partof_idx ON fhir_r4.fhir_encounter_icu USING btree (part_of_encounter_fhir_id);


--
-- Name: fhir_encounter_icu_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_icu_patient_idx ON fhir_r4.fhir_encounter_icu USING btree (patient_fhir_id);


--
-- Name: fhir_encounter_icu_stay_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_icu_stay_idx ON fhir_r4.fhir_encounter_icu USING btree (mimic_stay_id);


--
-- Name: fhir_encounter_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_encounter_patient_idx ON fhir_r4.fhir_encounter USING btree (patient_fhir_id);


--
-- Name: fhir_med_icu_enc_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_med_icu_enc_idx ON fhir_r4.fhir_med_admin_icu USING btree (encounter_fhir_id);


--
-- Name: fhir_med_icu_itemid_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_med_icu_itemid_idx ON fhir_r4.fhir_med_admin_icu USING btree (mimic_itemid);


--
-- Name: fhir_med_icu_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_med_icu_patient_idx ON fhir_r4.fhir_med_admin_icu USING btree (patient_fhir_id);


--
-- Name: fhir_patient_subject_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_patient_subject_idx ON fhir_r4.fhir_patient USING btree (mimic_subject_id);


--
-- Name: fhir_vitals_ed_enc_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_vitals_ed_enc_idx ON fhir_r4.fhir_observation_vitals_ed USING btree (encounter_fhir_id);


--
-- Name: fhir_vitals_ed_loinc_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_vitals_ed_loinc_idx ON fhir_r4.fhir_observation_vitals_ed USING btree (loinc_code);


--
-- Name: fhir_vitals_ed_patient_idx; Type: INDEX; Schema: fhir_r4; Owner: -
--

CREATE INDEX fhir_vitals_ed_patient_idx ON fhir_r4.fhir_observation_vitals_ed USING btree (patient_fhir_id);


--
-- Name: admissions_subject_idx; Type: INDEX; Schema: mimiciv_hosp; Owner: -
--

CREATE INDEX admissions_subject_idx ON mimiciv_hosp.admissions USING btree (subject_id);


--
-- Name: diagnoses_icd_code_idx; Type: INDEX; Schema: mimiciv_hosp; Owner: -
--

CREATE INDEX diagnoses_icd_code_idx ON mimiciv_hosp.diagnoses_icd USING btree (icd_code, icd_version);


--
-- Name: labevents_hadm_idx; Type: INDEX; Schema: mimiciv_hosp; Owner: -
--

CREATE INDEX labevents_hadm_idx ON mimiciv_hosp.labevents USING btree (hadm_id);


--
-- Name: labevents_subject_itemid_idx; Type: INDEX; Schema: mimiciv_hosp; Owner: -
--

CREATE INDEX labevents_subject_itemid_idx ON mimiciv_hosp.labevents USING btree (subject_id, itemid, charttime);


--
-- Name: prescriptions_hadm_idx; Type: INDEX; Schema: mimiciv_hosp; Owner: -
--

CREATE INDEX prescriptions_hadm_idx ON mimiciv_hosp.prescriptions USING btree (hadm_id);


--
-- Name: chartevents_stay_itemid_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX chartevents_stay_itemid_idx ON mimiciv_icu.chartevents USING btree (stay_id, itemid, charttime);


--
-- Name: icustays_hadm_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX icustays_hadm_idx ON mimiciv_icu.icustays USING btree (hadm_id);


--
-- Name: icustays_subject_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX icustays_subject_idx ON mimiciv_icu.icustays USING btree (subject_id);


--
-- Name: inputevents_stay_itemid_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX inputevents_stay_itemid_idx ON mimiciv_icu.inputevents USING btree (stay_id, itemid, starttime);


--
-- Name: outputevents_stay_itemid_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX outputevents_stay_itemid_idx ON mimiciv_icu.outputevents USING btree (stay_id, itemid, charttime);


--
-- Name: procedureevents_stay_itemid_idx; Type: INDEX; Schema: mimiciv_icu; Owner: -
--

CREATE INDEX procedureevents_stay_itemid_idx ON mimiciv_icu.procedureevents USING btree (stay_id, itemid, starttime);


--
-- Name: fhir_condition fhir_condition_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_condition
    ADD CONSTRAINT fhir_condition_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: fhir_encounter_ed fhir_encounter_ed_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter_ed
    ADD CONSTRAINT fhir_encounter_ed_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: fhir_encounter fhir_encounter_hadm_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter
    ADD CONSTRAINT fhir_encounter_hadm_fk FOREIGN KEY (mimic_hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: fhir_encounter_icu fhir_encounter_icu_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter_icu
    ADD CONSTRAINT fhir_encounter_icu_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: fhir_encounter_icu fhir_encounter_icu_stay_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter_icu
    ADD CONSTRAINT fhir_encounter_icu_stay_fk FOREIGN KEY (mimic_stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: fhir_encounter fhir_encounter_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_encounter
    ADD CONSTRAINT fhir_encounter_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: fhir_med_admin_icu fhir_med_icu_enc_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_med_admin_icu
    ADD CONSTRAINT fhir_med_icu_enc_fk FOREIGN KEY (encounter_fhir_id) REFERENCES fhir_r4.fhir_encounter_icu(fhir_id);


--
-- Name: fhir_med_admin_icu fhir_med_icu_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_med_admin_icu
    ADD CONSTRAINT fhir_med_icu_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: fhir_patient fhir_patient_mimic_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_patient
    ADD CONSTRAINT fhir_patient_mimic_fk FOREIGN KEY (mimic_subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: fhir_observation_vitals_ed fhir_vitals_ed_enc_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_observation_vitals_ed
    ADD CONSTRAINT fhir_vitals_ed_enc_fk FOREIGN KEY (encounter_fhir_id) REFERENCES fhir_r4.fhir_encounter_ed(fhir_id);


--
-- Name: fhir_observation_vitals_ed fhir_vitals_ed_patient_fk; Type: FK CONSTRAINT; Schema: fhir_r4; Owner: -
--

ALTER TABLE ONLY fhir_r4.fhir_observation_vitals_ed
    ADD CONSTRAINT fhir_vitals_ed_patient_fk FOREIGN KEY (patient_fhir_id) REFERENCES fhir_r4.fhir_patient(fhir_id);


--
-- Name: admissions admissions_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.admissions
    ADD CONSTRAINT admissions_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: diagnoses_icd diagnoses_icd_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.diagnoses_icd
    ADD CONSTRAINT diagnoses_icd_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: diagnoses_icd diagnoses_icd_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.diagnoses_icd
    ADD CONSTRAINT diagnoses_icd_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: drgcodes drgcodes_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.drgcodes
    ADD CONSTRAINT drgcodes_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: drgcodes drgcodes_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.drgcodes
    ADD CONSTRAINT drgcodes_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: emar emar_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.emar
    ADD CONSTRAINT emar_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: emar_detail emar_detail_emar_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.emar_detail
    ADD CONSTRAINT emar_detail_emar_fk FOREIGN KEY (emar_id) REFERENCES mimiciv_hosp.emar(emar_id);


--
-- Name: emar_detail emar_detail_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.emar_detail
    ADD CONSTRAINT emar_detail_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: emar emar_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.emar
    ADD CONSTRAINT emar_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: hcpcsevents hcpcsevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.hcpcsevents
    ADD CONSTRAINT hcpcsevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: hcpcsevents hcpcsevents_d_hcpcs_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.hcpcsevents
    ADD CONSTRAINT hcpcsevents_d_hcpcs_fk FOREIGN KEY (hcpcs_cd) REFERENCES mimiciv_hosp.d_hcpcs(code);


--
-- Name: hcpcsevents hcpcsevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.hcpcsevents
    ADD CONSTRAINT hcpcsevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: labevents labevents_d_labitems_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.labevents
    ADD CONSTRAINT labevents_d_labitems_fk FOREIGN KEY (itemid) REFERENCES mimiciv_hosp.d_labitems(itemid);


--
-- Name: labevents labevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.labevents
    ADD CONSTRAINT labevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: microbiologyevents microbiologyevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.microbiologyevents
    ADD CONSTRAINT microbiologyevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: microbiologyevents microbiologyevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.microbiologyevents
    ADD CONSTRAINT microbiologyevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: omr omr_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.omr
    ADD CONSTRAINT omr_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: pharmacy pharmacy_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.pharmacy
    ADD CONSTRAINT pharmacy_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: pharmacy pharmacy_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.pharmacy
    ADD CONSTRAINT pharmacy_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: poe poe_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.poe
    ADD CONSTRAINT poe_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: poe_detail poe_detail_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.poe_detail
    ADD CONSTRAINT poe_detail_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: poe_detail poe_detail_poe_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.poe_detail
    ADD CONSTRAINT poe_detail_poe_fk FOREIGN KEY (poe_id) REFERENCES mimiciv_hosp.poe(poe_id);


--
-- Name: poe poe_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.poe
    ADD CONSTRAINT poe_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: prescriptions prescriptions_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.prescriptions
    ADD CONSTRAINT prescriptions_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: prescriptions prescriptions_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.prescriptions
    ADD CONSTRAINT prescriptions_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: procedures_icd procedures_icd_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.procedures_icd
    ADD CONSTRAINT procedures_icd_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: procedures_icd procedures_icd_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.procedures_icd
    ADD CONSTRAINT procedures_icd_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: services services_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.services
    ADD CONSTRAINT services_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: services services_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.services
    ADD CONSTRAINT services_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: transfers transfers_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.transfers
    ADD CONSTRAINT transfers_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: transfers transfers_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_hosp; Owner: -
--

ALTER TABLE ONLY mimiciv_hosp.transfers
    ADD CONSTRAINT transfers_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: chartevents chartevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.chartevents
    ADD CONSTRAINT chartevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: chartevents chartevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.chartevents
    ADD CONSTRAINT chartevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: chartevents chartevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.chartevents
    ADD CONSTRAINT chartevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: chartevents chartevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.chartevents
    ADD CONSTRAINT chartevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: datetimeevents datetimeevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.datetimeevents
    ADD CONSTRAINT datetimeevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: datetimeevents datetimeevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.datetimeevents
    ADD CONSTRAINT datetimeevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: datetimeevents datetimeevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.datetimeevents
    ADD CONSTRAINT datetimeevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: datetimeevents datetimeevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.datetimeevents
    ADD CONSTRAINT datetimeevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: icustays icustays_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.icustays
    ADD CONSTRAINT icustays_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: icustays icustays_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.icustays
    ADD CONSTRAINT icustays_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: ingredientevents ingredientevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.ingredientevents
    ADD CONSTRAINT ingredientevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: ingredientevents ingredientevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.ingredientevents
    ADD CONSTRAINT ingredientevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: ingredientevents ingredientevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.ingredientevents
    ADD CONSTRAINT ingredientevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: ingredientevents ingredientevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.ingredientevents
    ADD CONSTRAINT ingredientevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: inputevents inputevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.inputevents
    ADD CONSTRAINT inputevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: inputevents inputevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.inputevents
    ADD CONSTRAINT inputevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: inputevents inputevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.inputevents
    ADD CONSTRAINT inputevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: inputevents inputevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.inputevents
    ADD CONSTRAINT inputevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: outputevents outputevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.outputevents
    ADD CONSTRAINT outputevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: outputevents outputevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.outputevents
    ADD CONSTRAINT outputevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: outputevents outputevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.outputevents
    ADD CONSTRAINT outputevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: outputevents outputevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.outputevents
    ADD CONSTRAINT outputevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- Name: procedureevents procedureevents_admissions_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.procedureevents
    ADD CONSTRAINT procedureevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions(hadm_id);


--
-- Name: procedureevents procedureevents_d_items_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.procedureevents
    ADD CONSTRAINT procedureevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items(itemid);


--
-- Name: procedureevents procedureevents_icustays_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.procedureevents
    ADD CONSTRAINT procedureevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays(stay_id);


--
-- Name: procedureevents procedureevents_patients_fk; Type: FK CONSTRAINT; Schema: mimiciv_icu; Owner: -
--

ALTER TABLE ONLY mimiciv_icu.procedureevents
    ADD CONSTRAINT procedureevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients(subject_id);


--
-- PostgreSQL database dump complete
--

\unrestrict ceMjbcbgS2UqSyYtYnSXJmrdIeZT8RrtxcHTuy08BcDCEJSvXBcoA0BamkdI4B6

