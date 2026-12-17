-- Explicit operator migration only. Replace __V12_SCHEMA__ with the reviewed V12 schema.
BEGIN;
CREATE TABLE __V12_SCHEMA__.candidate_intake (
 id BIGSERIAL PRIMARY KEY, mailbox_key TEXT NOT NULL, gmail_id TEXT NOT NULL,
 local_id BIGINT NOT NULL, slot INTEGER NOT NULL, received BIGINT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL, reviewer TEXT,
 candidate_id BIGINT REFERENCES __V12_SCHEMA__.candidates(id),
 job_id BIGINT REFERENCES __V12_SCHEMA__.job_descriptions(id),
 duplicate TEXT NOT NULL, payload JSONB NOT NULL, suggestions JSONB NOT NULL,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(mailbox_key,gmail_id,slot)
);
CREATE INDEX intake_cursor ON __V12_SCHEMA__.candidate_intake(mailbox_key,local_id DESC);
CREATE INDEX intake_queue ON __V12_SCHEMA__.candidate_intake(mailbox_key,status,received DESC);
CREATE INDEX intake_contact ON __V12_SCHEMA__.candidate_intake USING GIN ((payload->'keys'));
CREATE TABLE __V12_SCHEMA__.intake_decisions (
 request_key UUID PRIMARY KEY, fingerprint TEXT NOT NULL,
 application_id BIGINT NOT NULL REFERENCES __V12_SCHEMA__.candidate_intake(id),
 revision INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, actor_role TEXT NOT NULL,
 recorded TIMESTAMPTZ NOT NULL DEFAULT now(), details JSONB NOT NULL,
 UNIQUE(application_id,revision)
);
REVOKE ALL ON __V12_SCHEMA__.candidate_intake, __V12_SCHEMA__.intake_decisions FROM PUBLIC;
COMMIT;
