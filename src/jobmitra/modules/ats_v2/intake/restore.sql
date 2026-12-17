-- Re-enable retained inbox history after installing a compatible ATS binary.
BEGIN;
ALTER TABLE __RETENTION_SCHEMA__.candidate_intake SET SCHEMA __V12_SCHEMA__;
ALTER TABLE __RETENTION_SCHEMA__.intake_decisions SET SCHEMA __V12_SCHEMA__;
COMMIT;
