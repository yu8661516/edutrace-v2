"""学习事件存储：事件是学生长期记忆的单一事实源。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from ..models import LearningEvent, utcnow


def append_event(
    session: Session,
    user_id: int,
    course_id: int,
    event_type: str,
    payload: Optional[dict] = None,
    task_id: Optional[int] = None,
    unit_id: Optional[int] = None,
    created_at: Optional[datetime] = None,
) -> LearningEvent:
    event = LearningEvent(
        user_id=user_id,
        course_id=course_id,
        task_id=task_id,
        unit_id=unit_id,
        event_type=event_type,
        payload=payload or {},
        created_at=created_at or utcnow(),
    )
    session.add(event)
    session.flush()
    return event
