#!/usr/bin/env bash
# Runs ON THE VPS as the "deploy" user. Called by .github/workflows/backend-deploy.yml.
#   [API_BASE=/path] [API_SERVICE=unit] remote_deploy.sh <staging|production> <release-dir-name>
#
# API_BASE defaults to /srv/everest-api/<env>, API_SERVICE to everest-api@<env>. On the
# Contabo VPS they are /var/www/rideeverest/api and rideeverest-backend (deploy/CONTABO.md).
#
# Layout per environment ($API_BASE):
#   releases/<ts>-<sha>/   one folder per release, each with its own .venv
#   current -> releases/…  what systemd runs
#   shared/.env            secrets, owned by deploy, mode 600 (never in git)
#   backups/               pg_dump before every migration, newest 14 kept
#
# Order: install -> config check -> backup -> migrate -> switch -> restart -> health + smoke.
# Any failure after the switch puts the previous release back. Migrations are add-only,
# so the previous release keeps working against the migrated schema.
set -euo pipefail

ENV_NAME="$1"; REL="$2"
BASE="${API_BASE:-/srv/everest-api/$ENV_NAME}"
NEW="$BASE/releases/$REL"
SERVICE="${API_SERVICE:-everest-api@$ENV_NAME}"
[[ "$BASE" =~ ^/[A-Za-z0-9._/-]+$ && "$SERVICE" =~ ^[A-Za-z0-9@._-]+$ ]] || { echo "bad API_BASE or API_SERVICE"; exit 2; }
PY="$(command -v python3.12 || command -v python3 || true)"
[ -n "$PY" ] || { echo "no python3 on this server"; exit 2; }
[[ "$ENV_NAME" =~ ^(staging|production)$ ]] || { echo "bad environment"; exit 2; }
[ -d "$NEW" ] || { echo "release $NEW missing"; exit 2; }
[ -f "$BASE/shared/.env" ] || { echo "$BASE/shared/.env missing"; exit 2; }

exec 9>"$BASE/deploy.lock"
flock -n 9 || { echo "another deploy is running for $ENV_NAME"; exit 3; }

log() { printf '[deploy %s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
PREV="$(readlink -f "$BASE/current" 2>/dev/null || true)"

set -a; . "$BASE/shared/.env"; set +a
PORT="${PORT:-5000}"

log "installing $REL"
"$PY" -m venv "$NEW/.venv"
"$NEW/.venv/bin/pip" install -q --upgrade pip
"$NEW/.venv/bin/pip" install -q -r "$NEW/requirements.txt"
ln -sfn "$BASE/shared/.env" "$NEW/.env"

log "checking configuration"
( cd "$NEW" && .venv/bin/python -c "import backend.config" )   # refuses missing/published JWT secret

log "backing up database"
mkdir -p "$BASE/backups"
PGPASSWORD="$PGPASSWORD" pg_dump -Fc -h "$PGHOST" -p "${PGPORT:-5432}" -U "$PGUSER" "$PGDATABASE" \
  > "$BASE/backups/$(date -u +%Y%m%d%H%M%S)-before-$REL.dump"
ls -1t "$BASE"/backups/*.dump | tail -n +15 | xargs -r rm -f

log "migrating"
( cd "$NEW" && .venv/bin/python -m scripts.db_migrate up )

switch_to() {
  ln -sfn "$1" "$BASE/current.tmp" && mv -T "$BASE/current.tmp" "$BASE/current"
  sudo /bin/systemctl restart "$SERVICE"
}

healthy() {
  for _ in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      # smoke: public read works, admin read is refused without a token
      [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/fleet")" = "200" ] || return 1
      [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/admin/overview")" = "401" ] || return 1
      return 0
    fi
    sleep 1
  done
  return 1
}

log "switching to $REL"
switch_to "$NEW"
if healthy; then
  log "healthy"
  ls -1dt "$BASE"/releases/* | tail -n +6 | xargs -r rm -rf
  exit 0
fi

log "health check FAILED"
if [ -n "$PREV" ] && [ -d "$PREV" ]; then
  log "rolling back to $(basename "$PREV")"
  switch_to "$PREV"
  healthy && log "rollback healthy" || log "ROLLBACK ALSO UNHEALTHY: check 'journalctl -u $SERVICE'"
fi
exit 1
