"""Alert lifecycle: acknowledge / assign / escalate / resolve / close.
Backend-enforced: only quality_alerts:manage holders (QE/QM/Admin) may
transition; closure requires remarks; every transition is audited and
recorded in alert_acknowledgements. Resolving/closing frees the dedupe
key so a genuinely new recurrence can raise a fresh alert, while the
pattern history is preserved."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session, joinedload

from .. import models
from ..deps import ApiError
from ..services import audit, notify, notify_role
from . import models as im
from .common import aware

TRANSITIONS = {
    "ACKNOWLEDGE": ({"OPEN", "ESCALATED"}, "ACKNOWLEDGED"),
    "ESCALATE": ({"OPEN", "ACKNOWLEDGED"}, "ESCALATED"),
    "RESOLVE": ({"OPEN", "ACKNOWLEDGED", "ESCALATED"}, "RESOLVED"),
    "CLOSE": ({"RESOLVED"}, "CLOSED"),
}


def transition_alert(db: Session, alert: im.RepeatDefectAlert, action: str,
                     user: models.User, remarks: str | None = None,
                     responsible_user_id=None) -> im.RepeatDefectAlert:
    now = datetime.now(timezone.utc)
    if action == "ASSIGN":
        if alert.status in ("RESOLVED", "CLOSED"):
            raise ApiError(409, "INVALID_STATE_TRANSITION",
                           "Cannot assign a resolved/closed alert")
        if responsible_user_id:
            target = (db.query(models.User)
                      .options(joinedload(models.User.roles)
                               .joinedload(models.Role.permissions))
                      .filter_by(id=responsible_user_id).first())
            if not target or not target.is_active:
                raise ApiError(422, "VALIDATION_ERROR", "Responsible user not found/active",
                               {"fields": {"responsible_user_id": ["invalid"]}})
            # Assignee must actually hold QI access; assigning to an
            # Inspector/Store Receiver created a notification for an
            # alert they can never open (and leaked its existence).
            perms = {p.code for r in target.roles
                     for p in r.permissions}
            if not perms & {"quality_alerts:read",
                            "quality_alerts:manage"}:
                raise ApiError(
                    422, "VALIDATION_ERROR",
                    "Responsible user has no Quality Intelligence "
                    "access (quality_alerts:read/manage)",
                    {"fields": {"responsible_user_id":
                                ["no_qi_permission"]}})
        before_responsible = alert.responsible_user_id
        alert.responsible_user_id = responsible_user_id
        audit(db, user, "REPEAT_DEFECT_ALERT_ASSIGN", "repeat_defect_alert",
              alert.id,
              before={"responsible_user_id": str(before_responsible)
                      if before_responsible else None},
              after={"responsible_user_id": str(responsible_user_id)
                     if responsible_user_id else None})
        if responsible_user_id:
            notify(db, responsible_user_id, "REPEAT_DEFECT_ASSIGNED",
                   "Repeat-defect alert assigned to you",
                   f"Alert {alert.id} ({alert.severity}) was assigned to "
                   f"you by {user.full_name}.",
                   entity_type="repeat_defect_alert", entity_id=alert.id,
                   dedupe_key=f"alert-assigned:{alert.id}:{alert.version}:"
                              f"{responsible_user_id}")
    else:
        allowed_from, to_status = TRANSITIONS[action]
        if alert.status not in allowed_from:
            raise ApiError(409, "INVALID_STATE_TRANSITION",
                           f"Cannot {action.lower()} an alert in status {alert.status}",
                           {"current_status": alert.status})
        if action in ("RESOLVE", "CLOSE") and not (remarks or "").strip():
            raise ApiError(422, "VALIDATION_ERROR",
                           "Resolution remarks are required to resolve/close an alert",
                           {"fields": {"remarks": ["required"]}})
        before = alert.status
        alert.status = to_status
        if action == "ACKNOWLEDGE":
            alert.acknowledged_by, alert.acknowledged_at = user.id, now
        elif action == "ESCALATE":
            alert.escalated_at = now
            notify_role(db, "QUALITY_MANAGER", "REPEAT_DEFECT_ESCALATED",
                        "Repeat-defect alert escalated",
                        f"Alert {alert.id} escalated by {user.full_name}.",
                        entity_type="repeat_defect_alert", entity_id=alert.id,
                        dedupe_prefix=f"alert-escalated:{alert.id}:{alert.version}")
        elif action == "RESOLVE":
            alert.resolution_remarks = remarks
            alert.resolved_by, alert.resolved_at = user.id, now
            alert.open_pattern_key = None
            if alert.pattern:
                alert.pattern.status = "RESOLVED"
        elif action == "CLOSE":
            # Preserve why the defect was resolved; close remarks stay on
            # the acknowledgement record instead of overwriting them.
            if not alert.resolution_remarks:
                alert.resolution_remarks = remarks
            alert.closed_at = now
            alert.open_pattern_key = None
        audit(db, user, f"REPEAT_DEFECT_ALERT_{action}", "repeat_defect_alert",
              alert.id, before={"status": before}, after={"status": to_status})
    alert.version += 1
    db.add(im.AlertAcknowledgement(alert_id=alert.id, user_id=user.id,
                                   action=action, remarks=remarks))
    db.flush()
    return alert


def escalate_overdue(db: Session, now: datetime | None = None) -> list:
    """Auto-escalate OPEN alerts past their escalation deadline."""
    now = aware(now) or datetime.now(timezone.utc)
    overdue = (db.query(im.RepeatDefectAlert)
               .filter(im.RepeatDefectAlert.status == "OPEN",
                       im.RepeatDefectAlert.escalation_deadline.isnot(None),
                       im.RepeatDefectAlert.escalation_deadline < now).all())
    for alert in overdue:
        alert.status = "ESCALATED"
        alert.escalated_at = now
        alert.version += 1
        audit(db, None, "REPEAT_DEFECT_ALERT_AUTO_ESCALATED", "repeat_defect_alert",
              alert.id, after={"escalation_deadline": str(aware(alert.escalation_deadline))})
        notify_role(db, "QUALITY_MANAGER", "REPEAT_DEFECT_ESCALATED",
                    "Repeat-defect alert overdue — auto-escalated",
                    f"Alert {alert.id} passed its escalation deadline unacknowledged.",
                    entity_type="repeat_defect_alert", entity_id=alert.id,
                    dedupe_prefix=f"alert-auto-escalated:{alert.id}")
    db.flush()
    return overdue
