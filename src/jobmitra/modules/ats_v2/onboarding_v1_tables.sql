-- Additive extension only: canonical confirmed membership IS the placement.
CREATE TABLE __V12_SCHEMA__.onboarding_versions (
 version INTEGER PRIMARY KEY CHECK(version=1), definition_sha256 TEXT NOT NULL
);
CREATE TABLE __V12_SCHEMA__.payment_obligations (
 id TEXT PRIMARY KEY,
 jd_candidate_id BIGINT NOT NULL REFERENCES __V12_SCHEMA__.jd_candidates(id) ON DELETE RESTRICT,
 payer TEXT NOT NULL CHECK(payer IN ('CANDIDATE','COMPANY')),
 created_at TEXT NOT NULL, actor_context TEXT NOT NULL CHECK(length(trim(actor_context))>0),
 request_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
 UNIQUE(jd_candidate_id,payer)
);
CREATE TABLE __V12_SCHEMA__.payment_terms (
 id TEXT PRIMARY KEY,
 obligation_id TEXT NOT NULL REFERENCES __V12_SCHEMA__.payment_obligations(id) ON DELETE RESTRICT,
 revision INTEGER NOT NULL CHECK(revision>0),
 amount_paise BIGINT NOT NULL CHECK(amount_paise>0 AND amount_paise<=10000000000000),
 due_on TEXT CHECK(due_on IS NULL OR length(due_on)=10),
 terms TEXT NOT NULL CHECK(length(trim(terms)) BETWEEN 1 AND 3000),
 note TEXT NOT NULL CHECK(length(note)<=3000),
 created_at TEXT NOT NULL, actor_context TEXT NOT NULL CHECK(length(trim(actor_context))>0),
 request_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
 UNIQUE(obligation_id,revision)
);
CREATE TABLE __V12_SCHEMA__.payment_transactions (
 id TEXT PRIMARY KEY,
 obligation_id TEXT NOT NULL REFERENCES __V12_SCHEMA__.payment_obligations(id) ON DELETE RESTRICT,
 kind TEXT NOT NULL CHECK(kind IN ('PAYMENT','REVERSAL')),
 amount_paise BIGINT NOT NULL CHECK(amount_paise>0 AND amount_paise<=10000000000000),
 payment_on TEXT NOT NULL CHECK(length(payment_on)=10),
 payment_mode TEXT NOT NULL CHECK(payment_mode IN ('UPI','BANK_TRANSFER','CASH','CHEQUE','OTHER','NOT_SPECIFIED')),
 transaction_reference TEXT NOT NULL CHECK(length(transaction_reference)<=100),
 reference_key TEXT NOT NULL CHECK(reference_key=lower(trim(transaction_reference))),
 note TEXT NOT NULL CHECK(length(note)<=3000),
 reverses_id TEXT UNIQUE REFERENCES __V12_SCHEMA__.payment_transactions(id) ON DELETE RESTRICT,
 created_at TEXT NOT NULL, actor_context TEXT NOT NULL CHECK(length(trim(actor_context))>0),
 request_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
 CHECK((kind='PAYMENT' AND reverses_id IS NULL) OR
       (kind='REVERSAL' AND reverses_id IS NOT NULL AND length(trim(note))>=5))
);
CREATE UNIQUE INDEX payment_reference_unique ON __V12_SCHEMA__.payment_transactions(obligation_id,reference_key)
 WHERE kind='PAYMENT' AND reference_key<>'';
CREATE INDEX payment_transactions_parent ON __V12_SCHEMA__.payment_transactions(obligation_id,created_at,id);
CREATE INDEX payment_terms_latest ON __V12_SCHEMA__.payment_terms(obligation_id,revision DESC);
CREATE INDEX payment_obligations_membership ON __V12_SCHEMA__.payment_obligations(jd_candidate_id,payer);
CREATE TABLE __V12_SCHEMA__.onboarding_offer_documents (
 id TEXT PRIMARY KEY,
 jd_candidate_id BIGINT NOT NULL REFERENCES __V12_SCHEMA__.jd_candidates(id) ON DELETE RESTRICT,
 version INTEGER NOT NULL CHECK(version>0),
 storage_key TEXT NOT NULL UNIQUE, filename TEXT NOT NULL CHECK(length(filename) BETWEEN 1 AND 200),
 pdf_size BIGINT NOT NULL CHECK(pdf_size>0 AND pdf_size<=5242880),
 pdf_sha256 TEXT NOT NULL CHECK(length(pdf_sha256)=64),
 created_at TEXT NOT NULL, actor_context TEXT NOT NULL CHECK(length(trim(actor_context))>0),
 request_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
 UNIQUE(jd_candidate_id,version)
);
CREATE TABLE __V12_SCHEMA__.onboarding_document_actions (
 id TEXT PRIMARY KEY,
 document_id TEXT NOT NULL UNIQUE REFERENCES __V12_SCHEMA__.onboarding_offer_documents(id) ON DELETE RESTRICT,
 action TEXT NOT NULL CHECK(action='REMOVE'),
 note TEXT NOT NULL CHECK(length(note)<=3000),
 created_at TEXT NOT NULL, actor_context TEXT NOT NULL CHECK(length(trim(actor_context))>0),
 request_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL CHECK(length(request_hash)=64)
);
CREATE VIEW __V12_SCHEMA__.v_payment_balances AS
 SELECT o.id,o.jd_candidate_id,o.payer,t.revision,t.amount_paise,t.due_on,t.terms,
 COALESCE(p.received_paise,0) AS received_paise,
 t.amount_paise-COALESCE(p.received_paise,0) AS outstanding_paise
 FROM __V12_SCHEMA__.payment_obligations o
 LEFT JOIN __V12_SCHEMA__.payment_terms t ON t.obligation_id=o.id AND
 t.revision=(SELECT max(x.revision) FROM __V12_SCHEMA__.payment_terms x WHERE x.obligation_id=o.id)
 LEFT JOIN (SELECT obligation_id,sum(CASE WHEN kind='PAYMENT' THEN amount_paise ELSE -amount_paise END) received_paise
 FROM __V12_SCHEMA__.payment_transactions GROUP BY obligation_id) p ON p.obligation_id=o.id;
