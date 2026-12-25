"""The ``email.send`` job: queued by the API, delivered by the worker."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from knowflow_api.email.mailer import Mailer, OutgoingEmail
from knowflow_api.jobs.queue import enqueue

EMAIL_SEND = "email.send"


def enqueue_email(db: Session, message: OutgoingEmail, *, workspace_id: uuid.UUID | None = None) -> None:
    enqueue(
        db,
        EMAIL_SEND,
        {"to": message.to, "subject": message.subject, "text": message.text, "html": message.html},
        workspace_id=workspace_id,
    )


def handle_email_send(payload: dict[str, Any], mailer: Mailer) -> None:
    mailer.send(
        OutgoingEmail(
            to=str(payload["to"]),
            subject=str(payload["subject"]),
            text=str(payload["text"]),
            html=str(payload["html"]),
        )
    )
