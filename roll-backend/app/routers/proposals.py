from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.db import get_db
from app.core.security import get_current_user_id
from app.models.tables import Job, Notification, Proposal, UserData, utc_now
from app.schemas.proposal import ProposalCreateRequest, ProposalUpdateRequest

router = APIRouter()


async def _get_open_job_or_400(db: AsyncSession, job_id: str) -> Job:
    job = await db.get(Job, job_id)
    if not job or job.status != "open":
        raise HTTPException(status_code=400, detail="Invalid or closed job")
    return job


@router.post("/api/proposal")
async def create_proposal(
    payload: ProposalCreateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    job_id = payload.jobId

    job = await _get_open_job_or_400(db, job_id)

    user = await db.get(UserData, user_id)
    if not user or user.role != "freelancer":
        raise HTTPException(status_code=403, detail="Only freelancers can submit proposals")

    existing = await db.scalar(
        select(Proposal).where(
            Proposal.job_id == job_id,
            Proposal.freelancer_id == user_id,
        )
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="You have already submitted a proposal for this job",
        )

    now = utc_now()
    proposal = Proposal(
        proposal_id=str(uuid4()),
        job_id=job_id,
        freelancer_id=user_id,
        message=payload.message,
        proposed_amount=payload.proposedAmount,
        estimated_days=payload.estimatedDays,
        status="pending",
        created_at=now,
    )
    db.add(proposal)

    job.proposals = list(job.proposals or []) + [proposal.proposal_id]

    if user.jobs_proposed is None:
        user.jobs_proposed = []
    user.jobs_proposed = list(user.jobs_proposed) + [proposal.proposal_id]

    db.add(
        Notification(
            notification_id=str(uuid4()),
            user_id=job.client_id,
            type="proposal_received",
            title="New proposal received",
            message=payload.message,
            link=f"/jobs/{job_id}",
            job_id=job_id,
            read=False,
            created_at=now,
        )
    )

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="You have already submitted a proposal for this job",
        ) from exc
    await db.refresh(proposal)
    await cache.bump_version("open_jobs")
    await cache.delete(
        f"job:{job_id}",
        f"dashboard:{user_id}",
        f"profile:{user_id}",
        f"user:me:{user_id}",
        f"notif:{job.client_id}",
    )
    await cache.publish_notification(job.client_id)

    return {
        "success": True,
        "message": "Proposal submitted successfully",
        "data": proposal.to_api_dict(),
    }


