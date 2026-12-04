CREATE FUNCTION __V12_SCHEMA__.onboarding_no_change() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Onboarding and payment history is immutable'; END; $$;

CREATE FUNCTION __V12_SCHEMA__.onboarding_obligation_check() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 PERFORM id FROM __V12_SCHEMA__.jd_candidates WHERE id=NEW.jd_candidate_id
 AND selection_outcome='JOINED_CONFIRMED' AND joined_on IS NOT NULL
 AND joining_confirmed_at_utc IS NOT NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Confirmed placement required'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER onboarding_obligation_check BEFORE INSERT ON __V12_SCHEMA__.payment_obligations
 FOR EACH ROW EXECUTE FUNCTION __V12_SCHEMA__.onboarding_obligation_check();

CREATE FUNCTION __V12_SCHEMA__.onboarding_terms_check() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE got BIGINT; latest INTEGER; joined TEXT;
BEGIN
 PERFORM id FROM __V12_SCHEMA__.payment_obligations WHERE id=NEW.obligation_id FOR UPDATE;
 SELECT max(revision) INTO latest FROM __V12_SCHEMA__.payment_terms WHERE obligation_id=NEW.obligation_id;
 IF NEW.revision<>COALESCE(latest,0)+1 THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Stale payment terms'; END IF;
 SELECT COALESCE(sum(CASE WHEN kind='PAYMENT' THEN amount_paise ELSE -amount_paise END),0)
 INTO got FROM __V12_SCHEMA__.payment_transactions WHERE obligation_id=NEW.obligation_id;
 IF NEW.amount_paise<got THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Terms cannot erase received payments'; END IF;
 SELECT l.joined_on INTO joined FROM __V12_SCHEMA__.jd_candidates l
 JOIN __V12_SCHEMA__.payment_obligations o ON o.jd_candidate_id=l.id WHERE o.id=NEW.obligation_id;
 IF NEW.due_on IS NOT NULL AND (to_char(NEW.due_on::date,'YYYY-MM-DD')<>NEW.due_on OR NEW.due_on<joined) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Invalid payment due date'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER onboarding_terms_check BEFORE INSERT ON __V12_SCHEMA__.payment_terms
 FOR EACH ROW EXECUTE FUNCTION __V12_SCHEMA__.onboarding_terms_check();

CREATE FUNCTION __V12_SCHEMA__.onboarding_payment_check() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE got BIGINT; payable BIGINT; original RECORD; joined TEXT;
BEGIN
 PERFORM id FROM __V12_SCHEMA__.payment_obligations WHERE id=NEW.obligation_id FOR UPDATE;
 SELECT amount_paise INTO payable FROM __V12_SCHEMA__.payment_terms WHERE obligation_id=NEW.obligation_id ORDER BY revision DESC LIMIT 1;
 SELECT COALESCE(sum(CASE WHEN kind='PAYMENT' THEN amount_paise ELSE -amount_paise END),0)
 INTO got FROM __V12_SCHEMA__.payment_transactions WHERE obligation_id=NEW.obligation_id;
 SELECT l.joined_on INTO joined FROM __V12_SCHEMA__.jd_candidates l
 JOIN __V12_SCHEMA__.payment_obligations o ON o.jd_candidate_id=l.id WHERE o.id=NEW.obligation_id;
 IF payable IS NULL OR to_char(NEW.payment_on::date,'YYYY-MM-DD')<>NEW.payment_on OR
 NEW.payment_on<joined OR NEW.payment_on>(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::date::text THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Confirmed terms and valid payment date required'; END IF;
 IF NEW.kind='PAYMENT' THEN
  IF got+NEW.amount_paise>payable THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Payment exceeds outstanding balance'; END IF;
 ELSE
  SELECT * INTO original FROM __V12_SCHEMA__.payment_transactions WHERE id=NEW.reverses_id;
  IF NOT FOUND OR original.kind<>'PAYMENT' OR original.obligation_id<>NEW.obligation_id
   OR original.amount_paise<>NEW.amount_paise OR NEW.payment_on<original.payment_on THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Invalid payment reversal'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER onboarding_payment_check BEFORE INSERT ON __V12_SCHEMA__.payment_transactions
 FOR EACH ROW EXECUTE FUNCTION __V12_SCHEMA__.onboarding_payment_check();

CREATE FUNCTION __V12_SCHEMA__.onboarding_offer_check() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 PERFORM l.id FROM __V12_SCHEMA__.jd_candidates l JOIN __V12_SCHEMA__.job_descriptions j ON j.id=l.job_id
 WHERE l.id=NEW.jd_candidate_id AND l.stage_code='SELECTED' AND l.selection_outcome='PENDING_JOINING'
 AND j.status='ACTIVE' FOR SHARE OF l;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Unresolved active selection required'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER onboarding_offer_check BEFORE INSERT ON __V12_SCHEMA__.onboarding_offer_documents
 FOR EACH ROW EXECUTE FUNCTION __V12_SCHEMA__.onboarding_offer_check();
