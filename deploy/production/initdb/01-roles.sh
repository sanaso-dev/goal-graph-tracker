#!/bin/sh
# 初回起動時だけ実行される。POSTGRES_USER を schema 管理用（owner）とし、
# 通常利用の gg_app ロールを作る。table への権限付与は schema.sql（Phase 1）が行う。
set -eu
: "${GG_APP_PASSWORD:?GG_APP_PASSWORD is required}"
psql -v ON_ERROR_STOP=1 -v app_password="$GG_APP_PASSWORD" \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE gg_app LOGIN PASSWORD :'app_password';
REVOKE ALL ON DATABASE goalgraph FROM PUBLIC;
GRANT CONNECT ON DATABASE goalgraph TO gg_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO gg_app;
SQL
