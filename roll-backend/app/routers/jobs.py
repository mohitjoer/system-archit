"""Job, dashboard, and sitemap API routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache, hash_query_params
from app.core.config import get_settings
from app.core.db import get_db, get_read_db
from app.core.security import get_current_user_id
from app.models import Job, Proposal, UserData
from app.schemas.job import ConfirmCompletionRequest, JobCreateRequest, JobEditRequest
from app.services.jobs_service import query_open_jobs

router = APIRouter()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_datetime(value: str | datetime) -> datetime:
    """Parse a deadline and normalize it to an aware UTC datetime."""
    try:
        parsed = (
            value
            if isinstance(value, datetime)
            else datetime.fromisoformat(value.replace("Z", "+00:00"))
        )
    except (AttributeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid deadline") from exc

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _person_name(person: UserData | None) -> str:
    if not person:
        return ""
    return f"{person.first_name or ''} {person.last_name or ''}".strip()


def _proposal_api_dict(proposal: Proposal | None) -> dict[str, Any] | None:
    return proposal.to_api_dict() if proposal else None


def _job_api_dict(job: Job) -> dict[str, Any]:
    return job.to_api_dict()


# Keep static routes ahead of /api/job/{job_id} so names cannot be parsed as IDs.
@router.get("/api/jobs/open")
async def get_open_jobs(
    search: str | None = None,
    category: str | None = None,
    min_budget: float | None = Query(default=None, alias="min"),
    max_budget: float | None = Query(default=None, alias="max"),
    budget_type: str | None = Query(default=None, alias="budgetType"),
    sort: str = "newest",
    page: int = Query(default=1, ge=1),
    cursor: str | None = None,
    include_total: bool = Query(default=True, alias="includeTotal"),
    db: AsyncSession = Depends(get_read_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    del user_id  # Authentication is required; the listing itself is public data.
    settings = get_settings()
    ver = await cache.get_version("open_jobs")
    key_hash = hash_query_params(
        search=(search or "").strip(),
        category=(category or "").strip().lower(),
        min_budget=min_budget,
        max_budget=max_budget,
        budget_type=budget_type,
        sort=sort,
        page=page,
        cursor=cursor or "",
        include_total=include_total,
    )
    cache_key = f"jobs:open:v{ver}:{key_hash}"

    async def _load() -> dict[str, Any]:
        result = await query_open_jobs(
            db,
            search=search,
            category=category,
            min_budget=min_budget,
            max_budget=max_budget,
            budget_type=budget_type,
            sort=sort,
            page=page,
            cursor=cursor,
            include_total=include_total,
        )
        return {"success": True, **result, "count": len(result["data"])}

    return await cache.coalesce(cache_key, _load, settings.cache_ttl_jobs_seconds)


@router.post("/api/job/create")
async def create_job(
    body: JobCreateRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    user = await db.get(UserData, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Onboarding required")

    now = _now()
    job_id = str(uuid4())
    job = Job(
        job_id=job_id,
        client_id=user_id,
        title=body.title,
        description=body.description,
        category=body.category,
        budget=body.budget,
        budget_type=body.budgetType,
        budget_max=body.budgetMax if body.budgetType == "hourly" else None,
        deadline=_parse_datetime(body.deadline),
        status="open",
        proposals=[],
        client_marked_complete=False,
        freelancer_marked_complete=False,
        references=list(body.references),
        resources=list(body.resources),
        created_at=now,
        updated_at=now,
    )
    user.jobs_posted = [*(user.jobs_posted or []), job_id]
    db.add(job)
    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.bump_version("sitemap")
    await cache.delete(f"dashboard:{user_id}", f"profile:{user_id}", f"user:me:{user_id}")
    return {"success": True, "data": _job_api_dict(job)}


@router.get("/api/job/edit/{job_id}")
async def get_job_for_edit(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    job = await db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.client_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden: Not your job")
    return {"success": True, "data": _job_api_dict(job)}


@router.patch("/api/job/edit/{job_id}")
async def edit_job(
    job_id: str,
    body: JobEditRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    job = await db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.client_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden: Not your job")
    if job.status in ("in-progress", "cancelled", "completed"):
        raise HTTPException(status_code=400, detail="This job can no longer be edited")

    changes = body.model_dump(exclude_none=True)
    for field, value in changes.items():
        attribute = {
            "budgetType": "budget_type",
            "budgetMax": "budget_max",
        }.get(field, field)
        if field == "deadline":
            value = _parse_datetime(value)
        setattr(job, attribute, value)

    if job.budget_type != "hourly":
        job.budget_max = None
    job.updated_at = _now()
    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.bump_version("sitemap")
    await cache.delete(f"job:{job_id}", f"job:meta:{job_id}", f"dashboard:{user_id}")
    return {
        "success": True,
        "message": "Job updated successfully",
        "data": _job_api_dict(job),
    }


@router.patch("/api/job/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    job = await db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.client_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden: Not your job")
    if job.status == "completed":
        raise HTTPException(status_code=400, detail="Completed jobs cannot be cancelled.")

    job.status = "cancelled"
    job.updated_at = _now()
    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.bump_version("sitemap")
    await cache.delete(
        f"job:{job_id}",
        f"job:meta:{job_id}",
        f"dashboard:{job.client_id}",
        f"profile:{job.client_id}",
    )
    if job.freelancer_id:
        await cache.delete(f"dashboard:{job.freelancer_id}", f"profile:{job.freelancer_id}")
    return {
        "success": True,
        "message": "Job cancelled successfully",
        "data": _job_api_dict(job),
    }


async def _confirm_completion(
    job_id: str,
    body: ConfirmCompletionRequest,
    db: AsyncSession,
    user_id: str,
) -> dict[str, Any]:
    job = await db.scalar(select(Job).where(Job.job_id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    if body.role == "client":
        is_owner = job.client_id == user_id
    elif body.role == "freelancer":
        is_owner = job.freelancer_id == user_id
    else:
        raise HTTPException(status_code=403, detail="Forbidden")
    if not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden")

    if body.role == "client":
        job.client_marked_complete = True
    else:
        job.freelancer_marked_complete = True

    now = _now()
    job.updated_at = now
    if job.client_marked_complete and job.freelancer_marked_complete:
        job.status = "completed"
        job.finished_at = now

        accepted_proposals = list(
            (
                await db.execute(
                    select(Proposal)
                    .where(
                        Proposal.job_id == job_id,
                        Proposal.status == "accepted",
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        for proposal in accepted_proposals:
            proposal.status = "completed"

        participant_ids = list(
            dict.fromkeys(
                participant_id
                for participant_id in (job.client_id, job.freelancer_id)
                if participant_id
            )
        )
        if participant_ids:
            participants = list(
                (
                    await db.execute(
                        select(UserData)
                        .where(UserData.user_id.in_(participant_ids))
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            for participant in participants:
                finished = list(participant.jobs_finished or [])
                if job_id not in finished:
                    finished.append(job_id)
                participant.jobs_finished = finished
                participant.jobs_in_progress = [
                    existing_id
                    for existing_id in (participant.jobs_in_progress or [])
                    if existing_id != job_id
                ]
                participant.updated_at = now

    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.bump_version("sitemap")
    keys_to_clear = [f"job:{job_id}", f"job:meta:{job_id}", f"dashboard:{job.client_id}", f"profile:{job.client_id}", f"user:me:{job.client_id}"]
    if job.freelancer_id:
        keys_to_clear.extend([f"dashboard:{job.freelancer_id}", f"profile:{job.freelancer_id}", f"user:me:{job.freelancer_id}"])
    await cache.delete(*keys_to_clear)
    return {
        "success": True,
        "message": f"Marked as complete by {body.role}",
        "job": _job_api_dict(job),
    }


@router.put("/api/job/{job_id}/confirm-completion")
async def confirm_job_completion_put(
    job_id: str,
    body: ConfirmCompletionRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return await _confirm_completion(job_id, body, db, user_id)


@router.patch("/api/job/{job_id}/confirm-completion")
async def confirm_job_completion_patch(
    job_id: str,
    body: ConfirmCompletionRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return await _confirm_completion(job_id, body, db, user_id)


@router.get("/api/job/{job_id}/meta")
async def get_job_meta(
    job_id: str,
    response: Response,
    db: AsyncSession = Depends(get_read_db),
) -> dict[str, Any]:
    settings = get_settings()

    async def _load() -> dict[str, Any]:
        job = await db.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "title": job.title,
            "description": job.description,
            "category": job.category,
            "budget": job.budget,
        }

    response.headers["Cache-Control"] = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
    return await cache.coalesce(
        f"job:meta:{job_id}", _load, settings.cache_ttl_job_detail_seconds
    )


@router.get("/api/job/{job_id}/detail")
async def get_job_detail(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    job = await db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    my_proposal = (
        await db.execute(
            select(Proposal).where(
                Proposal.job_id == job_id,
                Proposal.freelancer_id == user_id,
            )
        )
    ).scalars().first()

    proposals: list[dict[str, Any]] | None = None
    if job.client_id == user_id:
        proposal_rows = list(
            (
                await db.execute(
                    select(Proposal)
                    .where(Proposal.job_id == job_id)
                    .order_by(Proposal.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        freelancer_ids = list(dict.fromkeys(p.freelancer_id for p in proposal_rows))
        people: list[UserData] = []
        if freelancer_ids:
            people = list(
                (
                    await db.execute(
                        select(UserData).where(UserData.user_id.in_(freelancer_ids))
                    )
                )
                .scalars()
                .all()
            )
        freelancer_by_id = {person.user_id: person for person in people}
        proposals = []
        for proposal in proposal_rows:
            freelancer = freelancer_by_id.get(proposal.freelancer_id)
            proposal_data = proposal.to_api_dict()
            proposal_data["freelancerId"] = {
                "freelancerId": freelancer.user_id if freelancer else None,
                "name": (_person_name(freelancer) or "Unknown Freelancer"),
                "image": freelancer.user_image if freelancer else None,
                "userId": freelancer.user_id if freelancer else None,
                "rating": freelancer.ratings if freelancer else None,
                "skills": (freelancer.skills or []) if freelancer else [],
            }
            proposals.append(proposal_data)

    return {
        "job": _job_api_dict(job),
        "myProposal": _proposal_api_dict(my_proposal),
        "proposals": proposals,
    }


@router.get("/api/dashboard")
async def get_dashboard(
    db: AsyncSession = Depends(get_read_db),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    settings = get_settings()

    async def _load() -> dict[str, Any]:
        user = await db.get(UserData, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Onboarding required")

        name = _person_name(user)
        if user.role == "client":
            jobs = list(
                (
                    await db.execute(
                        select(Job)
                        .where(Job.client_id == user_id)
                        .order_by(Job.created_at.desc())
                    )
                )
                .scalars()
                .all()
            )
            client = {
                "userId": user.user_id,
                "name": name,
                "role": user.role,
                "image": user.user_image,
                "bio": user.bio,
                "companyName": user.company_name,
                "companyWebsite": user.company_website,
                "status": "active",
            }
            return {
                "role": "client",
                "client": client,
                "jobs": [_job_api_dict(job) for job in jobs],
            }

        proposals = list(
            (
                await db.execute(
                    select(Proposal)
                    .where(Proposal.freelancer_id == user_id)
                    .order_by(Proposal.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        job_ids = list(dict.fromkeys(proposal.job_id for proposal in proposals))
        jobs_by_id: dict[str, Job] = {}
        if job_ids:
            jobs = list(
                (
                    await db.execute(select(Job).where(Job.job_id.in_(job_ids)))
                )
                .scalars()
                .all()
            )
            jobs_by_id = {job.job_id: job for job in jobs}

        freelancer = {
            "userId": user.user_id,
            "name": name,
            "role": user.role,
            "image": user.user_image,
            "projects_done": user.projects_done,
            "bio": user.bio,
            "skills": user.skills or [],
            "portfolio": user.portfolio or [],
            "experienceLevel": user.experience_level,
            "jobsInProgress": user.jobs_in_progress or [],
            "jobsProposed": user.jobs_proposed or [],
            "jobsFinished": user.jobs_finished or [],
        }
        proposal_data = []
        for proposal in proposals:
            proposal_item = proposal.to_api_dict()
            job = jobs_by_id.get(proposal.job_id)
            proposal_item["job"] = _job_api_dict(job) if job else None
            proposal_data.append(proposal_item)
        return {
            "role": "freelancer",
            "freelancer": freelancer,
            "proposals": proposal_data,
        }

    return await cache.coalesce(
        f"dashboard:{user_id}", _load, settings.cache_ttl_dashboard_seconds
    )


@router.get("/api/sitemap-data")
async def get_sitemap_data(
    response: Response,
    db: AsyncSession = Depends(get_read_db),
) -> dict[str, Any]:
    settings = get_settings()
    ver = await cache.get_version("sitemap")

    async def _load() -> dict[str, Any]:
        jobs = list(
            (
                await db.execute(
                    select(Job).where(Job.status == "open").order_by(Job.updated_at.desc())
                )
            )
            .scalars()
            .all()
        )
        freelancers = list(
            (
                await db.execute(
                    select(UserData).where(UserData.role == "freelancer")
                )
            )
            .scalars()
            .all()
        )
        return {
            "jobs": [
                {
                    "jobId": job.job_id,
                    "updatedAt": job.updated_at.isoformat() if job.updated_at else None,
                }
                for job in jobs
            ],
            "freelancers": [
                {
                    "userId": freelancer.user_id,
                    "updatedAt": (
                        freelancer.updated_at.isoformat()
                        if freelancer.updated_at
                        else None
                    ),
                }
                for freelancer in freelancers
            ],
        }

    response.headers["Cache-Control"] = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
    return await cache.coalesce(
        f"sitemap:v{ver}", _load, settings.cache_ttl_sitemap_seconds
    )


@router.get("/api/job/{job_id}")
async def get_job(
    job_id: str,
    db: AsyncSession = Depends(get_read_db),
) -> dict[str, Any]:
    try:
        UUID(job_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid Job ID format") from exc

    settings = get_settings()

    async def _load() -> dict[str, Any]:
        job = await db.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        client = await db.get(UserData, job.client_id)
        job_data = _job_api_dict(job)
        job_data["client"] = (
            {"name": _person_name(client), "image": client.user_image}
            if client
            else None
        )
        return {"success": True, "data": job_data}

    return await cache.coalesce(
        f"job:{job_id}", _load, settings.cache_ttl_job_detail_seconds
    )
