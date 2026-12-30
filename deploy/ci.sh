#!/usr/bin/env bash
# Run in a disposable checkout. Never reuse a live installation.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ ! -e secrets && ! -e .env ]] || { echo "CI requires a clean checkout"; exit 1; }
umask 077
PB_PROJECT="pb-ci-$(openssl rand -hex 8)"
export PB_PROJECT
export PB_WEB_IMAGE=pickbuddy-web:$PB_PROJECT PB_SERVER_IMAGE=pickbuddy-server:$PB_PROJECT PB_AGENT_IMAGE=pickbuddy-agent:$PB_PROJECT
export PB_DISABLE_MODEL_ENV=1 PB_PORT=19443 PB_LISTEN=127.0.0.1
unset PB_DB PB_ROOT PB_CDC PB_INTERNAL PROFILE_MASTER_KEY ARK_API_KEY JUSTONEAPI_TOKEN TAVILY_API_KEY

(
  cd pickbuddy-agent
  uv run --frozen python -m pytest -q tests/test_market_{discovery,local,parity,trace}.py tests/test_provider_env.py
)
mkdir secrets
uv run --project pickbuddy-agent --frozen python - <<'PY'
import json, secrets
from argon2 import PasswordHasher

with open("secrets/admins.json", "x") as f:
    json.dump({role: dict(username=role.lower(), passwordHash=PasswordHasher().hash(secrets.token_hex()))
               for role in ("SUPER_ADMIN", "ADMIN")}, f)
PY
bash deploy/production.sh init 127.0.0.1 "$PB_PORT"
compose() {
  docker compose -p "$PB_PROJECT" --env-file secrets/services.env \
    -f deploy/compose.yaml -f deploy/apps.yaml -f deploy/production.yaml -f deploy/ci.yaml "$@"
}
trap 'compose down -v --timeout 10' EXIT
compose config -q
compose -f deploy/lowmem.yaml config -q
compose build web server agent
compose up -d --no-build --wait --wait-timeout 300
export APP_URL=https://127.0.0.1:$PB_PORT
curl -fsS --cacert secrets/tls/server.crt "$APP_URL/api/health"
mysql=$(compose port mysql 3306)
redis=$(compose port redis 6379)
PB_DB=$(sed -n 's/^PB_DB=//p' secrets/services.env)
export PB_DB
test -n "$PB_DB"
mvn -B -ntp -gs deploy/settings.xml -s deploy/settings.xml -f pickbuddy-server/pom.xml verify \
  -Dtest.mysql.port="${mysql##*:}" -Dtest.redis.port="${redis##*:}"
PB_CI_SMOKE=1 npm --prefix pickbuddy-web test
# A running Canal container can still fail to register as a MySQL replica.
ci_mysql() {
  compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -ubuddy -N pickbuddy'
}
ci_mysql <<<"UPDATE campaign SET title='CI CDC check' ORDER BY id LIMIT 1"
for _ in {1..30}; do
  delivered=$(ci_mysql <<'SQL'
SELECT COUNT(*) FROM inbox i JOIN outbox o USING(event_id)
JOIN campaign c ON c.id=o.body->>'$.ref' AND c.version=o.body->>'$.version'
WHERE c.title='CI CDC check' AND o.topic='catalog.changed' AND o.body->>'$.source'='canal'
  AND o.body->>'$.type'='campaign' AND i.group_id='pb.cache.invalidate';
SQL
  )
  if (( delivered > 0 )); then break; fi
  sleep 1
done
(( delivered > 0 )) || { echo "Canal cache invalidation was not delivered"; exit 1; }
if [[ -n ${GITHUB_OUTPUT:-} ]]; then echo "tag=$PB_PROJECT" >> "$GITHUB_OUTPUT"; fi
