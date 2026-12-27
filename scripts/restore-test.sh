#!/usr/bin/env bash
# SEC-FPA-010: verify an encrypted backup is decryptable + structurally
# sound WITHOUT touching production. Full restore rehearsal procedure:
# docs/DEVOPS.md (quarterly, scratch host).
#
#   BACKUP_ENCRYPTION=age AGE_IDENTITY_FILE=/path/offhost-key.txt \
#     ./scripts/restore-test.sh backup/fpa-YYYY-MM-DD.dump.age
#   BACKUP_ENCRYPTION=openssl BACKUP_PASSPHRASE_FILE=/etc/fpa-backup.pass \
#     ./scripts/restore-test.sh backup/fpa-YYYY-MM-DD.dump.enc
# `--dry-run <file>` prints the checks without decrypting.
set -euo pipefail

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && { DRY_RUN=1; shift; }
FILE="${1:?usage: restore-test.sh [--dry-run] <encrypted-dump>}"
ENC="${BACKUP_ENCRYPTION:-}"

decrypt() {
  case "$ENC" in
    age)
      [ -n "${AGE_IDENTITY_FILE:-}" ] || { echo "AGE_IDENTITY_FILE required" >&2; exit 2; }
      age -d -i "$AGE_IDENTITY_FILE" "$FILE" ;;
    openssl)
      if [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
        openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$BACKUP_PASSPHRASE_FILE" -in "$FILE"
      elif [ -n "${BACKUP_PASSPHRASE:-}" ]; then
        openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "$FILE"
      else echo "BACKUP_PASSPHRASE_FILE or BACKUP_PASSPHRASE required" >&2; exit 2; fi ;;
    *) echo "BACKUP_ENCRYPTION must be 'age' or 'openssl'" >&2; exit 2 ;;
  esac
}

if [ "$DRY_RUN" = 1 ]; then
  echo "DRY-RUN: decrypt($ENC) $FILE | pg_restore --list (TOC check) + sha256 vs SHA256SUMS if present"
  exit 0
fi
[ -f "$FILE" ] || { echo "not found: $FILE" >&2; exit 1; }

# Checksum first (if recorded), then decrypt + list the dump TOC.
SUMS="$(dirname "$FILE")/SHA256SUMS"
if [ -f "$SUMS" ]; then
  (cd "$(dirname "$FILE")" && grep -F " $(basename "$FILE")" SHA256SUMS | sha256sum -c -)
fi
TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT; chmod 600 "$TMP"
decrypt > "$TMP"
if command -v pg_restore >/dev/null; then
  pg_restore --list "$TMP" > /dev/null
else
  docker run --rm -i postgres:16.6-alpine pg_restore --list < "$TMP" > /dev/null
fi
echo "restore-test ok: $FILE decrypts and pg_restore TOC is readable"
echo "NOTE: TOC check only — do the full scratch-host restore rehearsal quarterly (docs/DEVOPS.md)."
