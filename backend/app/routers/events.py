from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from ..db import get_session
from ..models import Event, Task
from ..security import Principal, require

router = APIRouter(prefix="/api", tags=["events"])


@router.get("/events")
def list_events(db: DB = Depends(get_session), task_id: str | None = None, after_id: int = Query(default=0, ge=0),
                type_prefix: str | None = Query(default=None, max_length=60), level: str | None = None,
                include_eval: bool = False, newest_first: bool = False, limit: int = Query(default=200, ge=1, le=1000),
                p: Principal = Depends(require("operator"))):
    """Append-only event log, oldest first after `after_id` (use the last id you saw to poll for new events),
    or newest first with `newest_first=true`."""
    q = select(Event, Task.title).outerjoin(Task, Task.id == Event.task_id).where(Event.id > after_id)
    if task_id:
        q = q.where(Event.task_id == task_id)
    elif not include_eval:
        q = q.where((Task.is_evaluation.is_(False)) | (Event.task_id.is_(None)))
    if type_prefix:
        q = q.where(Event.type.startswith(type_prefix))
    if level:
        q = q.where(Event.level == level)
    rows = db.execute(q.order_by(Event.id.desc() if newest_first else Event.id).limit(limit)).all()
    return [{"id": e.id, "task_id": e.task_id, "task_title": title, "type": e.type, "agent": e.agent, "level": e.level,
             "message": e.message, "data": e.data, "created_at": e.created_at} for e, title in rows]
