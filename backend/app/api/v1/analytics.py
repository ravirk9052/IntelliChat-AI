"""Authenticated, user-scoped usage analytics and provider health summaries."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.tool_invocation import ToolInvocation
from app.models.usage_event import UsageEvent
from app.models.user import User

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/usage")
async def usage_analytics(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (await db.execute(select(
        func.date(UsageEvent.created_at).label("day"),
        UsageEvent.provider, UsageEvent.model,
        func.count(UsageEvent.id).label("requests"),
        func.coalesce(func.sum(UsageEvent.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(UsageEvent.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(UsageEvent.total_tokens), 0).label("total_tokens"),
        func.coalesce(func.avg(UsageEvent.duration_ms), 0).label("avg_duration_ms"),
        func.sum(cast(UsageEvent.outcome == "error", Integer)).label("errors"),
    ).where(UsageEvent.user_id == user.id, UsageEvent.created_at >= since)
      .group_by(func.date(UsageEvent.created_at), UsageEvent.provider, UsageEvent.model)
      .order_by(func.date(UsageEvent.created_at)))).mappings().all()
    tool_rows = (await db.execute(select(ToolInvocation.tool_name, ToolInvocation.status, func.count(ToolInvocation.id).label("count"))
                                  .where(ToolInvocation.user_id == user.id, ToolInvocation.created_at >= since)
                                  .group_by(ToolInvocation.tool_name, ToolInvocation.status))).mappings().all()
    return {
        "days": days,
        "daily": [{**dict(row), "day": row["day"].isoformat()} for row in rows],
        "tools": [dict(row) for row in tool_rows],
    }


@router.get("/providers")
async def provider_monitoring(
    days: int = Query(default=7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (await db.execute(select(
        UsageEvent.provider, UsageEvent.model,
        func.count(UsageEvent.id).label("requests"),
        func.sum(cast(UsageEvent.outcome == "error", Integer)).label("errors"),
        func.coalesce(func.avg(UsageEvent.duration_ms), 0).label("avg_duration_ms"),
        func.coalesce(func.avg(UsageEvent.time_to_first_token_ms), 0).label("avg_time_to_first_token_ms"),
    ).where(UsageEvent.user_id == user.id, UsageEvent.created_at >= since)
      .group_by(UsageEvent.provider, UsageEvent.model))).mappings().all()
    return {"days": days, "providers": [dict(row) for row in rows]}
