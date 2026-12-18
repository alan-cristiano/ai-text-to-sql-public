#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "erro: .env não encontrado (copie de .env.example e preencha)" >&2
  exit 1
fi
set -a
source .env
set +a
: "${APP_OWNER_PASSWORD:?defina APP_OWNER_PASSWORD no .env}"
: "${READONLY_PASSWORD:?defina READONLY_PASSWORD no .env}"

DATABASES=(text_to_sql text_to_sql_test)

psql_as() {
  local user="$1" db="$2"
  shift 2
  docker compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U "$user" -d "$db" "$@"
}

docker compose up -d --wait postgres >/dev/null

echo "papéis: aplicando database/roles.sql"
psql_as postgres postgres \
  -v app_owner_password="$APP_OWNER_PASSWORD" \
  -v readonly_password="$READONLY_PASSWORD" \
  < database/roles.sql

for db in "${DATABASES[@]}"; do
  echo "$db: recriando banco"
  psql_as postgres postgres <<SQL
DROP DATABASE IF EXISTS $db WITH (FORCE);
CREATE DATABASE $db OWNER app_owner;
REVOKE ALL ON DATABASE $db FROM PUBLIC;
GRANT CONNECT ON DATABASE $db TO readonly_user;
SQL

  echo "$db: aplicando database/schema.sql e database/seed.sql como app_owner"
  psql_as app_owner "$db" < database/schema.sql
  psql_as app_owner "$db" < database/seed.sql
done

echo "ok: bancos ${DATABASES[*]} recriados"
