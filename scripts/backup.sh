#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then
  echo "Usage: $0 <destination> [database] [database_user]" >&2
  exit 1
fi

DESTINATION="$1"
DATABASE="${2:-examguardian_db}"
DATABASE_USER="${3:-postgres}"

if ! [[ "$DATABASE" =~ ^[a-zA-Z0-9_]+$ ]] || ! [[ "$DATABASE_USER" =~ ^[a-zA-Z0-9_]+$ ]]; then
  echo "Invalid database identifier." >&2
  exit 1
fi

TARGET="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$DESTINATION")"
if [ -e "$TARGET" ]; then
  echo "Choose a new empty backup directory: $TARGET" >&2
  exit 1
fi
mkdir -p "$TARGET"

COMPOSE_ARGS=()
if [ -n "${COMPOSE_FILE:-}" ]; then
  COMPOSE_ARGS=(-f "$COMPOSE_FILE")
fi

compose() {
  docker compose "${COMPOSE_ARGS[@]}" "$@"
}

TOKEN="$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
DB_ARCHIVE="/tmp/examguardian-${TOKEN}.dump"
STATE_ARCHIVE="/tmp/backup-${TOKEN}"

cleanup() {
  compose exec -T db rm -f "$DB_ARCHIVE" >/dev/null 2>&1 || true
  compose exec -T ai_service python -c 'import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' "$STATE_ARCHIVE" >/dev/null 2>&1 || true
}
trap cleanup EXIT

compose exec -T db pg_dump -U "$DATABASE_USER" -d "$DATABASE" -Fc -f "$DB_ARCHIVE"
compose cp "db:${DB_ARCHIVE}" "${TARGET}/database.dump"
compose cp "api:/app/ExamVideos" "${TARGET}/videos"
compose cp "api:/app/InferenceImages" "${TARGET}/images"
compose cp "api:/app/credential-keys" "${TARGET}/credential-keys"

BACKUP_CODE='import sqlite3,pathlib,sys; p=pathlib.Path(sys.argv[1]); p.mkdir(); files=list(pathlib.Path("/app/state").glob("*.sqlite3")); [sqlite3.connect(str(f)).backup(sqlite3.connect(str(p/f.name))) for f in files]'
compose exec -T ai_service python -c "$BACKUP_CODE" "$STATE_ARCHIVE"
compose cp "ai_service:${STATE_ARCHIVE}" "${TARGET}/state"

python3 - "$TARGET" "$DATABASE" "$DATABASE_USER" <<'PY'
import datetime, hashlib, json, pathlib, sys

target = pathlib.Path(sys.argv[1]).resolve()
meta = {
    "database": sys.argv[2],
    "databaseUser": sys.argv[3],
    "createdUtc": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
    "format": 1,
}
(target / "backup.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

checksums = []
for path in sorted(p for p in target.rglob("*") if p.is_file()):
    digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
    checksums.append({"Path": path.relative_to(target).as_posix(), "Hash": digest})
(target / "checksums.json").write_text(json.dumps(checksums, indent=2), encoding="utf-8")
PY

echo "Backup created: ${TARGET}. For a coherent checkpoint, run after active attempts and outboxes have drained."
