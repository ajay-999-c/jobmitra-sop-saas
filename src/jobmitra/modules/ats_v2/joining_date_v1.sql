-- Explicit reviewed extension. Does not modify any business row or prior manifest.
CREATE TABLE __V12_SCHEMA__.joining_date_versions (
 version INTEGER PRIMARY KEY CHECK(version=1),
 definition_sha256 TEXT NOT NULL CHECK(length(definition_sha256)=64)
);
CREATE TRIGGER joining_manifest_guard BEFORE UPDATE OR DELETE ON __V12_SCHEMA__.joining_date_versions
 FOR EACH ROW EXECUTE FUNCTION __V12_SCHEMA__.onboarding_no_change();
CREATE TRIGGER joining_manifest_no_truncate BEFORE TRUNCATE ON __V12_SCHEMA__.joining_date_versions
 FOR EACH STATEMENT EXECUTE FUNCTION __V12_SCHEMA__.onboarding_no_change();

CREATE OR REPLACE FUNCTION __V12_SCHEMA__.guard_record() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE old_row JSONB; new_row JSONB; candidate BIGINT; job BIGINT; today TEXT;
 current_status TEXT; field TEXT; immutable TEXT[];
BEGIN
 PERFORM pg_advisory_xact_lock(hashtext(TG_TABLE_SCHEMA),12012);
 IF TG_OP='TRUNCATE' OR (TG_TABLE_NAME IN ('recruitment_events','company_audit_events',
 'candidate_profile_versions','company_proposals','company_proposal_signed_documents',
 'company_proposal_status_events','backend_versions','development_source_records')
 AND TG_OP IN ('UPDATE','DELETE')) THEN
 PERFORM __V12_SCHEMA__.fail('Historical evidence and schema identity are append-only'); END IF;
 IF TG_OP='DELETE' THEN
 PERFORM __V12_SCHEMA__.fail('Historical entities must be deactivated or retired, not deleted');
 END IF;
 IF TG_OP='UPDATE' THEN old_row=to_jsonb(OLD); END IF;
 new_row=to_jsonb(NEW);
 IF TG_OP='UPDATE' THEN
 immutable=CASE TG_TABLE_NAME
 WHEN 'candidates' THEN ARRAY['id','created_at','legacy_postgres_id']
 WHEN 'companies' THEN ARRAY['id']
 WHEN 'job_descriptions' THEN ARRAY['id','jd_code','created_at','is_legacy_import']
 WHEN 'jd_candidates' THEN ARRAY['job_id','candidate_id']
 WHEN 'jd_interview_rounds' THEN ARRAY['id','job_id','created_at']
 WHEN 'candidate_activities' THEN ARRAY['id','candidate_id','created_at']
 WHEN 'candidate_resumes' THEN ARRAY['id','candidate_id','source_type','resume_kind',
 'original_filename','storage_path','raw_text','parsed_json','created_at',
 'legacy_source_table','legacy_postgres_id','source_json','imported_at']
 ELSE ARRAY[]::text[] END;
 FOREACH field IN ARRAY immutable LOOP
 IF old_row->field IS DISTINCT FROM new_row->field THEN
 PERFORM __V12_SCHEMA__.fail('Entity identity, original provenance and retained evidence are immutable');
 END IF; END LOOP;
 END IF;

 IF TG_TABLE_NAME='job_descriptions' THEN
 IF (TG_OP='INSERT' OR NEW.company_id IS DISTINCT FROM OLD.company_id) AND NOT EXISTS(
 SELECT 1 FROM __V12_SCHEMA__.companies WHERE id=NEW.company_id AND is_active=1) THEN
 PERFORM __V12_SCHEMA__.fail('Select an existing active ATS company'); END IF;
 IF NEW.company_contact_id IS NOT NULL AND NOT EXISTS(SELECT 1
 FROM __V12_SCHEMA__.companies c, json_array_elements(c.contacts_json::json) x
 WHERE c.id=NEW.company_id AND x->>'id'=NEW.company_contact_id) THEN
 PERFORM __V12_SCHEMA__.fail('Selected contact does not belong to this company'); END IF;
 IF TG_OP='UPDATE' THEN
 IF NEW.workflow_version<OLD.workflow_version THEN
 PERFORM __V12_SCHEMA__.fail('JD workflow version cannot decrease'); END IF;
 IF NEW.company_id<>OLD.company_id AND EXISTS(SELECT 1 FROM __V12_SCHEMA__.jd_candidates
 WHERE job_id=OLD.id AND stage_code IN ('SELECTED','JOINED')) THEN
 PERFORM __V12_SCHEMA__.fail('A JD with historical selections must retain its company'); END IF;
 IF old_row IS DISTINCT FROM new_row THEN NEW.updated_at=__V12_SCHEMA__.now_text(); END IF;
 END IF;
 ELSIF TG_TABLE_NAME='candidates' AND TG_OP='UPDATE' THEN
 IF old_row IS DISTINCT FROM new_row THEN NEW.updated_at=__V12_SCHEMA__.now_text(); END IF;
 ELSIF TG_TABLE_NAME='jd_interview_rounds' THEN
 PERFORM 1 FROM __V12_SCHEMA__.job_descriptions WHERE id=NEW.job_id FOR UPDATE;
 IF TG_OP='UPDATE' AND OLD.is_active=1 AND NEW.is_active=0 AND EXISTS(
 SELECT 1 FROM __V12_SCHEMA__.jd_candidates WHERE round_id=OLD.id AND stage_code='ROUND') THEN
 PERFORM __V12_SCHEMA__.fail('Move candidate out of this round before retirement'); END IF;
 ELSIF TG_TABLE_NAME='jd_candidates' THEN
 -- One candidate row serializes global eligibility across different JDs.
 PERFORM 1 FROM __V12_SCHEMA__.candidates WHERE id=NEW.candidate_id FOR UPDATE;
 PERFORM 1 FROM __V12_SCHEMA__.job_descriptions WHERE id=NEW.job_id FOR UPDATE;
 IF TG_OP='INSERT' THEN
 IF (SELECT status FROM __V12_SCHEMA__.job_descriptions WHERE id=NEW.job_id)<>'ACTIVE'
 OR NEW.stage_code<>'POOL' OR NEW.round_id IS NOT NULL THEN
 PERFORM __V12_SCHEMA__.fail('Only ACTIVE JDs accept new Candidate Pool links'); END IF;
 IF EXISTS(SELECT 1 FROM __V12_SCHEMA__.v_candidate_allocation_eligibility
 WHERE candidate_id=NEW.candidate_id AND allocation_eligibility IN ('PLACED_LOCKED','SELECTED_ON_HOLD')) THEN
 PERFORM __V12_SCHEMA__.fail('Candidate has an unresolved global selection or joining lock'); END IF;
 ELSE
 IF OLD.stage_code='NOT_SELECTED' AND (OLD.rejected_from_stage,OLD.rejected_round_name,
 OLD.rejected_round_index,OLD.rejected_at) IS DISTINCT FROM (NEW.rejected_from_stage,
 NEW.rejected_round_name,NEW.rejected_round_index,NEW.rejected_at) THEN
 PERFORM __V12_SCHEMA__.fail('Rejected-stage snapshot cannot be edited after rejection'); END IF;
 IF (OLD.stage_code,OLD.round_id) IS DISTINCT FROM (NEW.stage_code,NEW.round_id) THEN
 IF OLD.stage_code IN ('JOINED','NOT_SELECTED') OR (OLD.stage_code='SELECTED' AND NEW.stage_code<>'JOINED') THEN
 PERFORM __V12_SCHEMA__.fail('Terminal candidate outcomes cannot be changed'); END IF;
 IF NEW.stage_code='NOT_SELECTED' AND (NEW.rejected_from_stage IS NULL OR NEW.rejected_at IS NULL) THEN
 PERFORM __V12_SCHEMA__.fail('Store rejection-stage snapshot before marking Not Selected'); END IF;
 NEW.stage_updated_at=__V12_SCHEMA__.now_text();
 END IF;
 today=(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::date::text;
 IF (NEW.selected_on IS NOT NULL AND (NOT __V12_SCHEMA__.valid_date(NEW.selected_on) OR NEW.selected_on>today))
 OR (NEW.joined_on IS NOT NULL AND (NOT __V12_SCHEMA__.valid_date(NEW.joined_on) OR NEW.joined_on<NEW.selected_on OR NEW.joined_on>today))
 OR (NEW.outcome_closed_on IS NOT NULL AND (NOT __V12_SCHEMA__.valid_date(NEW.outcome_closed_on) OR NEW.outcome_closed_on<NEW.selected_on OR NEW.outcome_closed_on>today)) THEN
 PERFORM __V12_SCHEMA__.fail('Outcome dates must be valid, ordered and not in the future'); END IF;
 IF NEW.selection_outcome IS NULL AND NEW.stage_code IN ('SELECTED','JOINED') AND NEW.stage_code<>OLD.stage_code THEN
 PERFORM __V12_SCHEMA__.fail('Record explicit selection or confirmed joining facts'); END IF;
 IF NEW.selection_outcome IS NOT NULL AND (NEW.selected_on IS NULL OR NEW.selected_at_utc IS NULL
 OR length(trim(coalesce(NEW.action_actor_name,'')))=0) THEN
 PERFORM __V12_SCHEMA__.fail('Selection requires effective date, recorded time and actor'); END IF;
 IF NEW.selection_outcome IN ('PENDING_JOINING','NOT_JOINED','SELECTION_CANCELLED') AND NEW.stage_code<>'SELECTED' THEN
 PERFORM __V12_SCHEMA__.fail('Selection outcome must retain the SELECTED milestone'); END IF;
 IF NEW.selection_outcome='JOINED_CONFIRMED' AND (NEW.stage_code<>'JOINED' OR NEW.joined_on IS NULL
 OR NEW.joining_confirmed_at_utc IS NULL OR length(trim(coalesce(NEW.confirmation_evidence,'')))=0) THEN
 PERFORM __V12_SCHEMA__.fail('Joining requires actual date and explicit confirmation evidence'); END IF;
 IF NEW.selection_outcome<>'JOINED_CONFIRMED' AND (NEW.joined_on IS NOT NULL OR NEW.joining_confirmed_at_utc IS NOT NULL) THEN
 PERFORM __V12_SCHEMA__.fail('A joining date is not a confirmed placement by itself'); END IF;
 IF NEW.selection_outcome IN ('NOT_JOINED','SELECTION_CANCELLED') AND (NEW.outcome_closed_on IS NULL
 OR length(trim(coalesce(NEW.outcome_reason,'')))=0) THEN
 PERFORM __V12_SCHEMA__.fail('Selection closure requires date and reason'); END IF;
 IF NEW.eligibility_released_at_utc IS NOT NULL AND (NEW.selection_outcome IS DISTINCT FROM 'JOINED_CONFIRMED'
 OR length(trim(coalesce(NEW.eligibility_release_reason,'')))=0 OR NEW.action_actor_role IS DISTINCT FROM 'SUPERVISOR_TOKEN') THEN
 PERFORM __V12_SCHEMA__.fail('Reactivation requires supervisor authorization and reason'); END IF;
 IF OLD.eligibility_released_at_utc IS NOT NULL AND (NEW.eligibility_released_at_utc,NEW.eligibility_release_reason)
 IS DISTINCT FROM (OLD.eligibility_released_at_utc,OLD.eligibility_release_reason) THEN
 PERFORM __V12_SCHEMA__.fail('Recorded reactivation evidence is immutable'); END IF;
 IF OLD.selected_on IS NOT NULL AND (NEW.selected_on,NEW.selected_at_utc) IS DISTINCT FROM (OLD.selected_on,OLD.selected_at_utc) THEN
 PERFORM __V12_SCHEMA__.fail('Historical selection dates are immutable'); END IF;
 -- A correction is allowed only alongside its immutable audit in this transaction.
 IF OLD.joined_on IS NOT NULL AND (NEW.joined_on,NEW.joining_confirmed_at_utc) IS DISTINCT FROM (OLD.joined_on,OLD.joining_confirmed_at_utc) THEN
 IF NEW.joined_on IS NULL OR OLD.selection_outcome IS DISTINCT FROM 'JOINED_CONFIRMED'
 OR NEW.action_request_key IS NOT DISTINCT FROM OLD.action_request_key
 OR (to_jsonb(NEW)-ARRAY['joined_on','action_actor_name','action_actor_role','action_request_key','action_request_fingerprint'])
 IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['joined_on','action_actor_name','action_actor_role','action_request_key','action_request_fingerprint'])
 OR NOT EXISTS(SELECT 1 FROM __V12_SCHEMA__.recruitment_events e
 WHERE e.event_type='JOINING_DATE_CORRECTED' AND e.jd_candidate_id=OLD.id
 AND e.job_id=OLD.job_id AND e.candidate_id=OLD.candidate_id
 AND e.xmin::text=pg_current_xact_id()::text
 AND e.before_json::jsonb=jsonb_build_object('joined_on',OLD.joined_on)
 AND e.after_json::jsonb=jsonb_build_object('joined_on',NEW.joined_on)
 AND e.payload_json::jsonb->>'idempotency_key'=NEW.action_request_key
 AND e.payload_json::jsonb->>'request_fingerprint'=NEW.action_request_fingerprint
 AND e.payload_json::jsonb->>'actor_name'=NEW.action_actor_name
 AND e.payload_json::jsonb->>'actor_role'=NEW.action_actor_role
 AND length(trim(e.payload_json::jsonb->>'reason'))>=5) THEN
 PERFORM __V12_SCHEMA__.fail('Joining date correction requires matching transactional audit evidence'); END IF;
 END IF;
 IF OLD.confirmation_evidence IS NOT NULL AND NEW.confirmation_evidence IS DISTINCT FROM OLD.confirmation_evidence THEN
 PERFORM __V12_SCHEMA__.fail('Historical joining evidence is immutable'); END IF;
 IF OLD.selection_outcome IN ('NOT_JOINED','SELECTION_CANCELLED') AND
 (NEW.selection_outcome,NEW.outcome_closed_on,NEW.outcome_reason) IS DISTINCT FROM
 (OLD.selection_outcome,OLD.outcome_closed_on,OLD.outcome_reason) THEN
 PERFORM __V12_SCHEMA__.fail('Closed selections retain their original outcome'); END IF;
 END IF;
 IF NEW.stage_code='ROUND' AND NOT EXISTS(SELECT 1 FROM __V12_SCHEMA__.jd_interview_rounds
 WHERE id=NEW.round_id AND job_id=NEW.job_id AND is_active=1) THEN
 PERFORM __V12_SCHEMA__.fail('Round is missing, inactive, or belongs to another JD'); END IF;
 ELSIF TG_TABLE_NAME='recruitment_events' THEN
 IF NEW.job_id IS NULL AND NEW.candidate_id IS NULL THEN
 PERFORM __V12_SCHEMA__.fail('Audit event requires job_id or candidate_id'); END IF;
 IF NEW.jd_candidate_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM __V12_SCHEMA__.jd_candidates jc
 WHERE jc.id=NEW.jd_candidate_id AND jc.job_id=NEW.job_id
 AND (NEW.candidate_id IS NULL OR jc.candidate_id=NEW.candidate_id)) THEN
 PERFORM __V12_SCHEMA__.fail('JD candidate event must match linked job and candidate'); END IF;
 ELSIF TG_TABLE_NAME='company_proposal_status_events' THEN
 PERFORM 1 FROM __V12_SCHEMA__.company_proposals WHERE id=NEW.proposal_id FOR UPDATE;
 SELECT status INTO current_status FROM __V12_SCHEMA__.company_proposal_status_events
 WHERE proposal_id=NEW.proposal_id ORDER BY _record_order DESC LIMIT 1;
 IF current_status IN ('ACCEPTED','DECLINED') OR current_status=NEW.status THEN
 PERFORM __V12_SCHEMA__.fail('Closed/duplicate proposal statuses require a new proposal version'); END IF;
 IF NOT __V12_SCHEMA__.valid_date(NEW.effective_date)
 OR NEW.effective_date<(SELECT issue_date FROM __V12_SCHEMA__.company_proposals WHERE id=NEW.proposal_id)
 OR NEW.effective_date>(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::date::text THEN
 PERFORM __V12_SCHEMA__.fail('Invalid proposal evidence date'); END IF;
 IF NEW.status='ACCEPTED' AND (length(trim(coalesce(NEW.authorized_signatory,'')))=0
 OR NOT EXISTS(SELECT 1 FROM __V12_SCHEMA__.company_proposal_signed_documents
 WHERE id=NEW.signed_document_id AND proposal_id=NEW.proposal_id)) THEN
 PERFORM __V12_SCHEMA__.fail('Acceptance requires owned signed PDF and authorized signatory'); END IF;
 END IF;
 RETURN NEW;
END; $$;
