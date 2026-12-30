CREATE TABLE IF NOT EXISTS semantic_readiness (id BOOLEAN PRIMARY KEY DEFAULT true CHECK (id), snapshot JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS semantic_revisions (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), status TEXT NOT NULL,
 snapshot JSONB NOT NULL, fingerprint TEXT NOT NULL, metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
 error TEXT, worker_id TEXT, lease_token TEXT, lease_until TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS semantic_revision_history ON semantic_revisions(run_id,created_at DESC,id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS semantic_revision_active ON semantic_revisions(fingerprint) WHERE status IN ('queued','running','pausing','paused');
CREATE TABLE IF NOT EXISTS semantic_units (
 revision_id TEXT NOT NULL REFERENCES semantic_revisions(id), unit_key TEXT NOT NULL, stage TEXT NOT NULL,
 position INTEGER NOT NULL, unit JSONB NOT NULL, result JSONB, status TEXT NOT NULL DEFAULT 'pending',
 attempts INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER, output_tokens INTEGER, error TEXT,
 reused_from TEXT REFERENCES semantic_revisions(id), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(revision_id,unit_key)
);
CREATE INDEX IF NOT EXISTS semantic_units_cache ON semantic_units(unit_key) WHERE status='completed';
CREATE TABLE IF NOT EXISTS semantic_attachments (job_id TEXT PRIMARY KEY REFERENCES jobs(id), assignments JSONB, revision_id TEXT REFERENCES semantic_revisions(id), error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now());
