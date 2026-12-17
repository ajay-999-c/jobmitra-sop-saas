-- Offline downgrade to a binary predating Phase 2. Review both identifiers first.
BEGIN;
CREATE SCHEMA __RETENTION_SCHEMA__;
REVOKE ALL ON SCHEMA __RETENTION_SCHEMA__ FROM PUBLIC;
-- PostgreSQL moves the owned sequence, indexes and constraints with their table.
ALTER TABLE __V12_SCHEMA__.intake_decisions SET SCHEMA __RETENTION_SCHEMA__;
ALTER TABLE __V12_SCHEMA__.candidate_intake SET SCHEMA __RETENTION_SCHEMA__;
COMMIT;
