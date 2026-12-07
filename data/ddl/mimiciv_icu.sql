-- MIMIC-IV Clinical Database Demo v2.2 (icu schema) for PostgreSQL 17
-- Verified column-for-column against physionet.org/files/mimic-iv-demo/2.2/icu/*.csv.gz

CREATE SCHEMA IF NOT EXISTS mimiciv_icu;

DROP TABLE IF EXISTS mimiciv_icu.caregiver CASCADE;
CREATE TABLE mimiciv_icu.caregiver (
    caregiver_id INTEGER NOT NULL,
    CONSTRAINT caregiver_pk PRIMARY KEY (caregiver_id)
);

DROP TABLE IF EXISTS mimiciv_icu.d_items CASCADE;
CREATE TABLE mimiciv_icu.d_items (
    itemid INTEGER NOT NULL,
    label VARCHAR(100) NOT NULL,
    abbreviation VARCHAR(50) NOT NULL,
    linksto VARCHAR(30) NOT NULL,
    category VARCHAR(50) NOT NULL,
    unitname VARCHAR(50),
    param_type VARCHAR(20) NOT NULL,
    lownormalvalue DOUBLE PRECISION,
    highnormalvalue DOUBLE PRECISION,
    CONSTRAINT d_items_pk PRIMARY KEY (itemid)
);

DROP TABLE IF EXISTS mimiciv_icu.icustays CASCADE;
CREATE TABLE mimiciv_icu.icustays (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER NOT NULL,
    first_careunit VARCHAR(255) NOT NULL,
    last_careunit VARCHAR(255) NOT NULL,
    intime TIMESTAMP NOT NULL,
    outtime TIMESTAMP,
    los DOUBLE PRECISION,
    CONSTRAINT icustays_pk PRIMARY KEY (stay_id),
    CONSTRAINT icustays_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT icustays_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id)
);
CREATE INDEX icustays_hadm_idx ON mimiciv_icu.icustays (hadm_id);
CREATE INDEX icustays_subject_idx ON mimiciv_icu.icustays (subject_id);

DROP TABLE IF EXISTS mimiciv_icu.chartevents CASCADE;
CREATE TABLE mimiciv_icu.chartevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    charttime TIMESTAMP NOT NULL,
    storetime TIMESTAMP,
    itemid INTEGER NOT NULL,
    value VARCHAR(200),
    valuenum DOUBLE PRECISION,
    valueuom VARCHAR(20),
    warning SMALLINT,
    CONSTRAINT chartevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT chartevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT chartevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT chartevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);
CREATE INDEX chartevents_stay_itemid_idx ON mimiciv_icu.chartevents (stay_id, itemid, charttime);

DROP TABLE IF EXISTS mimiciv_icu.datetimeevents CASCADE;
CREATE TABLE mimiciv_icu.datetimeevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    charttime TIMESTAMP NOT NULL,
    storetime TIMESTAMP,
    itemid INTEGER NOT NULL,
    value TIMESTAMP NOT NULL,
    valueuom VARCHAR(20) NOT NULL,
    warning SMALLINT,
    CONSTRAINT datetimeevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT datetimeevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT datetimeevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT datetimeevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);

DROP TABLE IF EXISTS mimiciv_icu.ingredientevents CASCADE;
CREATE TABLE mimiciv_icu.ingredientevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    starttime TIMESTAMP NOT NULL,
    endtime TIMESTAMP NOT NULL,
    storetime TIMESTAMP,
    itemid INTEGER NOT NULL,
    amount DOUBLE PRECISION,
    amountuom VARCHAR(20),
    rate DOUBLE PRECISION,
    rateuom VARCHAR(20),
    orderid INTEGER NOT NULL,
    linkorderid INTEGER,
    statusdescription VARCHAR(20),
    originalamount DOUBLE PRECISION,
    originalrate DOUBLE PRECISION,
    CONSTRAINT ingredientevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT ingredientevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT ingredientevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT ingredientevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);

DROP TABLE IF EXISTS mimiciv_icu.inputevents CASCADE;
CREATE TABLE mimiciv_icu.inputevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    starttime TIMESTAMP NOT NULL,
    endtime TIMESTAMP NOT NULL,
    storetime TIMESTAMP,
    itemid INTEGER NOT NULL,
    amount DOUBLE PRECISION,
    amountuom VARCHAR(20),
    rate DOUBLE PRECISION,
    rateuom VARCHAR(20),
    orderid INTEGER NOT NULL,
    linkorderid INTEGER,
    ordercategoryname VARCHAR(50),
    secondaryordercategoryname VARCHAR(50),
    ordercomponenttypedescription VARCHAR(100),
    ordercategorydescription VARCHAR(50),
    patientweight DOUBLE PRECISION,
    totalamount DOUBLE PRECISION,
    totalamountuom VARCHAR(50),
    isopenbag SMALLINT,
    continueinnextdept SMALLINT,
    statusdescription VARCHAR(20),
    originalamount DOUBLE PRECISION,
    originalrate DOUBLE PRECISION,
    CONSTRAINT inputevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT inputevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT inputevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT inputevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);
CREATE INDEX inputevents_stay_itemid_idx ON mimiciv_icu.inputevents (stay_id, itemid, starttime);

DROP TABLE IF EXISTS mimiciv_icu.outputevents CASCADE;
CREATE TABLE mimiciv_icu.outputevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    charttime TIMESTAMP(0) NOT NULL,
    storetime TIMESTAMP(0) NOT NULL,
    itemid INTEGER NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    valueuom VARCHAR(20) NOT NULL,
    CONSTRAINT outputevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT outputevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT outputevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT outputevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);
CREATE INDEX outputevents_stay_itemid_idx ON mimiciv_icu.outputevents (stay_id, itemid, charttime);

DROP TABLE IF EXISTS mimiciv_icu.procedureevents CASCADE;
CREATE TABLE mimiciv_icu.procedureevents (
    subject_id INTEGER NOT NULL,
    hadm_id INTEGER NOT NULL,
    stay_id INTEGER,
    caregiver_id INTEGER,
    starttime TIMESTAMP NOT NULL,
    endtime TIMESTAMP NOT NULL,
    storetime TIMESTAMP,
    itemid INTEGER NOT NULL,
    value DOUBLE PRECISION,
    valueuom VARCHAR(20),
    location VARCHAR(100),
    locationcategory VARCHAR(50),
    orderid INTEGER NOT NULL,
    linkorderid INTEGER,
    ordercategoryname VARCHAR(50),
    ordercategorydescription VARCHAR(50),
    patientweight DOUBLE PRECISION,
    isopenbag SMALLINT,
    continueinnextdept SMALLINT,
    statusdescription VARCHAR(20),
    originalamount DOUBLE PRECISION,
    originalrate DOUBLE PRECISION,
    CONSTRAINT procedureevents_patients_fk FOREIGN KEY (subject_id) REFERENCES mimiciv_hosp.patients (subject_id),
    CONSTRAINT procedureevents_admissions_fk FOREIGN KEY (hadm_id) REFERENCES mimiciv_hosp.admissions (hadm_id),
    CONSTRAINT procedureevents_icustays_fk FOREIGN KEY (stay_id) REFERENCES mimiciv_icu.icustays (stay_id),
    CONSTRAINT procedureevents_d_items_fk FOREIGN KEY (itemid) REFERENCES mimiciv_icu.d_items (itemid)
);
CREATE INDEX procedureevents_stay_itemid_idx ON mimiciv_icu.procedureevents (stay_id, itemid, starttime);
