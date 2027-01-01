-- What cause_verify saw for a verified hypothesis, so the finding can be worked out again.
ALTER TABLE hypotheses ADD COLUMN verification jsonb;
GRANT UPDATE (verification) ON hypotheses TO rootproof_app;
