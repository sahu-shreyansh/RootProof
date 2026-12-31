-- A request a test run made carries that run's evidence ID, or 'discarded' if the run kept none.
-- One without is the reporter's, confirmed. Test runs sign in as the accounts that complain, so
-- without this a passing run could be mistaken for the customer's own failure.
ALTER TABLE request_traces ADD COLUMN run_id text CHECK (run_id ~ '\S');
ALTER TABLE request_traces ADD UNIQUE (tenant_id, case_id, request_id);
CREATE INDEX ON request_traces (tenant_id, request_id);
