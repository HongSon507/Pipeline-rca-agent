-- Separate least-privilege PostgreSQL roles for API and Worker processes.
-- Run as DB superuser after migrations complete.

CREATE EXTENSION IF NOT EXISTS vector;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vsf_api') THEN
        CREATE ROLE vsf_api LOGIN PASSWORD 'change-me-api-password';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vsf_worker') THEN
        CREATE ROLE vsf_worker LOGIN PASSWORD 'change-me-worker-password';
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO vsf_api, vsf_worker;

-- API permissions: auth, read everything, submit approvals/reanalyze/close, append audit
GRANT SELECT, INSERT, UPDATE, DELETE ON sessions TO vsf_api;
GRANT SELECT ON users, incidents, evidence, hypotheses, actions, action_targets, approvals, jobs, worker_state, pipeline_snapshots, system_alerts, llm_usage_ledger TO vsf_api;
GRANT INSERT ON approvals, jobs TO vsf_api;
GRANT UPDATE ON jobs TO vsf_api;
GRANT UPDATE (status, version, confirmed_cause, closed_at, budget_bumps_used, analysis_no) ON incidents TO vsf_api;
GRANT UPDATE (status, updated_at) ON actions TO vsf_api;
GRANT SELECT, INSERT ON audit_events TO vsf_api;
GRANT USAGE, SELECT ON SEQUENCE audit_events_seq_seq TO vsf_api;
REVOKE UPDATE, DELETE ON approvals FROM vsf_api;
REVOKE UPDATE, DELETE ON audit_events FROM vsf_api;

-- Worker permissions: detect, collect, analyze, execute, verify, append audit
-- CRITICAL: Worker MUST NOT write to approvals or read password hashes!
GRANT SELECT, INSERT, UPDATE ON incidents, hypotheses, actions, action_targets, jobs, worker_state, pipeline_snapshots, system_alerts, llm_usage_ledger TO vsf_worker;
GRANT SELECT, INSERT ON evidence TO vsf_worker;
GRANT SELECT (id, email, full_name, role, is_active) ON users TO vsf_worker;
GRANT SELECT ON approvals TO vsf_worker;
GRANT SELECT, INSERT ON audit_events TO vsf_worker;
GRANT USAGE, SELECT ON SEQUENCE audit_events_seq_seq, action_targets_id_seq, llm_usage_ledger_id_seq TO vsf_worker;
REVOKE INSERT, UPDATE, DELETE ON approvals FROM vsf_worker;
REVOKE UPDATE, DELETE ON evidence FROM vsf_worker;
REVOKE UPDATE, DELETE ON audit_events FROM vsf_worker;
