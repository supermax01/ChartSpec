-- Creates the multi-schema clinical database inside the shared Postgres instance
-- on fresh volume initialization.

SELECT 'CREATE DATABASE chartspec_clinical'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'chartspec_clinical')\gexec

\connect chartspec_clinical

CREATE SCHEMA IF NOT EXISTS mimiciv_hosp;
CREATE SCHEMA IF NOT EXISTS mimiciv_icu;
CREATE SCHEMA IF NOT EXISTS fhir_r4;
