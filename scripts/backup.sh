#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_NAME=""
ENV_FILE=""
COMPOSE_FILES=()
PROFILE=""
METADATA_ONLY=0

usage() {
  echo "Usage: $0 [--production|--dev] [--metadata-only] [--project-name NAME] [--env-file PATH] [-f COMPOSE_FILE]... <destination> [database] [database_user]" >&2
  exit 1
}

read_env_value() {
  local file="$1"
  local key="$2"
  python3 - "$file" "$key" <<'PY'
import pathlib, re, sys
path = pathlib.Path(sys.argv[1])
key = sys.argv[2]
if not path.is_file():
    sys.exit(0)
for line in path.read_text(encoding="utf-8-sig").splitlines():
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
    if m and m.group(1) == key:
        print(m.group(2).strip())
        break
PY
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --production|--prod)
      PROFILE="production"
      shift
      ;;
    --dev)
      PROFILE="dev"
      shift
      ;;
    --metadata-only)
      METADATA_ONLY=1
      shift
      ;;
    --project-name)
      [ "$#" -ge 2 ] || usage
      PROJECT_NAME="$2"
      shift 2
      ;;
    --env-file)
      [ "$#" -ge 2 ] || usage
      ENV_FILE="$2"
      shift 2
      ;;
    -f|--file)
      [ "$#" -ge 2 ] || usage
      COMPOSE_FILES+=("$2")
      shift 2
      ;;
    -h|--help)
      usage
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage
      ;;
    *)
      break
      ;;
  esac
done

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then
  usage
fi

if [ -n "$PROFILE" ]; then
  [ -n "$PROJECT_NAME" ] || PROJECT_NAME="examguardian-${PROFILE}"
  [ -n "$ENV_FILE" ] || ENV_FILE="${ROOT}/.env.${PROFILE}"
  if [ "${#COMPOSE_FILES[@]}" -eq 0 ]; then
    COMPOSE_FILES=("${ROOT}/compose.base.yml" "${ROOT}/compose.${PROFILE}.yml")
  fi
fi

DESTINATION="$1"
DATABASE="${2:-}"
DATABASE_USER="${3:-}"
if [ -z "$DATABASE" ] && [ -n "$ENV_FILE" ]; then
  DATABASE="$(read_env_value "$ENV_FILE" DB_NAME)"
fi
if [ -z "$DATABASE_USER" ] && [ -n "$ENV_FILE" ]; then
  DATABASE_USER="$(read_env_value "$ENV_FILE" DB_USER)"
fi
DATABASE="${DATABASE:-examguardian_db}"
DATABASE_USER="${DATABASE_USER:-postgres}"

if ! [[ "$DATABASE" =~ ^[a-zA-Z0-9_]+$ ]] || ! [[ "$DATABASE_USER" =~ ^[a-zA-Z0-9_]+$ ]]; then
  echo "Invalid database identifier." >&2
  exit 1
fi

TARGET="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$DESTINATION")"
if [ -e "$TARGET" ]; then
  echo "Choose a new empty backup directory: $TARGET" >&2
  exit 1
fi
umask 077
mkdir -p "$TARGET"
chmod 700 "$TARGET"

COMPOSE_ARGS=()
if [ -n "$PROJECT_NAME" ]; then
  COMPOSE_ARGS+=(--project-name "$PROJECT_NAME")
fi
if [ -n "$ENV_FILE" ]; then
  COMPOSE_ARGS+=(--env-file "$ENV_FILE")
fi
if [ "${#COMPOSE_FILES[@]}" -gt 0 ]; then
  for cf in "${COMPOSE_FILES[@]}"; do
    COMPOSE_ARGS+=(-f "$cf")
  done
elif [ -n "${COMPOSE_FILE:-}" ]; then
  IFS=':' read -r -a _env_files <<< "$COMPOSE_FILE"
  for cf in "${_env_files[@]}"; do
    [ -n "$cf" ] && COMPOSE_ARGS+=(-f "$cf")
  done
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
if [ "$METADATA_ONLY" -eq 0 ]; then
  compose cp "api:/app/ExamVideos" "${TARGET}/videos"
  compose cp "api:/app/InferenceImages" "${TARGET}/images"
fi
compose cp "api:/app/credential-keys" "${TARGET}/credential-keys"

BACKUP_CODE='import sqlite3,pathlib,sys; p=pathlib.Path(sys.argv[1]); p.mkdir(); files=list(pathlib.Path("/app/state").glob("*.sqlite3")); [sqlite3.connect(str(f)).backup(sqlite3.connect(str(p/f.name))) for f in files]'
compose exec -T ai_service python -c "$BACKUP_CODE" "$STATE_ARCHIVE"
compose cp "ai_service:${STATE_ARCHIVE}" "${TARGET}/state"

python3 - "$TARGET" "$DATABASE" "$DATABASE_USER" "$METADATA_ONLY" <<'PY'
import datetime, hashlib, json, pathlib, sys

target = pathlib.Path(sys.argv[1]).resolve()
meta = {
    "database": sys.argv[2],
    "databaseUser": sys.argv[3],
    "createdUtc": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
    "format": 1,
    "metadataOnly": sys.argv[4] == "1",
}
(target / "backup.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

checksums = []
for path in sorted(p for p in target.rglob("*") if p.is_file()):
    digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
    checksums.append({"Path": path.relative_to(target).as_posix(), "Hash": digest})
(target / "checksums.json").write_text(json.dumps(checksums, indent=2), encoding="utf-8")
PY

echo "Backup created: ${TARGET}. For a coherent checkpoint, run after active attempts and outboxes have drained."
