#!/usr/bin/env bash

set -euo pipefail

EXPECTED_DB="text_to_sql_test"

database_name() {
  local url="${1%%\?*}" 
  echo "${url##*/}"
}

status=0
for var in DATABASE_URL READONLY_DATABASE_URL; do
  url="${!var:-}"
  if [[ -z "$url" ]]; then
    echo "gate: $var não definida (configure o .env.test a partir do .env.test.example)" >&2
    status=1
    continue
  fi
  db="$(database_name "$url")"
  if [[ "$db" != "$EXPECTED_DB" ]]; then
    echo "gate: $var aponta para o banco '$db'; os testes de integração exigem '$EXPECTED_DB'" >&2
    status=1
  fi
done

if [[ "$status" -ne 0 ]]; then
  echo "gate: abortado, nenhum teste de integração foi executado" >&2
  exit 1
fi
echo "gate: ok ($EXPECTED_DB)"
