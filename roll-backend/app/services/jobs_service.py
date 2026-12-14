"""Async SQL queries for job listings (keyset + page) and profile projects."""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, UserData

PAGE_SIZE = 12


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _name(person: UserData | None) -> str:
    if not person:
        return ""
    first = getattr(person, "first_name", None) or getattr(person, "firstName", None) or ""
    last = getattr(person, "last_name", None) or getattr(person, "lastName", None) or ""
    return f"{first} {last}".strip()


def _parse_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor or "|" not in cursor:
        return None
    ts_raw, _, job_id = cursor.partition("|")
    if not ts_raw or not job_id:
        return None
    try:
        dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc), job_id
    except ValueError:
        return None


def _encode_cursor(job: Job) -> str:
    return f"{_iso(getattr(job, 'created_at', None))}|{getattr(job, 'job_id', '')}"


async def query_open_jobs(
    db: AsyncSession,
    search: str | None = None,
    category: str | None = None,
    min_budget: int | float | None = None,
    max_budget: int | float | None = None,
    budget_type: str | None = None,
    sort: str = "newest",
    page: int = 1,
    cursor: str | None = None,
    include_total: bool = True,
) -> dict[str, Any]:
    filters = [
        Job.status == "open",
        or_(Job.freelancer_id.is_(None), Job.freelancer_id == ""),
    ]

    search_text = search.strip() if isinstance(search, str) else ""
    if search_text:
        pattern = f"%{search_text}%"
        filters.append(
            or_(
                Job.title.ilike(pattern),
                Job.description.ilike(pattern),
                Job.category.ilike(pattern),
            )
        )

    category_text = category.strip() if isinstance(category, str) else ""
    if category_text and category_text.lower() != "all":
        filters.append(Job.category.ilike(f"%{category_text}%"))

    if budget_type in ("fixed", "hourly"):
        filters.append(Job.budget_type == budget_type)

    ceiling = case(
        (func.coalesce(Job.budget_max, 0) > Job.budget, Job.budget_max),
        else_=Job.budget,
    )
    if isinstance(min_budget, (int, float)) and not isinstance(min_budget, bool):
        filters.append(ceiling >= min_budget)
    if isinstance(max_budget, (int, float)) and not isinstance(max_budget, bool):
        filters.append(ceiling <= max_budget)

    order_map = {
        "newest": (Job.created_at.desc(), Job.job_id.desc()),
        "oldest": (Job.created_at.asc(), Job.job_id.asc()),
        "budget_high": (Job.budget.desc(), Job.job_id.desc()),
        "budget_low": (Job.budget.asc(), Job.job_id.asc()),
        "deadline": (Job.deadline.asc(), Job.job_id.asc()),
    }
    orders = order_map.get(sort, order_map["newest"])

    page = max(1, int(page))
    parsed_cursor = _parse_cursor(cursor) if sort in ("newest", "oldest") else None

    base_stmt = select(Job).where(*filters)

    if parsed_cursor is not None:
        c_ts, c_id = parsed_cursor
        if sort == "oldest":
            keyset_filter = or_(
                Job.created_at > c_ts,
                and_(Job.created_at == c_ts, Job.job_id > c_id),
            )
        else:
            keyset_filter = or_(
                Job.created_at < c_ts,
                and_(Job.created_at == c_ts, Job.job_id < c_id),
            )
        jobs_stmt = (
            base_stmt.where(keyset_filter).order_by(*orders).limit(PAGE_SIZE + 1)
        )
        rows = list((await db.execute(jobs_stmt)).scalars().all())
        has_more = len(rows) > PAGE_SIZE
        jobs = rows[:PAGE_SIZE]
        total = len(jobs)
        page_count = 1
    else:
        offset = (page - 1) * PAGE_SIZE
        if include_total:
            count_stmt = select(func.count()).select_from(base_stmt.subquery())
            total = int((await db.execute(count_stmt)).scalar_one() or 0)
            page_count = max(1, math.ceil(total / PAGE_SIZE))
        else:
            total = 0
            page_count = 1
        jobs_stmt = base_stmt.order_by(*orders).offset(offset).limit(PAGE_SIZE + 1)
        rows = list((await db.execute(jobs_stmt)).scalars().all())
        has_more = len(rows) > PAGE_SIZE
        jobs = rows[:PAGE_SIZE]
        if not include_total:
            total = len(jobs)

    next_cursor = _encode_cursor(jobs[-1]) if has_more and jobs else None

    client_ids = list(
        dict.fromkeys(job.client_id for job in jobs if getattr(job, "client_id", None))
    )
    client_by_id: dict[str, UserData] = {}
    if client_ids:
        clients_stmt = select(UserData).where(UserData.user_id.in_(client_ids))
        clients = (await db.execute(clients_stmt)).scalars().all()
        client_by_id = {
            client.user_id: client
            for client in clients
            if getattr(client, "user_id", None)
        }

    data = []
    for job in jobs:
        client_id = getattr(job, "client_id", None)
        client = client_by_id.get(client_id)
        proposals = getattr(job, "proposals", None) or []
        data.append(
            {
                "_id": str(getattr(job, "job_id", "") or ""),
                "jobId": getattr(job, "job_id", None),
                "title": getattr(job, "title", None),
                "description": getattr(job, "description", None),
                "category": getattr(job, "category", None),
                "budget": getattr(job, "budget", None),
                "budgetType": getattr(job, "budget_type", None) or "fixed",
                "budgetMax": getattr(job, "budget_max", None),
                "deadline": _iso(getattr(job, "deadline", None)),
                "createdAt": _iso(getattr(job, "created_at", None)),
                "proposalCount": len(proposals) if isinstance(proposals, list) else 0,
                "client": {
                    "clientId": client_id,
                    "name": _name(client),
                    "image": getattr(client, "user_image", None) or "/default-avatar.png",
                },
            }
        )

    return {
        "data": data,
        "total": total,
        "page": page,
        "pageSize": PAGE_SIZE,
        "pageCount": page_count,
        "nextCursor": next_cursor,
    }


