-- MIMIC-IV Clinical Database Demo v2.2 (hosp schema) for PostgreSQL 17
-- Verified column-for-column against physionet.org/files/mimic-iv-demo/2.2/hosp/*.csv.gz

CREATE SCHEMA IF NOT EXISTS mimiciv_hosp;

DROP TABLE IF EXISTS mimiciv_hosp.patients CASCADE;
CREATE TABLE mimiciv_hosp.patients (
    subject_id INTEGER NOT NULL,
    gender VARCHAR(1) NOT NULL,
    anchor_age SMALLINT,
    anchor_year SMALLINT NOT NULL,
    anchor_year_group VARCHAR(20) NOT NULL,
    dod DATE,
    CONSTRAINT patients_pk PRIMARY KEY (subject_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.admissions CASCADE;
CREATE TABLE mimiciv_hosp.admissions (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    admittime TIMESTAMP NOT NULL,
    dischtime TIMESTAMP,
    deathtime TIMESTAMP,
    admission_type VARCHAR(40) NOT NULL,
    admit_provider_id VARCHAR(10),
    admission_location VARCHAR(60),
    discharge_location VARCHAR(60),
    insurance VARCHAR(255),
    language VARCHAR(25),
    marital_status VARCHAR(30),
    race VARCHAR(80),
    edregtime TIMESTAMP,
    edouttime TIMESTAMP,
    hospital_expire_flag SMALLINT,
    CONSTRAINT admissions_pk PRIMARY KEY (hadm_id),
    CONSTRAINT admissions_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id)
);
CREATE INDEX admissions_subject_idx ON mimiciv_hosp.admissions (subject_id);

DROP TABLE IF EXISTS mimiciv_hosp.d_hcpcs CASCADE;
CREATE TABLE mimiciv_hosp.d_hcpcs (
    code CHAR(5) NOT NULL,
    category SMALLINT,
    long_description TEXT,
    short_description VARCHAR(180),
    CONSTRAINT d_hcpcs_pk PRIMARY KEY (code)
);

DROP TABLE IF EXISTS mimiciv_hosp.d_icd_diagnoses CASCADE;
CREATE TABLE mimiciv_hosp.d_icd_diagnoses (
    icd_code CHAR(7) NOT NULL,
    icd_version SMALLINT NOT NULL,
    long_title VARCHAR(255),
    CONSTRAINT d_icd_diagnoses_pk PRIMARY KEY (icd_code, icd_version)
);

DROP TABLE IF EXISTS mimiciv_hosp.d_icd_procedures CASCADE;
CREATE TABLE mimiciv_hosp.d_icd_procedures (
    icd_code CHAR(7) NOT NULL,
    icd_version SMALLINT NOT NULL,
    long_title VARCHAR(222),
    CONSTRAINT d_icd_procedures_pk PRIMARY KEY (icd_code, icd_version)
);

DROP TABLE IF EXISTS mimiciv_hosp.d_labitems CASCADE;
CREATE TABLE mimiciv_hosp.d_labitems (
    itemid INTEGER NOT NULL,
    label VARCHAR(50),
    fluid VARCHAR(50),
    category VARCHAR(50),
    CONSTRAINT d_labitems_pk PRIMARY KEY (itemid)
);

DROP TABLE IF EXISTS mimiciv_hosp.provider CASCADE;
CREATE TABLE mimiciv_hosp.provider (
    provider_id VARCHAR(10) NOT NULL,
    CONSTRAINT provider_pk PRIMARY KEY (provider_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.diagnoses_icd CASCADE;
CREATE TABLE mimiciv_hosp.diagnoses_icd (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    seq_num INTEGER NOT NULL,
    icd_code CHAR(7),
    icd_version SMALLINT,
    CONSTRAINT diagnoses_icd_pk PRIMARY KEY (hadm_id, seq_num),
    CONSTRAINT diagnoses_icd_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT diagnoses_icd_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);
CREATE INDEX diagnoses_icd_code_idx ON mimiciv_hosp.diagnoses_icd (icd_code, icd_version);

DROP TABLE IF EXISTS mimiciv_hosp.drgcodes CASCADE;
CREATE TABLE mimiciv_hosp.drgcodes (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    drg_type VARCHAR(4),
    drg_code VARCHAR(10) NOT NULL,
    description VARCHAR(195),
    drg_severity SMALLINT,
    drg_mortality SMALLINT,
    CONSTRAINT drgcodes_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT drgcodes_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.poe CASCADE;
CREATE TABLE mimiciv_hosp.poe (
    poe_id VARCHAR(25) NOT NULL,
    poe_seq INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER,
    ordertime TIMESTAMP NOT NULL,
    order_type VARCHAR(25) NOT NULL,
    order_subtype VARCHAR(50),
    transaction_type VARCHAR(15),
    discontinue_of_poe_id VARCHAR(25),
    discontinued_by_poe_id VARCHAR(25),
    order_provider_id VARCHAR(10),
    order_status VARCHAR(15),
    CONSTRAINT poe_pk PRIMARY KEY (poe_id),
    CONSTRAINT poe_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT poe_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.poe_detail CASCADE;
CREATE TABLE mimiciv_hosp.poe_detail (
    poe_id VARCHAR(25) NOT NULL,
    poe_seq INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    field_name VARCHAR(255) NOT NULL,
    field_value TEXT,
    CONSTRAINT poe_detail_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT poe_detail_poe_fk FOREIGN KEY (poe_id) REFERENCES mimiciv_hosp.poe (poe_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.emar CASCADE;
CREATE TABLE mimiciv_hosp.emar (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER,
    emar_id VARCHAR(25) NOT NULL,
    emar_seq INTEGER NOT NULL,
    poe_id VARCHAR(25) NOT NULL,
    pharmacy_id INTEGER,
    enter_provider_id VARCHAR(10),
    charttime TIMESTAMP NOT NULL,
    medication TEXT,
    event_txt VARCHAR(100),
    scheduletime TIMESTAMP,
    storetime TIMESTAMP NOT NULL,
    CONSTRAINT emar_pk PRIMARY KEY (emar_id),
    CONSTRAINT emar_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT emar_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.emar_detail CASCADE;
CREATE TABLE mimiciv_hosp.emar_detail (
    subject_id INTEGER NOT NULL,
    emar_id VARCHAR(25) NOT NULL,
    emar_seq INTEGER NOT NULL,
    parent_field_ordinal VARCHAR(10),
    administration_type VARCHAR(50),
    pharmacy_id INTEGER,
    barcode_type VARCHAR(4),
    reason_for_no_barcode TEXT,
    complete_dose_not_given VARCHAR(5),
    dose_due VARCHAR(100),
    dose_due_unit VARCHAR(50),
    dose_given VARCHAR(255),
    dose_given_unit VARCHAR(50),
    will_remainder_of_dose_be_given VARCHAR(5),
    product_amount_given VARCHAR(30),
    product_unit VARCHAR(30),
    product_code VARCHAR(30),
    product_description VARCHAR(255),
    product_description_other VARCHAR(255),
    prior_infusion_rate VARCHAR(40),
    infusion_rate VARCHAR(40),
    infusion_rate_adjustment VARCHAR(50),
    infusion_rate_adjustment_amount VARCHAR(30),
    infusion_rate_unit VARCHAR(30),
    route VARCHAR(10),
    infusion_complete VARCHAR(1),
    completion_interval VARCHAR(50),
    new_iv_bag_hung VARCHAR(1),
    continued_infusion_in_other_location VARCHAR(1),
    restart_interval VARCHAR(2305),
    side VARCHAR(10),
    site VARCHAR(255),
    non_formulary_visual_verification VARCHAR(1),
    CONSTRAINT emar_detail_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT emar_detail_emar_fk FOREIGN KEY (emar_id) REFERENCES mimiciv_hosp.emar (emar_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.hcpcsevents CASCADE;
CREATE TABLE mimiciv_hosp.hcpcsevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    chartdate DATE,
    hcpcs_cd CHAR(5) NOT NULL,
    seq_num INTEGER NOT NULL,
    short_description VARCHAR(180),
    CONSTRAINT hcpcsevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT hcpcsevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT hcpcsevents_d_hcpcs_fk FOREIGN KEY (hcpcs_cd) REFERENCES mimiciv_hosp.d_hcpcs (code)
);

DROP TABLE IF EXISTS mimiciv_hosp.labevents CASCADE;
CREATE TABLE mimiciv_hosp.labevents (
    labevent_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER,
    specimen_id INTEGER NOT NULL,
    itemid INTEGER NOT NULL,
    order_provider_id VARCHAR(10),
    charttime TIMESTAMP(0),
    storetime TIMESTAMP(0),
    value VARCHAR(200),
    valuenum DOUBLE PRECISION,
    valueuom VARCHAR(20),
    ref_range_lower DOUBLE PRECISION,
    ref_range_upper DOUBLE PRECISION,
    flag VARCHAR(10),
    priority VARCHAR(7),
    comments TEXT,
    CONSTRAINT labevents_pk PRIMARY KEY (labevent_id),
    CONSTRAINT labevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT labevents_d_labitems_fk FOREIGN KEY (itemid) REFERENCES mimiciv_hosp.d_labitems (itemid)
);
CREATE INDEX labevents_subject_itemid_idx ON mimiciv_hosp.labevents (subject_id, itemid, charttime);
CREATE INDEX labevents_hadm_idx ON mimiciv_hosp.labevents (hadm_id);

DROP TABLE IF EXISTS mimiciv_hosp.microbiologyevents CASCADE;
CREATE TABLE mimiciv_hosp.microbiologyevents (
    microevent_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER,
    micro_specimen_id INTEGER NOT NULL,
    order_provider_id VARCHAR(10),
    chartdate TIMESTAMP(0) NOT NULL,
    charttime TIMESTAMP(0),
    spec_itemid INTEGER NOT NULL,
    spec_type_desc VARCHAR(100),
    test_seq INTEGER NOT NULL,
    storedate TIMESTAMP(0),
    storetime TIMESTAMP(0),
    test_itemid INTEGER,
    test_name VARCHAR(100),
    org_itemid INTEGER,
    org_name VARCHAR(100),
    isolate_num SMALLINT,
    quantity VARCHAR(50),
    ab_itemid INTEGER,
    ab_name VARCHAR(30),
    dilution_text VARCHAR(10),
    dilution_comparison VARCHAR(20),
    dilution_value DOUBLE PRECISION,
    interpretation VARCHAR(5),
    comments TEXT,
    CONSTRAINT microbiologyevents_pk PRIMARY KEY (microevent_id),
    CONSTRAINT microbiologyevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT microbiologyevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.omr CASCADE;
CREATE TABLE mimiciv_hosp.omr (
    subject_id INTEGER NOT NULL,
    chartdate DATE NOT NULL,
    seq_num INTEGER NOT NULL,
    result_name VARCHAR(100) NOT NULL,
    result_value TEXT NOT NULL,
    CONSTRAINT omr_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.pharmacy CASCADE;
CREATE TABLE mimiciv_hosp.pharmacy (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    pharmacy_id INTEGER NOT NULL,
    poe_id VARCHAR(25),
    starttime TIMESTAMP(0),
    stoptime TIMESTAMP(0),
    medication TEXT,
    proc_type VARCHAR(50),
    status VARCHAR(50),
    entertime TIMESTAMP(0) NOT NULL,
    verifiedtime TIMESTAMP(0),
    route VARCHAR(50),
    frequency VARCHAR(50),
    disp_sched VARCHAR(255),
    infusion_type VARCHAR(15),
    sliding_scale VARCHAR(1),
    lockout_interval VARCHAR(50),
    basal_rate DOUBLE PRECISION,
    one_hr_max VARCHAR(10),
    doses_per_24_hrs DOUBLE PRECISION,
    duration DOUBLE PRECISION,
    duration_interval VARCHAR(50),
    expiration_value INTEGER,
    expiration_unit VARCHAR(50),
    expirationdate TIMESTAMP(0),
    dispensation VARCHAR(50),
    fill_quantity VARCHAR(50),
    CONSTRAINT pharmacy_pk PRIMARY KEY (pharmacy_id),
    CONSTRAINT pharmacy_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT pharmacy_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.prescriptions CASCADE;
CREATE TABLE mimiciv_hosp.prescriptions (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    pharmacy_id INTEGER NOT NULL,
    poe_id VARCHAR(25),
    poe_seq INTEGER,
    order_provider_id VARCHAR(10),
    starttime TIMESTAMP(0),
    stoptime TIMESTAMP(0),
    drug_type VARCHAR(10) NOT NULL,
    drug VARCHAR(255) NOT NULL,
    formulary_drug_cd VARCHAR(50),
    gsn VARCHAR(255),
    ndc VARCHAR(25),
    prod_strength VARCHAR(255),
    form_rx VARCHAR(25),
    dose_val_rx VARCHAR(100),
    dose_unit_rx VARCHAR(50),
    form_val_disp VARCHAR(50),
    form_unit_disp VARCHAR(50),
    doses_per_24_hrs DOUBLE PRECISION,
    route VARCHAR(50),
    CONSTRAINT prescriptions_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT prescriptions_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);
CREATE INDEX prescriptions_hadm_idx ON mimiciv_hosp.prescriptions (hadm_id);

DROP TABLE IF EXISTS mimiciv_hosp.procedures_icd CASCADE;
CREATE TABLE mimiciv_hosp.procedures_icd (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    seq_num INTEGER NOT NULL,
    chartdate DATE NOT NULL,
    icd_code VARCHAR(7),
    icd_version SMALLINT,
    CONSTRAINT procedures_icd_pk PRIMARY KEY (hadm_id, seq_num, chartdate),
    CONSTRAINT procedures_icd_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT procedures_icd_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.services CASCADE;
CREATE TABLE mimiciv_hosp.services (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    transfertime TIMESTAMP NOT NULL,
    prev_service VARCHAR(10),
    curr_service VARCHAR(10),
    CONSTRAINT services_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT services_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);

DROP TABLE IF EXISTS mimiciv_hosp.transfers CASCADE;
CREATE TABLE mimiciv_hosp.transfers (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER,
    transfer_id INTEGER NOT NULL,
    eventtype VARCHAR(10),
    careunit VARCHAR(255),
    intime TIMESTAMP,
    outtime TIMESTAMP,
    CONSTRAINT transfers_pk PRIMARY KEY (transfer_id),
    CONSTRAINT transfers_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT transfers_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);
