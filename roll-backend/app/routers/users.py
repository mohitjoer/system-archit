"""User onboarding, profile, and reporting routes."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.tables import Job, Report, UserData
from app.schemas.user import EditUserRequest, RegisterUserRequest, ReportUserRequest
from app.services.jobs_service import get_profile_projects

router = APIRouter(tags=["users"])


def _current_user_id(current_user: dict) -> str:
    return str(current_user.get("id") or current_user.get("sub") or "")


async def _get_user_or_404(db: AsyncSession, user_id: str) -> UserData:
    user = await db.scalar(select(UserData).where(UserData.user_id == user_id))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.post("/api/user/register")
async def register_user(
    body: RegisterUserRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    if body.userId and body.userId != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    existing = await db.scalar(select(UserData).where(UserData.user_id == user_id))
    if existing:
        return {"success": True, "message": "Already registered"}

    role = (body.role or "").strip().lower()
    if role not in ("client", "freelancer"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pick a role before continuing.",
        )

    base_kwargs = {
        "user_id": user_id,
        "user_image": body.userImage or current_user.get("image") or "",
        "first_name": body.firstName,
        "last_name": body.lastName or "",
        "role": role,
        "bio": body.bio or "",
        "jobs_in_progress": [],
        "jobs_finished": [],
        "ratings": 0,
        "reviews": [],
    }

    if role == "client":
        doc = UserData(
            **base_kwargs,
            company_name=body.companyName or "",
            company_website=body.companyWebsite or "",
            jobs_posted=[],
        )
    else:
        doc = UserData(
            **base_kwargs,
            skills=body.skills or [],
            experience_level=body.experienceLevel or "beginner",
            portfolio=[p.model_dump() for p in (body.portfolio or [])],
            projects_done=0,
            jobs_proposed=[],
        )

    db.add(doc)
    await db.commit()
    return {"success": True}


@router.get("/api/user/me")
async def get_me(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    user = await db.scalar(select(UserData).where(UserData.user_id == user_id))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"success": True, "data": user.to_api_dict()}


@router.patch("/api/user/edit")
async def edit_user(
    body: EditUserRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    user = await _get_user_or_404(db, user_id)

    updates: dict = {}
    # Common fields
    for field in ("bio", "firstName", "lastName"):
        value = getattr(body, field)
        if value is not None:
            updates[field] = value

    if user.role == "freelancer":
        for field in ("skills", "experienceLevel"):
            value = getattr(body, field)
            if value is not None:
                updates[field] = value
        if body.portfolio is not None:
            updates["portfolio"] = [p.model_dump() for p in body.portfolio]
    elif user.role == "client":
        for field in ("companyName", "companyWebsite"):
            value = getattr(body, field)
            if value is not None:
                updates[field] = value

    if not updates:
        return {"success": True, "message": "Profile updated successfully"}

    field_map = {
        "bio": "bio",
        "firstName": "first_name",
        "lastName": "last_name",
        "skills": "skills",
        "portfolio": "portfolio",
        "experienceLevel": "experience_level",
        "companyName": "company_name",
        "companyWebsite": "company_website",
    }
    for key, value in updates.items():
        setattr(user, field_map[key], value)

    await db.commit()
    return {"success": True, "message": "Profile updated successfully"}


@router.get("/api/user/client")
async def get_client_profile(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    user = await db.scalar(
        select(UserData).where(UserData.user_id == user_id, UserData.role == "client")
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="client profile not found")

    data = {
        "userId": user.user_id,
        "name": f"{user.first_name or ''} {user.last_name or ''}".strip(),
        "role": user.role,
        "image": user.user_image,
        "bio": user.bio,
        "companyName": user.company_name,
        "companyWebsite": user.company_website,
        "jobsPosted": user.jobs_posted or [],
        "jobsOngoing": user.jobs_in_progress or [],
        "jobsFinished": user.jobs_finished or [],
    }
    return {"success": True, "data": data}


@router.get("/api/user/freelancer")
async def get_freelancer_profile(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    user = await db.scalar(
        select(UserData).where(UserData.user_id == user_id, UserData.role == "freelancer")
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Freelancer profile not found",
        )

    return {"success": True, "data": user.to_api_dict()}


@router.get("/api/user/client-jobs")
async def get_client_jobs(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    user_id = _current_user_id(current_user)
    result = await db.execute(
        select(Job).where(Job.client_id == user_id).order_by(Job.created_at.desc())
    )
    jobs = list(result.scalars().all())
    return {"success": True, "data": [j.to_api_dict() for j in jobs]}


@router.get("/api/profile/{userid}")
async def get_profile(
    userid: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    user = await db.scalar(select(UserData).where(UserData.user_id == userid))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    projects = await get_profile_projects(db, userid, user.role or "")
    return {"success": True, "user": user.to_api_dict(), "projects": projects}


@router.post("/api/user/report")
async def report_user(
    body: ReportUserRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    reporter_id = _current_user_id(current_user)
    if not reporter_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    if body.reporterId and body.reporterId != reporter_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    if not body.reportedId or not body.reason or not body.jobId:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reportedId, reason, and jobId are required",
        )

    report = Report(
        report_id=str(uuid4()),
        reporter_id=reporter_id,
        reported_id=body.reportedId,
        reason=body.reason,
        job_id=body.jobId,
    )
    db.add(report)

    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has already been reported",
        )

    job = await db.scalar(select(Job).where(Job.job_id == body.jobId))
    if job:
        job.status = "cancelled"

    await db.commit()
    return {"success": True, "message": "Report submitted and job cancelled"}
