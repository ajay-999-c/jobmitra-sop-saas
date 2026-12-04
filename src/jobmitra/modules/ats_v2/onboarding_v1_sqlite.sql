CREATE TRIGGER onboarding_obligation_check BEFORE INSERT ON payment_obligations BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM jd_candidates WHERE id=NEW.jd_candidate_id
 AND selection_outcome='JOINED_CONFIRMED' AND joined_on IS NOT NULL AND joining_confirmed_at_utc IS NOT NULL)
 THEN RAISE(ABORT,'Confirmed placement required') END;
END;
CREATE TRIGGER onboarding_terms_check BEFORE INSERT ON payment_terms BEGIN
 SELECT CASE WHEN NEW.revision<>COALESCE((SELECT max(revision) FROM payment_terms WHERE obligation_id=NEW.obligation_id),0)+1
 THEN RAISE(ABORT,'Stale payment terms') END;
 SELECT CASE WHEN NEW.amount_paise<COALESCE((SELECT sum(CASE WHEN kind='PAYMENT' THEN amount_paise ELSE -amount_paise END)
 FROM payment_transactions WHERE obligation_id=NEW.obligation_id),0) THEN RAISE(ABORT,'Terms cannot erase received payments') END;
 SELECT CASE WHEN NEW.due_on IS NOT NULL AND (date(NEW.due_on) IS NULL OR date(NEW.due_on)<>NEW.due_on OR NEW.due_on<(
 SELECT l.joined_on FROM jd_candidates l JOIN payment_obligations o ON o.jd_candidate_id=l.id WHERE o.id=NEW.obligation_id))
 THEN RAISE(ABORT,'Invalid payment due date') END;
END;
CREATE TRIGGER onboarding_payment_check BEFORE INSERT ON payment_transactions BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM payment_terms WHERE obligation_id=NEW.obligation_id)
 OR date(NEW.payment_on) IS NULL OR date(NEW.payment_on)<>NEW.payment_on
 OR NEW.payment_on< (SELECT l.joined_on FROM jd_candidates l JOIN payment_obligations o ON o.jd_candidate_id=l.id WHERE o.id=NEW.obligation_id)
 OR NEW.payment_on>date('now','+5 hours','+30 minutes')
 THEN RAISE(ABORT,'Confirmed terms and valid payment date required') END;
 SELECT CASE WHEN NEW.kind='PAYMENT' AND NEW.amount_paise+COALESCE((SELECT sum(CASE WHEN kind='PAYMENT' THEN amount_paise ELSE -amount_paise END)
 FROM payment_transactions WHERE obligation_id=NEW.obligation_id),0)>(SELECT amount_paise FROM payment_terms WHERE obligation_id=NEW.obligation_id ORDER BY revision DESC LIMIT 1)
 THEN RAISE(ABORT,'Payment exceeds outstanding balance') END;
 SELECT CASE WHEN NEW.kind='REVERSAL' AND NOT EXISTS(SELECT 1 FROM payment_transactions p WHERE p.id=NEW.reverses_id
 AND p.kind='PAYMENT' AND p.obligation_id=NEW.obligation_id AND p.amount_paise=NEW.amount_paise AND NEW.payment_on>=p.payment_on)
 THEN RAISE(ABORT,'Invalid payment reversal') END;
END;
CREATE TRIGGER onboarding_offer_check BEFORE INSERT ON onboarding_offer_documents BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM jd_candidates l JOIN job_descriptions j ON j.id=l.job_id
 WHERE l.id=NEW.jd_candidate_id AND l.stage_code='SELECTED' AND l.selection_outcome='PENDING_JOINING' AND j.status='ACTIVE')
 THEN RAISE(ABORT,'Unresolved active selection required') END;
END;
