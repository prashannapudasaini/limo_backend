from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from backend.db import fetch_all, execute
from backend.dependencies import require_staff

router = APIRouter(prefix="/notifications", tags=["notifications"])

# A user sees notifications from the last 30 days that were created after their account.
_VISIBLE = """
    n.created_at > now() - interval '30 days'
    AND n.created_at >= (SELECT created_at FROM users WHERE id = $1)
"""


class ReadRequest(BaseModel):
    ids: Optional[List[int]] = Field(default=None, max_length=500)
    type: Optional[str] = Field(default=None, max_length=50)
    all: bool = False


@router.get("/summary")
async def notification_summary(user: Dict[str, Any] = Depends(require_staff)):
    uid = user["id"]
    counts = await fetch_all(
        f"""
        SELECT n.type, COUNT(*)::int AS unread
        FROM notifications n
        LEFT JOIN notification_reads r ON r.notification_id = n.id AND r.user_id = $1
        WHERE r.notification_id IS NULL AND {_VISIBLE}
        GROUP BY n.type;
        """,
        uid,
    )
    items = await fetch_all(
        f"""
        SELECT n.id, n.type, n.title, n.body, n.link, n.created_at, (r.notification_id IS NOT NULL) AS read
        FROM notifications n
        LEFT JOIN notification_reads r ON r.notification_id = n.id AND r.user_id = $1
        WHERE {_VISIBLE}
        ORDER BY n.created_at DESC
        LIMIT 15;
        """,
        uid,
    )
    by_type = {c["type"]: c["unread"] for c in counts}
    return {"unread_total": sum(by_type.values()), "unread_by_type": by_type, "items": items}


@router.get("")
async def list_notifications(
    user: Dict[str, Any] = Depends(require_staff),
    limit: int = Query(50, ge=1, le=200),
    before_id: Optional[int] = None,
):
    return await fetch_all(
        f"""
        SELECT n.id, n.type, n.title, n.body, n.link, n.entity_type, n.entity_id, n.created_at,
               (r.notification_id IS NOT NULL) AS read
        FROM notifications n
        LEFT JOIN notification_reads r ON r.notification_id = n.id AND r.user_id = $1
        WHERE {_VISIBLE} AND ($2::bigint IS NULL OR n.id < $2)
        ORDER BY n.id DESC
        LIMIT $3;
        """,
        user["id"], before_id, limit,
    )


@router.post("/read")
async def mark_read(req: ReadRequest, user: Dict[str, Any] = Depends(require_staff)):
    uid = user["id"]
    if req.all:
        cond, args = "TRUE", [uid]
    elif req.type:
        cond, args = "n.type = $2", [uid, req.type]
    elif req.ids:
        cond, args = "n.id = ANY($2::bigint[])", [uid, req.ids]
    else:
        return {"marked": 0}
    res = await execute(
        f"""
        INSERT INTO notification_reads (notification_id, user_id)
        SELECT n.id, $1 FROM notifications n
        WHERE {cond} AND {_VISIBLE}
        ON CONFLICT DO NOTHING;
        """,
        *args,
    )
    try:
        marked = int(str(res).split()[-1])
    except (ValueError, IndexError):
        marked = 0
    return {"marked": marked}
