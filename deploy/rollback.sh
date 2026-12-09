#!/usr/bin/env bash
# Manual rollback on the VPS:  rollback.sh <staging|production> [release-dir-name]
# Without a name, goes back to the release before the current one. Code only: the
# database is not touched (migrations are add-only). To undo a migration, use
#   .venv/bin/python -m scripts.db_migrate down --steps 1   from the release folder,
# or restore the matching dump from backups/ with pg_restore.
set -euo pipefail
BASE="${API_BASE:-/srv/everest-api/$1}"
SERVICE="${API_SERVICE:-everest-api@$1}"
CUR="$(readlink -f "$BASE/current")"
TARGET="${2:+$BASE/releases/$2}"
if [ -z "$TARGET" ]; then
  TARGET="$(ls -1dt "$BASE"/releases/* | grep -vx "$CUR" | head -1)"
fi
[ -d "$TARGET" ] || { echo "no release to roll back to"; exit 1; }
ln -sfn "$TARGET" "$BASE/current.tmp" && mv -T "$BASE/current.tmp" "$BASE/current"
sudo /bin/systemctl restart "$SERVICE"
echo "now running $(basename "$TARGET")"
