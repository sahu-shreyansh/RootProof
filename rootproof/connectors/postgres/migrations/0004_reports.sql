-- The finished report of a case: one, written by case_finish and never changed.
CREATE TABLE reports (
    id         text PRIMARY KEY DEFAULT 'rep_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id  text NOT NULL,
    case_id    text NOT NULL,
    content    jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (tenant_id, case_id),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

GRANT SELECT, INSERT ON reports TO rootproof_app;
