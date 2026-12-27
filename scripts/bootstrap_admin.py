#!/usr/bin/env python3
"""SEC-FPA-011: one-time production Administrator bootstrap.

Creates the FIRST real Administrator account. There is deliberately no
default/known password and no demo seeding in production:

* Refuses if any ADMINISTRATOR user already exists (one-time only;
  further admins are created in-app by that admin).
* Refuses demo usernames (admin/inspector01/qe01/qm01) and refuses to run
  in production while SEED_DEMO_USERS is enabled.
* Password from BOOTSTRAP_ADMIN_PASSWORD env or an interactive prompt
  (never argv — argv is visible in `ps`), >= 14 chars, and the account is
  flagged must_change_password so it is rotated at first login.

Run inside the api container (app code + fpa_app DML rights; roles must
already be seeded by a normal api start):

  docker compose run --rm -v "$PWD/scripts:/scripts:ro" \
    -e BOOTSTRAP_ADMIN_USERNAME=<name> -e BOOTSTRAP_ADMIN_FULL_NAME="<name>" \
    -e BOOTSTRAP_ADMIN_PASSWORD api python /scripts/bootstrap_admin.py

(`-e BOOTSTRAP_ADMIN_PASSWORD` with no value passes the host env through
without putting the secret in argv/history.) `--dry-run` validates the
inputs and refusals that don't need the DB, then exits.
"""
import argparse
import getpass
import os
import sys

DEMO_USERNAMES = frozenset({"admin", "inspector01", "qe01", "qm01"})
MIN_PASSWORD = 14
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _is_production() -> bool:
    env = (os.environ.get("APP_ENV") or os.environ.get("ENVIRONMENT")
           or "development").strip().lower()
    return env in ("production", "prod")


def validate(username: str, password: str) -> list:
    problems = []
    if not (3 <= len(username) <= 64):
        problems.append("username must be 3-64 characters")
    if _is_production() and username.lower() in DEMO_USERNAMES:
        problems.append(f"'{username}' is a demo username; refused in production")
    if _is_production() and os.environ.get(
            "SEED_DEMO_USERS", "").strip().lower() in _TRUTHY:
        problems.append("SEED_DEMO_USERS is enabled; unset it in production first")
    if len(password) < MIN_PASSWORD:
        problems.append(f"password must be at least {MIN_PASSWORD} characters")
    if password.lower() in DEMO_USERNAMES or "demo" in password.lower():
        problems.append("password must not be a demo/known value")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--username", default=os.environ.get("BOOTSTRAP_ADMIN_USERNAME", ""))
    ap.add_argument("--full-name", default=os.environ.get("BOOTSTRAP_ADMIN_FULL_NAME", ""))
    ap.add_argument("--email", default=os.environ.get("BOOTSTRAP_ADMIN_EMAIL") or None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    username = args.username.strip()
    if not username or not args.full_name.strip():
        print("bootstrap_admin: --username and --full-name are required "
              "(or BOOTSTRAP_ADMIN_USERNAME / BOOTSTRAP_ADMIN_FULL_NAME)",
              file=sys.stderr)
        return 2
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD") or ""
    if not password and not args.dry_run:
        password = getpass.getpass("New Administrator password: ")
        if password != getpass.getpass("Repeat password: "):
            print("bootstrap_admin: passwords do not match", file=sys.stderr)
            return 2
    problems = validate(username, password or "x" * MIN_PASSWORD)
    if args.dry_run and not password:
        problems = [p for p in problems if "password" not in p]
    if problems:
        for p in problems:
            print(f"bootstrap_admin: REFUSED: {p}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(f"bootstrap_admin: dry-run ok for '{username}' "
              f"(production={_is_production()}); no DB write")
        return 0

    # Imported late so --dry-run / validation work without the app env.
    sys.path.insert(0, os.environ.get("APP_HOME", "/app"))
    from app import models
    from app.database import SessionLocal
    from app.security import hash_password

    db = SessionLocal()
    try:
        role = db.query(models.Role).filter_by(code="ADMINISTRATOR").first()
        if role is None:
            print("bootstrap_admin: ADMINISTRATOR role not seeded yet; "
                  "start the api once (seed runs on startup), then retry",
                  file=sys.stderr)
            return 1
        existing_admin = (
            db.query(models.User)
            .join(models.UserRole, models.UserRole.user_id == models.User.id)
            .filter(models.UserRole.role_id == role.id)
            .first())
        if existing_admin is not None:
            print("bootstrap_admin: REFUSED: an Administrator already exists "
                  "(one-time bootstrap); create further admins in-app",
                  file=sys.stderr)
            return 1
        if db.query(models.User).filter_by(username=username).first():
            print(f"bootstrap_admin: REFUSED: username '{username}' exists",
                  file=sys.stderr)
            return 1
        user = models.User(
            username=username, full_name=args.full_name.strip(),
            email=args.email, password_hash=hash_password(password),
            is_active=True, must_change_password=True)
        db.add(user)
        db.flush()
        user.roles.append(role)
        db.flush()
        try:
            from app.services import audit
            audit(db, user, "ADMIN_BOOTSTRAPPED", "user", user.id)
        except Exception as exc:  # audit must not block first-admin creation
            print(f"bootstrap_admin: WARNING audit entry failed: {exc}",
                  file=sys.stderr)
        db.commit()
    finally:
        db.close()
    print(f"bootstrap_admin: Administrator '{username}' created; "
          "password change required at first login")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
