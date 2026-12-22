#!/usr/bin/env bash
# Dump production PostgreSQL, copy it to Azure Blob and read it back.
# The manifest is uploaded last: a run without manifest.json is incomplete.
set -euo pipefail
umask 077

kind="${1:-daily}"
case "$kind" in daily | manual) ;; *) echo "usage: $0 [daily|manual]" >&2; exit 2 ;; esac

APP_DIR="${APP_DIR:-$HOME/se-project}"
CONTAINER_URL="${BACKUP_CONTAINER_URL:?set BACKUP_CONTAINER_URL}"
export SE_ENV_FILE="${SE_ENV_FILE:-$HOME/se-project-config/.env}"
export SE_AUTH_ENV_FILE="${SE_AUTH_ENV_FILE:-$HOME/se-project-config/.env.auth}"

exec 9>"${XDG_RUNTIME_DIR:-/tmp}/se-postgres-backup-$(id -u).lock"
flock -n 9 || { echo "another backup is running" >&2; exit 1; }

work="$(mktemp -d "$HOME/.se-backup.XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
export AZCOPY_AUTO_LOGIN_TYPE=MSI
export AZCOPY_LOG_LOCATION="$work/azcopy" AZCOPY_JOB_PLAN_LOCATION="$work/azcopy"

compose() { docker compose -f "$APP_DIR/docker-compose.prod.yml" "$@"; }
query() {
  # shellcheck disable=SC2016
  compose exec -T db sh -eu -c \
    'exec psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' _ "$1" </dev/null
}
copy() { azcopy copy "$1" "$2" --log-level=ERROR --output-level=quiet "${@:3}"; }

db_bytes="$(query 'select pg_database_size(current_database())')"
free_bytes="$(df --output=avail -B1 "$work" | tail -1)"
# Room for the dump and the copy that is read back, plus 1 GiB for the services.
if ((free_bytes < 2 * db_bytes + 1073741824)); then
  echo "not enough disk space: $free_bytes bytes free" >&2
  exit 1
fi

started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
run_id="$(date -u +%Y%m%dT%H%M%SZ)"
dump="$work/ai07.dump"
remote="$CONTAINER_URL/$kind/$run_id"

# shellcheck disable=SC2016
compose exec -T db sh -eu -c 'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' </dev/null >"$dump"
test -s "$dump"
compose exec -T db pg_restore --list <"$dump" >/dev/null
sha="$(sha256sum "$dump" | cut -d' ' -f1)"
size="$(stat -c %s "$dump")"

copy "$dump" "$remote/ai07.dump" --put-md5
copy "$remote/ai07.dump" "$work/readback.dump"
echo "$sha  $work/readback.dump" | sha256sum --check --quiet

jq -n \
  --arg run_id "$run_id" --arg kind "$kind" --arg started_at "$started" \
  --arg verified_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg database "$(query 'select current_database()')" \
  --arg postgres "$(query 'show server_version')" \
  --arg pgvector "$(query "select extversion from pg_extension where extname = 'vector'")" \
  --arg migration "$(query 'select version_num from hus_alembic_version')" \
  --arg db_image "$(docker inspect --format '{{.Image}}' "$(compose ps -q db)")" \
  --arg app_commit "$(git -C "$APP_DIR" rev-parse HEAD)" \
  --arg sha256 "$sha" --argjson bytes "$size" \
  '$ARGS.named + {file: "ai07.dump"}' >"$work/manifest.json"
copy "$work/manifest.json" "$remote/manifest.json"

echo "backup complete: $kind/$run_id bytes=$size sha256=$sha"
