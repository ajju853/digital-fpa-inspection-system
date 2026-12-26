"""Password-reset email delivery (FPA-QA-016).

Delivery is configured purely from the environment so no paid service is
assumed and ``app/config.py`` needs no change:

- ``SMTP_HOST`` set  -> real SMTP send (``SMTP_PORT`` default 587,
  ``SMTP_USERNAME`` / ``SMTP_PASSWORD`` optional auth, ``SMTP_FROM``
  default ``no-reply@localhost``, ``SMTP_USE_TLS`` default true =
  STARTTLS, ``SMTP_USE_SSL`` true = implicit TLS, ``SMTP_TIMEOUT_SECONDS``
  default 10).
- ``SMTP_HOST`` unset, non-production -> console/dev stub: the reset
  link is written to the application log so a developer can complete
  the flow locally. This is the ONLY path that ever logs a token.
- ``SMTP_HOST`` unset, production (``APP_ENV``/``ENVIRONMENT`` =
  production/prod) -> nothing is sent and the token is NEVER logged;
  an error without the token is logged instead. The forgot-password
  endpoint still returns its generic response (no enumeration, and a
  misconfigured mailer must not leak account existence either).

``PASSWORD_RESET_BASE_URL`` (optional) is prefixed to the token to form
the link in the email, e.g. ``https://fpa.example/reset-password?token=``.
Without it the email carries the bare token, which the mobile
forgot-password screen accepts directly.
"""
import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("fpa.email")

_PRODUCTION = {"production", "prod"}


def _is_production(env) -> bool:
    raw = env.get("APP_ENV") or env.get("ENVIRONMENT") or "development"
    return str(raw).strip().lower() in _PRODUCTION


def _truthy(value, default=False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def reset_link(token: str, env=None) -> str:
    env = os.environ if env is None else env
    base = (env.get("PASSWORD_RESET_BASE_URL") or "").strip()
    return f"{base}{token}" if base else token


def send_password_reset_email(to_email: str, token: str, env=None) -> str:
    """Send (or stub) one reset email. Returns the delivery mode:
    ``"smtp"``, ``"console"`` or ``"not_configured"``. Raises only on a
    real SMTP failure so the caller can audit it; the caller must still
    return the generic response either way."""
    env = os.environ if env is None else env
    host = (env.get("SMTP_HOST") or "").strip()
    link = reset_link(token, env)
    if not host:
        if _is_production(env):
            # Never log the token/link in production.
            logger.error(
                "Password reset requested but SMTP_HOST is not configured; "
                "email not sent (configure SMTP_* env vars, see "
                "docs/PUSH-AND-PASSWORD-RESET.md)")
            return "not_configured"
        logger.warning(
            "[dev console email stub] Password reset for %s: %s "
            "(set SMTP_HOST for real delivery)", to_email, link)
        return "console"

    msg = EmailMessage()
    msg["Subject"] = "Digital FPA — password reset"
    msg["From"] = (env.get("SMTP_FROM") or "no-reply@localhost").strip()
    msg["To"] = to_email
    ttl = env.get("PASSWORD_RESET_TOKEN_TTL_MINUTES", "30")
    msg.set_content(
        "A password reset was requested for your Digital FPA account.\n\n"
        f"Reset token / link (valid {ttl} minutes, single use):\n{link}\n\n"
        "Open the app, tap \"Forgot password\", and enter this token with "
        "your new password. If you did not request this, ignore this "
        "email — your password is unchanged.\n")
    port = int(env.get("SMTP_PORT", "587"))
    timeout = float(env.get("SMTP_TIMEOUT_SECONDS", "10"))
    smtp_cls = smtplib.SMTP_SSL if _truthy(env.get("SMTP_USE_SSL")) else smtplib.SMTP
    with smtp_cls(host, port, timeout=timeout) as smtp:
        if smtp_cls is smtplib.SMTP and _truthy(env.get("SMTP_USE_TLS"), default=True):
            smtp.starttls()
        username = (env.get("SMTP_USERNAME") or "").strip()
        if username:
            smtp.login(username, env.get("SMTP_PASSWORD") or "")
        smtp.send_message(msg)
    return "smtp"
