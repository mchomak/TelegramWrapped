CREATE TABLE IF NOT EXISTS annual_calendars (
    revision_id TEXT PRIMARY KEY REFERENCES semantic_revisions(id),
    imported_order BIGSERIAL UNIQUE NOT NULL,
    run_id TEXT NOT NULL REFERENCES runs(id),
    source_id BIGINT NOT NULL REFERENCES source_versions(id),
    bundle_sha256 TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    calendar JSONB NOT NULL,
    UNIQUE (run_id, bundle_sha256)
);

CREATE INDEX IF NOT EXISTS annual_calendars_history ON annual_calendars(run_id, imported_order DESC);

CREATE TABLE IF NOT EXISTS annual_calendar_artifacts (
    revision_id TEXT NOT NULL REFERENCES annual_calendars(revision_id),
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    contents BYTEA NOT NULL,
    PRIMARY KEY (revision_id, name)
);

DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='tw_app') THEN
   REVOKE UPDATE, DELETE ON annual_calendars, annual_calendar_artifacts FROM tw_app;
 END IF;
END $$;
