-- Creates the multi-schema clinical database inside the shared Postgres instance
-- on fresh volume initialization.

SELECT 'CREATE DATABASE chartspec_clinical'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'chartspec_clinical')\gexec

\connect chartspec_clinical

CREATE SCHEMA IF NOT EXISTS mimiciv_hosp;
CREATE SCHEMA IF NOT EXISTS mimiciv_icu;
CREATE SCHEMA IF NOT EXISTS fhir_r4;

-- Least-privilege read-only execution role for clinical analytics & attestation re-execution.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'chartspec_readonly') THEN
        CREATE ROLE chartspec_readonly LOGIN PASSWORD 'chartspec-readonly-dev';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE chartspec_clinical TO chartspec_readonly;
REVOKE CREATE ON SCHEMA public FROM chartspec_readonly;

GRANT USAGE ON SCHEMA mimiciv_hosp TO chartspec_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA mimiciv_hosp TO chartspec_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA mimiciv_hosp GRANT SELECT ON TABLES TO chartspec_readonly;

GRANT USAGE ON SCHEMA mimiciv_icu TO chartspec_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA mimiciv_icu TO chartspec_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA mimiciv_icu GRANT SELECT ON TABLES TO chartspec_readonly;

GRANT USAGE ON SCHEMA fhir_r4 TO chartspec_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA fhir_r4 TO chartspec_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA fhir_r4 GRANT SELECT ON TABLES TO chartspec_readonly;

ALTER ROLE chartspec_readonly SET default_transaction_read_only = on;
