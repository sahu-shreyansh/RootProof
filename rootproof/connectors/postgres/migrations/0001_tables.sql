-- Rootproof's tables, as under "Data" in docs/design/v1.md. Applied by `rootproof migrate`.
--
-- Every table has tenant_id, and a row that points at another row points at one of the same
-- tenant. The normal user, rootproof_app, is granted only what it needs: it deletes nothing.

-- The environment's scenario: how the failing situation is set up. `rootproof scenario set`
-- writes it, and each new case takes a copy.
CREATE TABLE environment_scenarios (
    tenant_id text PRIMARY KEY,
    scenario  jsonb NOT NULL
);

CREATE TABLE cases (
    id                  text PRIMARY KEY DEFAULT 'case_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id           text NOT NULL,
    duplicate_of        text,
    door                text NOT NULL CHECK (door IN ('complaint', 'release', 'alert', 'ticket')),
    workflow_status     text NOT NULL DEFAULT 'new' CHECK (workflow_status IN (
                            'new', 'investigating', 'awaiting_answer', 'verifying', 'reporting',
                            'awaiting_review', 'closed', 'stopped')),
    title               text,
    reporter_user_id    text,
    hypothesis          jsonb,
    findings            jsonb NOT NULL DEFAULT '{}',
    budget              jsonb,
    outcome             text CHECK (outcome IN (
                            'cause_verified', 'likely_cause', 'symptom_reproduced',
                            'insufficient_evidence')),
    outcome_environment text CHECK (outcome_environment IN ('staging', 'production')),
    scenario            jsonb,
    skill_version       text,
    agent_host          text,
    model               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    closed_at           timestamptz,
    cost                bigint,
    UNIQUE (tenant_id, id),
    CHECK (duplicate_of <> id),
    FOREIGN KEY (tenant_id, duplicate_of) REFERENCES cases (tenant_id, id)
);

