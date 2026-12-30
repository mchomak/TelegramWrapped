CREATE TABLE IF NOT EXISTS accounts (account_namespace TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS chats (account_namespace TEXT NOT NULL REFERENCES accounts(account_namespace), chat_id TEXT NOT NULL, PRIMARY KEY(account_namespace,chat_id));
CREATE TABLE IF NOT EXISTS participants (source_id BIGINT NOT NULL REFERENCES source_versions(id), actor_id TEXT NOT NULL, display_name TEXT, PRIMARY KEY(source_id,actor_id));
CREATE TABLE IF NOT EXISTS confirmed_aliases (account_namespace TEXT NOT NULL REFERENCES accounts(account_namespace), actor_id TEXT NOT NULL, alias TEXT NOT NULL, PRIMARY KEY(account_namespace,actor_id,alias));
INSERT INTO accounts SELECT DISTINCT account_namespace FROM source_versions ON CONFLICT DO NOTHING;
INSERT INTO chats SELECT DISTINCT account_namespace,chat_id FROM source_versions ON CONFLICT DO NOTHING;
INSERT INTO participants SELECT DISTINCT ON (source_id,actor_id) source_id,actor_id,payload->>'actor_name' FROM messages WHERE actor_id IS NOT NULL ON CONFLICT DO NOTHING;