@router.get("/api/proposal/check")
async def check_proposal(
    request: Request,
    jobId: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    if not jobId:
        raise HTTPException(status_code=400, detail="jobId is required")

    job = await _get_open_job_or_400(db, jobId)

    existing = await db.scalar(
        select(Proposal).where(
            Proposal.job_id == jobId,
            Proposal.freelancer_id == user_id,
        )
    )
    return {"success": True, "proposal": existing.to_api_dict() if existing else None}


@router.get("/api/proposals/user")
async def get_user_proposals(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    result = await db.scalars(
        select(Proposal)
        .where(Proposal.freelancer_id == user_id)
        .order_by(Proposal.created_at.desc())
    )
    proposals = list(result.all())

    job_ids = list(dict.fromkeys(p.job_id for p in proposals if p.job_id))
    jobs_by_id: dict[str, Job] = {}
    if job_ids:
        jobs_result = await db.scalars(select(Job).where(Job.job_id.in_(job_ids)))
        jobs_by_id = {j.job_id: j for j in jobs_result.all()}

    data = []
    for p in proposals:
        item = p.to_api_dict()
        job = jobs_by_id.get(p.job_id)
        item["job"] = job.to_api_dict() if job else None
        data.append(item)

    return {"success": True, "data": data}


@router.get("/api/proposals/{job_id}")
async def get_job_proposals(
    job_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)

    user = await db.get(UserData, user_id)
    if not user or user.role != "client":
        raise HTTPException(status_code=403, detail="Only clients can view proposals")

    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.client_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden")

    result = await db.scalars(
        select(Proposal)
        .where(Proposal.job_id == job_id)
        .order_by(Proposal.created_at.desc())
    )
    proposals = list(result.all())

    freelancer_ids = list(dict.fromkeys(p.freelancer_id for p in proposals if p.freelancer_id))
    freelancers_by_id: dict[str, UserData] = {}
    if freelancer_ids:
        f_result = await db.scalars(select(UserData).where(UserData.user_id.in_(freelancer_ids)))
        freelancers_by_id = {f.user_id: f for f in f_result.all()}

    data = []
    for p in proposals:
        f = freelancers_by_id.get(p.freelancer_id)
        first = ((f.first_name or "").strip() if f else "")
        last = ((f.last_name or "").strip() if f else "")
        name = f"{first} {last}".strip() or "Anonymous"
        data.append(
            {
                **p.to_api_dict(),
                "freelancerId": {
                    "freelancerId": p.freelancer_id,
                    "name": name,
                    "image": f.user_image if f else None,
                    "userId": f.user_id if f else p.freelancer_id,
                    "rating": f.ratings if f else None,
                    "completedProjects": f.projects_done if f else None,
                    "skills": f.skills if f else None,
                    "bio": f.bio if f else None,
                    "memberSince": f.created_at.isoformat() if f and f.created_at else None,
                },
            }
        )

    return {"success": True, "data": data}


@router.put("/api/proposal/{proposal_id}")
async def update_proposal(
    proposal_id: str,
    payload: ProposalUpdateRequest,
    request: Request,
    jobId: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    if not jobId:
        raise HTTPException(status_code=400, detail="jobId is required")

    job = await _get_open_job_or_400(db, jobId)

    proposal = await db.scalar(
        select(Proposal).where(
            Proposal.proposal_id == proposal_id,
            Proposal.freelancer_id == user_id,
            Proposal.job_id == jobId,
        )
    )
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    proposal.message = payload.message
    proposal.proposed_amount = payload.proposedAmount
    proposal.estimated_days = payload.estimatedDays

    await db.commit()
    await db.refresh(proposal)
    await cache.delete(
        f"job:{jobId}",
        f"dashboard:{user_id}",
        f"dashboard:{job.client_id}",
    )

    return {"success": True, "proposal": proposal.to_api_dict()}


@router.delete("/api/proposal/{proposal_id}")
async def delete_proposal(
    proposal_id: str,
    request: Request,
    jobId: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    if not jobId:
        raise HTTPException(status_code=400, detail="jobId is required")

    job = await _get_open_job_or_400(db, jobId)

    proposal = await db.scalar(
        select(Proposal).where(
            Proposal.proposal_id == proposal_id,
            Proposal.freelancer_id == user_id,
            Proposal.job_id == jobId,
        )
    )
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    await db.delete(proposal)

    user = await db.get(UserData, user_id)
    if user:
        user.jobs_proposed = [pid for pid in list(user.jobs_proposed or []) if pid != proposal_id]

    job = await db.get(Job, jobId)
    if job:
        job.proposals = [pid for pid in list(job.proposals or []) if pid != proposal_id]

    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.delete(
        f"job:{jobId}",
        f"dashboard:{user_id}",
        f"profile:{user_id}",
        f"user:me:{user_id}",
    )

    return {"success": True, "message": "Proposal deleted successfully"}


@router.patch("/api/action-proposal/{proposal_id}/{action}")
async def action_proposal(
    proposal_id: str,
    action: str,
    request: Request,
    jobId: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    user_id = get_current_user_id(request)
    if not jobId:
        raise HTTPException(status_code=400, detail="jobId is required")
    if action not in ("accept", "reject"):
        raise HTTPException(status_code=400, detail="Invalid action")

    job = await db.scalar(
        select(Job)
        .where(Job.job_id == jobId, Job.client_id == user_id)
        .with_for_update()
    )
    if not job:
        # Spec: "Find job {jobId, clientId: user_id} -> 403 if not found/unauthorized."
        raise HTTPException(status_code=403, detail="Forbidden")

    # Idempotent already-accepted check
    if (
        job.status == "in-progress"
        and job.accepted_proposal_id == proposal_id
        and action == "accept"
    ):
        return {"success": True, "message": "Proposal already accepted successfully."}

    if job.status != "open" or job.accepted_proposal_id:
        raise HTTPException(status_code=400, detail="Job is not open for proposals")

    proposal = await db.scalar(
        select(Proposal)
        .where(Proposal.proposal_id == proposal_id, Proposal.job_id == jobId)
        .with_for_update()
    )
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    now = utc_now()

    if action == "accept":
        freelancer_id = proposal.freelancer_id
        job.status = "in-progress"
        job.freelancer_id = freelancer_id
        job.accepted_proposal_id = proposal_id
        job.budget = proposal.proposed_amount
        job.started_at = now

        client = await db.scalar(
            select(UserData).where(UserData.user_id == user_id).with_for_update()
        )
        if client:
            client.jobs_in_progress = list(dict.fromkeys(list(client.jobs_in_progress or []) + [jobId]))

        freelancer = (
            await db.scalar(
                select(UserData)
                .where(UserData.user_id == freelancer_id)
                .with_for_update()
            )
            if freelancer_id
            else None
        )
        if freelancer:
            freelancer.jobs_in_progress = list(
                dict.fromkeys(list(freelancer.jobs_in_progress or []) + [jobId])
            )

        proposal.status = "accepted"

        others_result = await db.scalars(
            select(Proposal)
            .where(
                Proposal.job_id == jobId,
                Proposal.proposal_id != proposal_id,
                Proposal.status == "pending",
            )
            .with_for_update()
        )
        other_proposals = list(others_result.all())
        for other in other_proposals:
            other.status = "rejected"

        db.add(
            Notification(
                notification_id=str(uuid4()),
                user_id=freelancer_id,
                type="proposal_accepted",
                title="Your proposal was accepted",
                message=f"Your proposal for '{job.title}' was accepted.",
                link=f"/jobs/{jobId}",
                job_id=jobId,
                read=False,
                created_at=now,
            )
        )

        for other in other_proposals:
            db.add(
                Notification(
                    notification_id=str(uuid4()),
                    user_id=other.freelancer_id,
                    type="proposal_rejected",
                    title="Your proposal was not selected",
                    message=f"Your proposal for '{job.title}' was not selected.",
                    link=f"/jobs/{jobId}",
                    job_id=jobId,
                    read=False,
                    created_at=now,
                )
            )
    else:
        proposal.status = "rejected"
        db.add(
            Notification(
                notification_id=str(uuid4()),
                user_id=proposal.freelancer_id,
                type="proposal_rejected",
                title="Your proposal was not selected",
                message=f"Your proposal for '{job.title}' was not selected.",
                link=f"/jobs/{jobId}",
                job_id=jobId,
                read=False,
                created_at=now,
            )
        )

    await db.commit()
    await cache.bump_version("open_jobs")
    await cache.bump_version("sitemap")
    keys = [
        f"job:{jobId}",
        f"job:meta:{jobId}",
        f"dashboard:{user_id}",
        f"profile:{user_id}",
        f"user:me:{user_id}",
        f"dashboard:{proposal.freelancer_id}",
        f"profile:{proposal.freelancer_id}",
        f"user:me:{proposal.freelancer_id}",
        f"notif:{proposal.freelancer_id}",
    ]
    if action == "accept":
        for other in other_proposals:
            keys.extend([f"dashboard:{other.freelancer_id}", f"notif:{other.freelancer_id}"])
    await cache.delete(*keys)
    await cache.publish_notification(proposal.freelancer_id)
    if action == "accept":
        for other in other_proposals:
            await cache.publish_notification(other.freelancer_id)

    return {"success": True, "message": f"Proposal {action}ed successfully."}