CREATE TABLE signals (
    id              text PRIMARY KEY DEFAULT 'sig_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id       text NOT NULL,
    case_id         text NOT NULL,
    source          text NOT NULL,
    text            text NOT NULL,
    attachments     jsonb NOT NULL DEFAULT '[]',
    reporter        text,
    received_at     timestamptz NOT NULL DEFAULT now(),
    claimed_ids     jsonb,
    error_signature jsonb,
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE events (
    id          text PRIMARY KEY DEFAULT 'evt_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id   text NOT NULL,
    case_id     text NOT NULL,
    kind        text NOT NULL,
    agent_role  text CHECK (agent_role IN ('lead', 'evidence', 'reproducer', 'skeptic', 'single')),
    tool        text,
    input_ref   text,
    output_ref  text,
    started_at  timestamptz NOT NULL DEFAULT now(),
    duration_ms integer,
    tokens      bigint,
    cost        bigint,
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE evidence (
    id          text PRIMARY KEY DEFAULT 'ev_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id   text NOT NULL,
    case_id     text NOT NULL,
    type        text NOT NULL CHECK (type IN (
                    'trace', 'log', 'code', 'screenshot', 'recording', 'test_run', 'commit')),
    uri         text,
    summary     text,
    app_version text,
    environment text CHECK (environment IN ('staging', 'production')),
    fixture     text,
    captured_at timestamptz NOT NULL DEFAULT now(),
    assertion   jsonb,
    run_id      text,
    request_id  text,
    content     jsonb, -- the run's result, the spans or the log lines
    UNIQUE (tenant_id, case_id, id),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE hypotheses (
    id               text PRIMARY KEY DEFAULT 'hyp_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id        text NOT NULL,
    case_id          text NOT NULL,
    statement        text NOT NULL,
    -- {file, function}, {service} or nothing. Never a line number.
    suspect          jsonb CHECK (
                         suspect ?& ARRAY['file', 'function']
                             AND suspect - 'file' - 'function' = '{}'::jsonb
                             AND jsonb_typeof(suspect -> 'file') = 'string'
                             AND jsonb_typeof(suspect -> 'function') = 'string'
                             AND suspect ->> 'file' ~ '\S'
                             AND suspect ->> 'function' ~ '\S'
                         OR suspect ? 'service' AND suspect - 'service' = '{}'::jsonb
                             AND jsonb_typeof(suspect -> 'service') = 'string'
                             AND suspect ->> 'service' ~ '\S'),
    status           text NOT NULL DEFAULT 'open' CHECK (status IN (
                         'open', 'supported', 'verified', 'ruled_out', 'withdrawn')),
    evidence_ids     text[] NOT NULL DEFAULT '{}',
    alternatives     jsonb NOT NULL DEFAULT '[]',
    withdrawn_reason text,
    claim_changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (tenant_id, case_id, id),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE challenges (
    id                  text PRIMARY KEY DEFAULT 'chal_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id           text NOT NULL,
    case_id             text NOT NULL,
    hypothesis_id       text NOT NULL,
    objections          text NOT NULL CHECK (objections ~ '\S'),
    evidence_ids        text[] NOT NULL DEFAULT '{}',
    agent_role          text NOT NULL CHECK (
                            agent_role IN ('lead', 'evidence', 'reproducer', 'skeptic', 'single')),
    created_at          timestamptz NOT NULL DEFAULT clock_timestamp(),
    answer              text CHECK (answer ~ '\S'),
    answer_evidence_ids text[] NOT NULL DEFAULT '{}',
    answered_at         timestamptz,
    CHECK ((answer IS NULL) = (answered_at IS NULL)),
    CHECK (answer IS NOT NULL OR answer_evidence_ids = '{}'),
    -- The hypothesis is one of this case, and so of this tenant.
    FOREIGN KEY (tenant_id, case_id, hypothesis_id)
        REFERENCES hypotheses (tenant_id, case_id, id)
);

CREATE TABLE actions (
    id              text PRIMARY KEY DEFAULT 'act_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id       text NOT NULL,
    case_id         text NOT NULL,
    type            text NOT NULL,
    payload         jsonb NOT NULL,
    payload_hash    text NOT NULL,
    status          text NOT NULL,
    idempotency_key text NOT NULL,
    approved_by     text,
    approved_at     timestamptz,
    expires_at      timestamptz,
    executed_at     timestamptz,
    result          jsonb,
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE reviews (
    id          text PRIMARY KEY DEFAULT 'rev_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id   text NOT NULL,
    case_id     text NOT NULL,
    reviewer    text NOT NULL,
    verdict     text NOT NULL CHECK (verdict IN ('accept', 'edit', 'reject')),
    edits       jsonb,
    reason      text,
    reviewed_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE saved_tests (
    id         text PRIMARY KEY DEFAULT 'test_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id  text NOT NULL,
    case_id    text NOT NULL,
    journey    text,
    params     jsonb NOT NULL DEFAULT '{}',
    assertion  jsonb NOT NULL,
    script_uri text,
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE TABLE request_traces (
    id           text PRIMARY KEY DEFAULT 'rt_' || replace(gen_random_uuid()::text, '-', ''),
    tenant_id    text NOT NULL,
    case_id      text NOT NULL,
    request_id   text NOT NULL,
    trace_id     text CHECK (trace_id ~ '\S'), -- filled in once the trace exists
    user_id      text,
    order_id     text,
    environment  text NOT NULL CHECK (environment IN ('staging', 'production')),
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, case_id) REFERENCES cases (tenant_id, id)
);

CREATE INDEX ON signals (tenant_id, case_id);
CREATE INDEX ON events (tenant_id, case_id, started_at);
CREATE INDEX ON challenges (tenant_id, case_id);
CREATE INDEX ON actions (tenant_id, case_id);
CREATE INDEX ON reviews (tenant_id, case_id);
CREATE INDEX ON saved_tests (tenant_id, case_id);
CREATE INDEX ON request_traces (tenant_id, case_id);

-- A list of evidence IDs can't have a foreign key, so each ID is looked up.
CREATE FUNCTION require_evidence(for_tenant text, for_case text, ids text[]) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM unnest(ids) AS wanted (id)
        WHERE NOT EXISTS (
            SELECT 1 FROM evidence e
            WHERE e.tenant_id = for_tenant AND e.case_id = for_case AND e.id = wanted.id)
    ) THEN
        RAISE foreign_key_violation USING MESSAGE = 'that evidence is not of this case';
    END IF;
END $$;

CREATE FUNCTION check_hypothesis() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM require_evidence(NEW.tenant_id, NEW.case_id, NEW.evidence_ids);
    -- claim_changed_at says since when this has been the claim. It decides which challenges count.
    IF TG_OP = 'INSERT' OR NEW.statement IS DISTINCT FROM OLD.statement
            OR NEW.suspect IS DISTINCT FROM OLD.suspect THEN
        NEW.claim_changed_at := clock_timestamp();
    ELSE
        NEW.claim_changed_at := OLD.claim_changed_at;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER check_hypothesis BEFORE INSERT OR UPDATE ON hypotheses
    FOR EACH ROW EXECUTE FUNCTION check_hypothesis();

CREATE FUNCTION check_challenge() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.created_at := clock_timestamp();
    ELSIF OLD.answer IS NOT NULL
            AND (NEW.answer, NEW.answer_evidence_ids, NEW.answered_at)
                IS DISTINCT FROM (OLD.answer, OLD.answer_evidence_ids, OLD.answered_at) THEN
        RAISE check_violation USING MESSAGE = 'an answer is final';
    END IF;
    PERFORM require_evidence(NEW.tenant_id, NEW.case_id, NEW.evidence_ids);
    PERFORM require_evidence(NEW.tenant_id, NEW.case_id, NEW.answer_evidence_ids);
    RETURN NEW;
END $$;

CREATE TRIGGER check_challenge BEFORE INSERT OR UPDATE ON challenges
    FOR EACH ROW EXECUTE FUNCTION check_challenge();

CREATE FUNCTION check_findings() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    environment text;
    finding jsonb;
BEGIN
    IF jsonb_typeof(NEW.findings) <> 'object' THEN
        RAISE check_violation USING MESSAGE = 'findings are one entry per environment';
    END IF;
    FOR environment, finding IN SELECT * FROM jsonb_each(NEW.findings) LOOP
        IF environment NOT IN ('staging', 'production') OR jsonb_typeof(finding) <> 'object'
                OR coalesce(finding ->> 'reproduction', 'not_tried')
                    NOT IN ('not_tried', 'reproduced', 'not_reproduced')
                OR coalesce(finding ->> 'cause', 'none') NOT IN ('none', 'likely', 'verified') THEN
            RAISE check_violation USING MESSAGE = 'findings hold a value the design has no name for';
        END IF;
        IF finding ->> 'hypothesis_id' IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM hypotheses h
            WHERE h.tenant_id = NEW.tenant_id AND h.case_id = NEW.id
                AND h.id = finding ->> 'hypothesis_id'
        ) THEN
            RAISE foreign_key_violation USING MESSAGE = 'that hypothesis is not of this case';
        END IF;
    END LOOP;
    RETURN NEW;
END $$;

CREATE TRIGGER check_findings BEFORE INSERT OR UPDATE OF findings ON cases
    FOR EACH ROW EXECUTE FUNCTION check_findings();

CREATE FUNCTION keep_trace_id() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.trace_id IS NOT NULL AND NEW.trace_id IS DISTINCT FROM OLD.trace_id THEN
        RAISE check_violation USING MESSAGE = 'a trace ID is filled in once';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER keep_trace_id BEFORE UPDATE OF trace_id ON request_traces
    FOR EACH ROW EXECUTE FUNCTION keep_trace_id();

-- SECURITY DEFINER, because the user who makes a case can't read the scenario.
CREATE FUNCTION copy_scenario() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    NEW.scenario := (SELECT scenario FROM environment_scenarios WHERE tenant_id = NEW.tenant_id);
    RETURN NEW;
END $$;

CREATE TRIGGER copy_scenario BEFORE INSERT ON cases
    FOR EACH ROW EXECUTE FUNCTION copy_scenario();

-- What the normal user may do. Nothing is ever deleted, events and evidence are never changed,
-- and a row never moves to another tenant.
GRANT USAGE ON SCHEMA public TO rootproof_app;
GRANT SELECT, INSERT ON events, evidence TO rootproof_app;
GRANT SELECT, INSERT ON signals, hypotheses, challenges, actions, reviews, saved_tests,
    request_traces TO rootproof_app;
-- case_id of a signal changes when a duplicate complaint is linked to an earlier case.
GRANT UPDATE (case_id, source, text, attachments, reporter, claimed_ids, error_signature)
    ON signals TO rootproof_app;
GRANT UPDATE (statement, suspect, status, evidence_ids, alternatives, withdrawn_reason)
    ON hypotheses TO rootproof_app;
GRANT UPDATE (answer, answer_evidence_ids, answered_at) ON challenges TO rootproof_app;
GRANT UPDATE (status, approved_by, approved_at, expires_at, executed_at, result)
    ON actions TO rootproof_app;
GRANT UPDATE (verdict, edits, reason) ON reviews TO rootproof_app;
GRANT UPDATE (trace_id) ON request_traces TO rootproof_app;
GRANT UPDATE (journey, params, assertion, script_uri) ON saved_tests TO rootproof_app;

-- The scenario is the answer. The normal user can set the environment's, but reads neither it nor
-- a case's copy, so `SELECT *` on cases is refused too. Test runs ask with case_scenario().
-- tenant_id can be selected only because an upsert has to.
GRANT SELECT (tenant_id), INSERT, UPDATE (scenario) ON environment_scenarios TO rootproof_app;
GRANT INSERT (id, tenant_id, duplicate_of, door, workflow_status, title, reporter_user_id,
    hypothesis, findings, budget, outcome, outcome_environment, skill_version, agent_host, model,
    created_at, closed_at, cost) ON cases TO rootproof_app;
GRANT SELECT (id, tenant_id, duplicate_of, door, workflow_status, title, reporter_user_id,
    hypothesis, findings, budget, outcome, outcome_environment, skill_version, agent_host, model,
    created_at, closed_at, cost) ON cases TO rootproof_app;
GRANT UPDATE (duplicate_of, workflow_status, title, hypothesis, findings, budget, outcome,
    outcome_environment, skill_version, agent_host, model, closed_at, cost)
    ON cases TO rootproof_app;

CREATE FUNCTION case_scenario(for_tenant text, for_case text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT scenario FROM cases WHERE tenant_id = for_tenant AND id = for_case
$$;
REVOKE ALL ON FUNCTION case_scenario(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION case_scenario(text, text) TO rootproof_app;
