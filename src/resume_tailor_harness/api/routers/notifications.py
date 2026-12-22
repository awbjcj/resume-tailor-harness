from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session

from resume_tailor_harness.api.deps import get_session
from resume_tailor_harness.api.errors import ApiException
from resume_tailor_harness.api.schemas.notifications import (
    NotificationAcceptIn,
    NotificationOut,
)
from resume_tailor_harness.services.application_events import EventValidationError
from resume_tailor_harness.services.notifications import (
    NotificationConflictError,
    NotificationView,
    accept_notification,
    clear_notification_history,
    dismiss_notification,
    notification_revision,
    pending_notification_views,
    reviewed_notification_view,
)

router = APIRouter()


def _to_out(view: NotificationView) -> NotificationOut:
    return NotificationOut.model_validate(
        {
            **view.notification.model_dump(),
            "revision": notification_revision(view.notification),
            "job_id": view.job_id,
            "company": view.company,
            "title": view.title,
        }
    )


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(session: Session = Depends(get_session)):
    return [_to_out(view) for view in pending_notification_views(session)]


@router.post("/notifications/{notification_id}/accept", response_model=NotificationOut)
def accept(
    notification_id: int,
    body: NotificationAcceptIn | None = None,
    session: Session = Depends(get_session),
):
    try:
        notification = accept_notification(
            session,
            notification_id,
            event=(
                body.event.model_dump(exclude_none=True)
                if body and body.event
                else None
            ),
            expected_revision=body.expected_revision if body else None,
            event_details_confirmed=body.event_details_confirmed if body else False,
        )
    except EventValidationError as error:
        raise ApiException(422, "VALIDATION_ERROR", error.message) from error
    except NotificationConflictError as error:
        raise ApiException(409, "NOTIFICATION_CHANGED", str(error)) from error
    if notification is None:
        raise ApiException(
            404, "NOT_FOUND", f"Notification #{notification_id} not found"
        )
    return _to_out(reviewed_notification_view(session, notification))


@router.post("/notifications/{notification_id}/dismiss", response_model=NotificationOut)
def dismiss(notification_id: int, session: Session = Depends(get_session)):
    notification = dismiss_notification(session, notification_id)
    if notification is None:
        raise ApiException(
            404, "NOT_FOUND", f"Notification #{notification_id} not found"
        )
    return _to_out(reviewed_notification_view(session, notification))


@router.delete("/notifications", response_model=dict[str, int])
def clear_history(session: Session = Depends(get_session)):
    return {"cleared": clear_notification_history(session)}
