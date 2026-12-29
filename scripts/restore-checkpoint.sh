#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "Usage: $0 <backup_directory> <destination> [port]" >&2
  exit 1
fi

BACKUP_DIR="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$1")"
TARGET="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$2")"
PORT="${3:-55433}"

if [ -e "$TARGET" ]; then
  echo "Restore requires a new empty directory: $TARGET" >&2
  exit 1
fi
if ! [[ "$PORT" =~ ^[0-9]+$ ]] || [ "$PORT" -lt 1024 ] || [ "$PORT" -gt 65535 ]; then
  echo "Invalid local test port: $PORT" >&2
  exit 1
fi

python3 - "$BACKUP_DIR" <<'PY'
import hashlib, json, pathlib, sys

backup = pathlib.Path(sys.argv[1]).resolve()
entries = json.loads((backup / "checksums.json").read_text(encoding="utf-8"))
for entry in entries:
    rel = entry["Path"].replace("\\", "/")
    candidate = (backup / rel).resolve()
    try:
        candidate.relative_to(backup)
    except ValueError as exc:
        raise SystemExit(f"Archive path escapes backup directory: {entry['Path']}") from exc
    actual = hashlib.sha256(candidate.read_bytes()).hexdigest().upper()
    if actual != entry["Hash"].upper():
        raise SystemExit(f"Backup checksum mismatch: {entry['Path']}")
PY

METADATA_ONLY="$(python3 - "$BACKUP_DIR" <<'PY'
import json, pathlib, sys
meta_path = pathlib.Path(sys.argv[1]) / "backup.json"
meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
print("1" if meta.get("metadataOnly") else "0")
PY
)"

mkdir -p "$TARGET"
cp -a "${BACKUP_DIR}/state" "${TARGET}/state"
for folder in videos images; do
  if [ -d "${BACKUP_DIR}/${folder}" ]; then
    cp -a "${BACKUP_DIR}/${folder}" "${TARGET}/${folder}"
  elif [ "$METADATA_ONLY" -eq 1 ]; then
    mkdir -p "${TARGET}/${folder}"
  else
    echo "Backup folder missing: ${folder}" >&2
    exit 1
  fi
done
if [ -d "${BACKUP_DIR}/credential-keys" ]; then
  cp -a "${BACKUP_DIR}/credential-keys" "${TARGET}/credential-keys"
fi

SUFFIX="$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
NAME="examguardian-restore-${SUFFIX}"
SECRET="$(python3 -c 'import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())')"
ENV_FILE="${TARGET}/.restore.env"
umask 077
trap 'rm -f "$ENV_FILE"' EXIT
printf 'POSTGRES_PASSWORD=%s\n' "$SECRET" > "$ENV_FILE"

docker run --detach --name "$NAME" \
  --env-file "$ENV_FILE" \
  -e POSTGRES_USER=restore \
  -e POSTGRES_DB=examguardian_restore \
  -p "127.0.0.1:${PORT}:5432" \
  --mount "type=volume,source=${NAME}-data,target=/var/lib/postgresql/data" \
  postgres:16-alpine >/dev/null
rm -f "$ENV_FILE"

READY=0
for _ in $(seq 1 30); do
  if docker exec "$NAME" pg_isready -U restore -d examguardian_restore >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done
if [ "$READY" -ne 1 ]; then
  echo "Restore database did not become ready." >&2
  exit 1
fi

docker cp "${BACKUP_DIR}/database.dump" "${NAME}:/tmp/database.dump"
docker exec "$NAME" pg_restore -U restore -d examguardian_restore --no-owner --no-privileges --exit-on-error /tmp/database.dump
docker exec "$NAME" rm -f /tmp/database.dump >/dev/null 2>&1 || true

python3 - "$TARGET" "$NAME" "$PORT" "$BACKUP_DIR" "$METADATA_ONLY" <<'PY'
import json, pathlib, sys

target = pathlib.Path(sys.argv[1])
meta = {
    "container": sys.argv[2],
    "dataVolume": f"{sys.argv[2]}-data",
    "port": int(sys.argv[3]),
    "database": "examguardian_restore",
    "user": "restore",
    "sourceBackup": sys.argv[4],
    "metadataOnly": sys.argv[5] == "1",
}
(target / "restore.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
PY

echo "Restored into isolated container ${NAME} on localhost:${PORT}. Media and inference state: ${TARGET}. Original deployment is unchanged."
