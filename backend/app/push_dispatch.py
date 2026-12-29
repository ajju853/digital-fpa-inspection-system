"""Push-notification dispatch abstraction (FPA-QA-016).

Honest state: there is NO real FCM/APNs delivery in this codebase.
Real push needs company-owned Firebase/APNs credentials, which do not
exist here, so the only sender is the sandbox sender: it records every
would-be dispatch in ``push_dispatch_log`` and marks the notification
``SENT_SANDBOX``. It never contacts Apple/Google and must never be
described as real push. Exact production integration steps are in
``docs/PUSH-AND-PASSWORD-RESET.md``.

Provider selection is env-driven (``PUSH_PROVIDER``):

- ``sandbox`` (default): record-only sender described above.
- ``fcm`` / ``apns``: recognised but NOT implemented — dispatch fails
  loudly per device (``FAILED`` + recorded reason) instead of silently
  pretending. Implementing them is the documented company step; the
  ``PushSender`` protocol below is the seam they plug into.
"""
import logging
import os
from dataclasses import dataclass

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger("fpa.push")


@dataclass
class DispatchResult:
    status: str            # SENT_SANDBOX | SENT | FAILED
    provider: str
    detail: str | None = None


class PushSender:
    """Seam for a real provider. ``send`` must not raise for a single
    bad device token; return a FAILED DispatchResult instead."""

    provider = "abstract"

    def send(self, device: models.PushDevice,
             notification: models.Notification) -> DispatchResult:
        raise NotImplementedError


class SandboxPushSender(PushSender):
    """Record-only sender: proves the dispatch path end-to-end (device
    lookup, per-device attempt, status bookkeeping) without any
    external service. Delivers nothing to any phone."""

    provider = "sandbox"

    def send(self, device, notification) -> DispatchResult:
        logger.info(
            "[push sandbox] would send notification %s (%s) to device %s "
            "platform=%s — no real FCM/APNs delivery",
            notification.id, notification.type, device.device_id,
            device.platform)
        return DispatchResult(
            status="SENT_SANDBOX", provider=self.provider,
            detail="sandbox record only; no FCM/APNs credentials configured")


class UnconfiguredProviderSender(PushSender):
    """PUSH_PROVIDER=fcm|apns before the company integration exists."""

    def __init__(self, provider: str):
        self.provider = provider

    def send(self, device, notification) -> DispatchResult:
        return DispatchResult(
            status="FAILED", provider=self.provider,
            detail=(f"PUSH_PROVIDER={self.provider} selected but no "
                    f"{self.provider.upper()} sender/credentials are "
                    "implemented; see docs/PUSH-AND-PASSWORD-RESET.md"))


def get_sender(env=None) -> PushSender:
    env = os.environ if env is None else env
    provider = (env.get("PUSH_PROVIDER") or "sandbox").strip().lower()
    if provider in ("fcm", "apns"):
        return UnconfiguredProviderSender(provider)
    if provider != "sandbox":
        logger.warning("Unknown PUSH_PROVIDER=%r; using sandbox", provider)
    return SandboxPushSender()


# Bound fan-out per notification: device registration is unbounded
# (a user/script can register arbitrarily many device_ids), so an
# uncapped dispatch would write one log row + sender call per
# registered device on EVERY notification (role alerts multiply
# this by recipients). Most-recently-updated devices win; a real
# user has a handful.
MAX_PUSH_DEVICES_PER_NOTIFICATION = 10
MAX_DISPATCH_DETAIL_CHARS = 500


def dispatch_notification(db: Session, notification: models.Notification,
                          sender: PushSender | None = None) -> int:
    """Dispatch one in-app notification to the user's active devices.

    Records one ``push_dispatch_log`` row per device attempt and sets
    ``notification.push_status`` / ``push_attempts`` truthfully:
    ``NOT_REQUIRED`` (no active device), ``SENT_SANDBOX`` (sandbox
    recorded), ``SENT`` (real provider, future), ``FAILED`` (every
    attempt failed). Caller owns the transaction/commit. Returns the
    number of device attempts.
    """
    sender = sender or get_sender()
    devices = (db.query(models.PushDevice)
               .filter_by(user_id=notification.user_id, is_active=True)
               .order_by(models.PushDevice.updated_at.desc(),
                         models.PushDevice.id.desc())
               .limit(MAX_PUSH_DEVICES_PER_NOTIFICATION).all())
    if not devices:
        notification.push_status = "NOT_REQUIRED"
        return 0
    statuses = []
    for device in devices:
        try:
            result = sender.send(device, notification)
        except Exception as exc:  # one bad device must not break notify()
            result = DispatchResult(status="FAILED", provider=sender.provider,
                                    detail=f"{type(exc).__name__}: {exc}")
        db.add(models.PushDispatchLog(
            notification_id=notification.id, user_id=notification.user_id,
            device_id=device.device_id, platform=device.platform,
            provider=result.provider, status=result.status,
            detail=(result.detail or "")[:MAX_DISPATCH_DETAIL_CHARS]
            or None))
        statuses.append(result.status)
    notification.push_attempts = (notification.push_attempts or 0) + len(devices)
    if "SENT" in statuses:
        notification.push_status = "SENT"
    elif "SENT_SANDBOX" in statuses:
        notification.push_status = "SENT_SANDBOX"
    else:
        notification.push_status = "FAILED"
    return len(devices)
