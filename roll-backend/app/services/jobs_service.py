"""Async SQL queries for job listings and profile projects."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

from sqlalchemy import case, func, or_, select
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


async def query_open_jobs(
    db: AsyncSession,
    search: str | None = None,
    category: str | None = None,
    min_budget: int | float | None = None,
    max_budget: int | float | None = None,
    budget_type: str | None = None,
    sort: str = "newest",
    page: int = 1,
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

    sort_map = {
        "newest": Job.created_at.desc(),
        "oldest": Job.created_at.asc(),
        "budget_high": Job.budget.desc(),
        "budget_low": Job.budget.asc(),
        "deadline": Job.deadline.asc(),
    }
    order = sort_map.get(sort, sort_map["newest"])

    page = max(1, int(page))
    offset = (page - 1) * PAGE_SIZE

    base_stmt = select(Job).where(*filters)
    count_stmt = select(func.count()).select_from(base_stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one() or 0

    jobs_stmt = base_stmt.order_by(order).offset(offset).limit(PAGE_SIZE)
    jobs = list((await db.execute(jobs_stmt)).scalars().all())

    client_ids = list(dict.fromkeys(job.client_id for job in jobs if getattr(job, "client_id", None)))
    client_by_id: dict[str, UserData] = {}
    if client_ids:
        clients_stmt = select(UserData).where(UserData.user_id.in_(client_ids))
        clients = (await db.execute(clients_stmt)).scalars().all()
        client_by_id = {client.user_id: client for client in clients if getattr(client, "user_id", None)}

    data = []
    for job in jobs:
        client_id = getattr(job, "client_id", None)
        client = client_by_id.get(client_id)
        proposals = getattr(job, "proposals", None) or []
        data.append(
            {
                "_id": str(getattr(job, "id", "") or ""),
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
                    "image": getattr(client, "user_image", None)
                    or getattr(client, "userImage", None)
                    or "/default-avatar.png",
                },
            }
        )

    return {
        "data": data,
        "total": total,
        "page": page,
        "pageSize": PAGE_SIZE,
        "pageCount": max(1, math.ceil(total / PAGE_SIZE)),
    }


async def get_profile_projects(db: AsyncSession, user_id: str, role: str) -> list[dict[str, Any]]:
    is_freelancer = role == "freelancer"
    owner_field = Job.freelancer_id if is_freelancer else Job.client_id
    counterpart_field = Job.client_id if is_freelancer else Job.freelancer_id

    stmt = (
        select(Job)
        .where(owner_field == user_id, Job.status.in_(["in-progress", "completed"]))
        .order_by(Job.finished_at.desc().nullslast(), Job.created_at.desc())
        .limit(6)
    )
    jobs = list((await db.execute(stmt)).scalars().all())

    counterpart_ids = list(
        dict.fromkeys(
            cid
            for job in jobs
            if (cid := getattr(job, "client_id" if is_freelancer else "freelancer_id", None))
        )
    )

    name_by_id: dict[str, str] = {}
    if counterpart_ids:
        people_stmt = select(UserData).where(UserData.user_id.in_(counterpart_ids))
        people = (await db.execute(people_stmt)).scalars().all()
        name_by_id = {
            person.user_id: (_name(person) or "Anonymous")
            for person in people
            if getattr(person, "user_id", None)
        }

    projects: list[dict[str, Any]] = []
    for job in jobs:
        counterpart_id = getattr(job, "client_id" if is_freelancer else "freelancer_id", None)
        projects.append(
            {
                "jobId": getattr(job, "job_id", None),
                "title": getattr(job, "title", None),
                "category": getattr(job, "category", None),
                "status": getattr(job, "status", None),
                "budget": getattr(job, "budget", None),
                "budgetType": getattr(job, "budget_type", None),
                "budgetMax": getattr(job, "budget_max", None),
                "finishedAt": (
                    _iso(getattr(job, "finished_at", None))
                    if getattr(job, "finished_at", None)
                    else None
                ),
                "counterpartId": counterpart_id,
                "counterpartName": name_by_id.get(counterpart_id, "Anonymous") if counterpart_id else "Anonymous",
            }
        )
    return projects