async def get_profile_projects(
    db: AsyncSession, user_id: str, role: str
) -> list[dict[str, Any]]:
    owner_filter = (
        Job.freelancer_id == user_id if role == "freelancer" else Job.client_id == user_id
    )
    stmt = (
        select(Job)
        .where(owner_filter, Job.status.in_(["in-progress", "completed"]))
        .order_by(Job.finished_at.desc().nullslast(), Job.created_at.desc())
        .limit(6)
    )
    jobs = list((await db.execute(stmt)).scalars().all())
    if not jobs:
        return []

    is_freelancer = role == "freelancer"
    counterpart_ids = list(
        dict.fromkeys(
            cid
            for cid in (
                job.client_id if is_freelancer else job.freelancer_id for job in jobs
            )
            if isinstance(cid, str) and cid
        )
    )
    name_by_id: dict[str, str] = {}
    if counterpart_ids:
        people = (
            await db.execute(
                select(UserData).where(UserData.user_id.in_(counterpart_ids))
            )
        ).scalars().all()
        name_by_id = {
            person.user_id: (_name(person) or "Anonymous") for person in people
        }

    projects: list[dict[str, Any]] = []
    for job in jobs:
        counterpart_id = job.client_id if is_freelancer else job.freelancer_id
        projects.append(
            {
                "jobId": job.job_id,
                "title": job.title,
                "category": job.category,
                "status": job.status,
                "budget": job.budget,
                "budgetType": job.budget_type,
                "budgetMax": job.budget_max,
                "finishedAt": _iso(job.finished_at) or None,
                "counterpartId": counterpart_id,
                "counterpartName": (
                    name_by_id.get(counterpart_id, "Anonymous")
                    if counterpart_id
                    else "Anonymous"
                ),
            }
        )
    return projects
