#!/bin/sh
# Encrypted backup of one client's data (git repo, evidence, datasets, portal app.db). Run from the backup profile or cron.
# Needs: age (https://age-encryption.org). BACKUP_AGE_RECIPIENT is a PUBLIC key; the private key is never on this host.
set -eu
: "${TRUST_CLIENT:?}" "${BACKUP_AGE_RECIPIENT:?}"
SRC="${TRUST_HOME:-/data}/clients/${TRUST_CLIENT}"
OUT="${BACKUP_OUT:-/backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Consistent copy of the SQLite state (WAL-safe) instead of copying the live file.
mkdir -p "$TMP/clients/${TRUST_CLIENT}"
cp -a "$SRC/." "$TMP/clients/${TRUST_CLIENT}/"
if [ -f "$SRC/portal/app.db" ]; then
  python - "$SRC/portal/app.db" "$TMP/clients/${TRUST_CLIENT}/portal/app.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
fi
tar -C "$TMP" -cf - . | age -r "$BACKUP_AGE_RECIPIENT" -o "$OUT/${TRUST_CLIENT}-${STAMP}.tar.age"
echo "backup written: ${TRUST_CLIENT}-${STAMP}.tar.age"
