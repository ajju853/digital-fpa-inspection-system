#!/usr/bin/env bash
# SEC-FPA-010: encrypted, automated backup (DB + photo volume) with retention.
#
# Encryption (pick one; plaintext backups are refused):
#   age:     BACKUP_ENCRYPTION=age AGE_RECIPIENT=age1...   (public key only
#            on this host; private identity stays OFF-host)
#   openssl: BACKUP_ENCRYPTION=openssl BACKUP_PASSPHRASE_FILE=/etc/fpa-backup.pass
#            (chmod 600; or BACKUP_PASSPHRASE env var — file preferred)
#
# Other env: BACKUP_DIR (default ./backup), FPA_BACKUP_PASSWORD (required,
# read-only fpa_backup role), PHOTODATA_VOLUME (default: auto-detect the
# *_photodata volume), BACKUP_RETENTION_DAYS (35), BACKUP_MONTHLY_DAYS (400).
# Retention: daily backups pruned after RETENTION_DAYS, 1st-of-month kept
# MONTHLY_DAYS, 1-Jan kept forever (7-year archival target — copy those
# off-host to immutable storage; see docs/DEVOPS.md). Pruning only ever
# touches fpa-*.enc / photos-*.enc inside BACKUP_DIR.
#
# Schedule example (host cron, nightly 02:15):
#   15 2 * * * cd /opt/digital-fpa && set -a && . ./.env && set +a && \
#     BACKUP_ENCRYPTION=age AGE_RECIPIENT=age1... ./scripts/backup.sh >> backup/backup.log 2>&1
# `--dry-run` prints what would happen without dumping or deleting.
set -euo pipefail

DRY_RUN=0; PRUNE_ONLY=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1
[ "${1:-}" = "--prune-only" ] && PRUNE_ONLY=1
BACKUP_DIR="${BACKUP_DIR:-./backup}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-35}"
MONTHLY_DAYS="${BACKUP_MONTHLY_DAYS:-400}"
STAMP="$(date +%F)"
ENC="${BACKUP_ENCRYPTION:-}"

case "$ENC" in
  age)
    [ -n "${AGE_RECIPIENT:-}" ] || { echo "AGE_RECIPIENT required for age encryption" >&2; exit 2; }
    [ "$DRY_RUN" = 1 ] || command -v age >/dev/null || { echo "age binary not found" >&2; exit 2; }
    EXT="age" ;;
  openssl)
    if [ -z "${BACKUP_PASSPHRASE_FILE:-}" ] && [ -z "${BACKUP_PASSPHRASE:-}" ]; then
      echo "BACKUP_PASSPHRASE_FILE (preferred) or BACKUP_PASSPHRASE required" >&2; exit 2
    fi
    EXT="enc" ;;
  *) echo "BACKUP_ENCRYPTION must be 'age' or 'openssl' (plaintext refused)" >&2; exit 2 ;;
esac
[ "$PRUNE_ONLY" = 1 ] || [ -n "${FPA_BACKUP_PASSWORD:-}" ] || { echo "FPA_BACKUP_PASSWORD required (fpa_backup role)" >&2; exit 2; }

encrypt() {  # stdin -> stdout
  if [ "$ENC" = age ]; then
    age -r "$AGE_RECIPIENT"
  elif [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:$BACKUP_PASSPHRASE_FILE"
  else
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_PASSPHRASE
  fi
}

DB_OUT="$BACKUP_DIR/fpa-$STAMP.dump.$EXT"
PHOTO_OUT="$BACKUP_DIR/photos-$STAMP.tar.gz.$EXT"
VOLUME="${PHOTODATA_VOLUME:-$(docker volume ls -q 2>/dev/null | grep -E '_photodata$' | head -1 || true)}"

if [ "$DRY_RUN" = 1 ]; then
  echo "DRY-RUN: pg_dump -U fpa_backup -d fpa -Fc | encrypt($ENC) > $DB_OUT"
  echo "DRY-RUN: tar photodata volume '${VOLUME:-<auto-detect>}' | encrypt($ENC) > $PHOTO_OUT"
  echo "DRY-RUN: sha256sums appended; prune daily>${RETENTION_DAYS}d monthly>${MONTHLY_DAYS}d (Jan-1 kept)"
  exit 0
fi

if [ "$PRUNE_ONLY" = 0 ]; then
mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
umask 077
# DB dump as the read-only backup role (never the superuser).
docker compose exec -T -e PGPASSWORD="$FPA_BACKUP_PASSWORD" db \
  pg_dump -U fpa_backup -d fpa -Fc | encrypt > "$DB_OUT.tmp"
mv "$DB_OUT.tmp" "$DB_OUT"
# Photo/report storage volume, read-only.
[ -n "$VOLUME" ] || { echo "photodata volume not found; set PHOTODATA_VOLUME" >&2; exit 1; }
docker run --rm -v "$VOLUME:/data:ro" alpine:3.20 \
  tar czf - -C /data . | encrypt > "$PHOTO_OUT.tmp"
mv "$PHOTO_OUT.tmp" "$PHOTO_OUT"
chmod 600 "$DB_OUT" "$PHOTO_OUT"
(cd "$BACKUP_DIR" && sha256sum "$(basename "$DB_OUT")" "$(basename "$PHOTO_OUT")" >> SHA256SUMS)

fi
# Retention prune (see header; also runnable alone via --prune-only).
# Age in days from file mtime.
now="$(date +%s)"
for f in "$BACKUP_DIR"/fpa-*.dump."$EXT" "$BACKUP_DIR"/photos-*.tar.gz."$EXT"; do
  [ -e "$f" ] || continue
  base="$(basename "$f")"
  case "$base" in *-01-01.*) continue ;; esac          # yearly archive: keep
  age_days=$(( (now - $(stat -c %Y "$f")) / 86400 ))
  limit="$RETENTION_DAYS"
  case "$base" in *-01.*) limit="$MONTHLY_DAYS" ;; esac # 1st-of-month: keep longer
  if [ "$age_days" -gt "$limit" ]; then echo "pruning $base (${age_days}d > ${limit}d)"; rm -f "$f"; fi
done
[ "$PRUNE_ONLY" = 1 ] && { echo "prune ok"; exit 0; }
echo "backup ok: $DB_OUT $PHOTO_OUT (copy off-host; verify with scripts/restore-test.sh)"
