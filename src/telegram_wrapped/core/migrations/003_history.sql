CREATE INDEX IF NOT EXISTS source_versions_scope_latest ON source_versions(account_namespace,chat_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS runs_source_latest ON runs(source_id,created_at DESC,id DESC);
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='tw_app') THEN
   REVOKE UPDATE, DELETE ON source_versions, messages, reactions, media, asr, runs, metric_results, comparisons FROM tw_app;
 END IF;
END $$;
