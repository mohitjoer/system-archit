"""SQLAlchemy 2.0 models for application and chat data."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.encryption import decrypt_field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class AuthUser(Base):
    __tablename__ = "auth_users"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str] = mapped_column(String)
    email_hash: Mapped[str | None] = mapped_column(
        String, unique=True, index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String)
    image: Mapped[str | None] = mapped_column(String, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    @property
    def decrypted_email(self) -> str:
        return decrypt_field(self.email, aad=f"user:{self.user_id}:email") or ""


class UserData(Base):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_image: Mapped[str | None] = mapped_column(String, nullable=True)
    first_name: Mapped[str | None] = mapped_column(String, nullable=True)
    last_name: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    bio: Mapped[str | None] = mapped_column(String, nullable=True)
    skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    projects_done: Mapped[int] = mapped_column(Integer, default=0)
    experience_level: Mapped[str | None] = mapped_column(String, nullable=True)
    portfolio: Mapped[list[Any]] = mapped_column(JSON, default=list)
    company_name: Mapped[str | None] = mapped_column(String, nullable=True)
    company_website: Mapped[str | None] = mapped_column(String, nullable=True)
    jobs_posted: Mapped[list[Any]] = mapped_column(JSON, default=list)
    jobs_in_progress: Mapped[list[Any]] = mapped_column(JSON, default=list)
    jobs_finished: Mapped[list[Any]] = mapped_column(JSON, default=list)
    jobs_proposed: Mapped[list[Any]] = mapped_column(JSON, default=list)
    ratings: Mapped[float] = mapped_column(Float, default=0.0)
    reviews: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "userId": self.user_id,
            "userImage": self.user_image,
            "firstName": self.first_name,
            "lastName": self.last_name,
            "role": self.role,
            "bio": self.bio,
            "skills": self.skills,
            "projects_done": self.projects_done,
            "experienceLevel": self.experience_level,
            "portfolio": self.portfolio,
            "companyName": self.company_name,
            "companyWebsite": self.company_website,
            "jobsPosted": self.jobs_posted,
            "jobsInProgress": self.jobs_in_progress,
            "jobsFinished": self.jobs_finished,
            "jobsProposed": self.jobs_proposed,
            "ratings": self.ratings,
            "reviews": self.reviews,
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
        }


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_created", "status", "created_at"),
        Index("ix_jobs_client_created", "client_id", "created_at"),
    )

    job_id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String, index=True)
    budget: Mapped[float] = mapped_column(Float)
    budget_type: Mapped[str] = mapped_column(String, default="fixed")
    budget_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    client_id: Mapped[str] = mapped_column(String, index=True)
    freelancer_id: Mapped[str | None] = mapped_column(
        String, index=True, nullable=True
    )
    status: Mapped[str] = mapped_column(String, index=True, default="open")
    proposals: Mapped[list[Any]] = mapped_column(JSON, default=list)
    accepted_proposal_id: Mapped[str | None] = mapped_column(String, nullable=True)
    client_marked_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    freelancer_marked_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    references: Mapped[list[Any]] = mapped_column(JSON, default=list)
    resources: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "_id": self.job_id,
            "jobId": self.job_id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "budget": self.budget,
            "budgetType": self.budget_type,
            "budgetMax": self.budget_max,
            "deadline": _isoformat(self.deadline),
            "clientId": self.client_id,
            "freelancerId": self.freelancer_id,
            "status": self.status,
            "proposals": self.proposals,
            "acceptedProposalId": self.accepted_proposal_id,
            "clientMarkedComplete": self.client_marked_complete,
            "freelancerMarkedComplete": self.freelancer_marked_complete,
            "startedAt": _isoformat(self.started_at),
            "finishedAt": _isoformat(self.finished_at),
            "references": self.references,
            "resources": self.resources,
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
        }


class Proposal(Base):
    __tablename__ = "proposals"
    __table_args__ = (
        UniqueConstraint("job_id", "freelancer_id", name="uq_proposal_job_freelancer"),
        Index("ix_proposals_job_status", "job_id", "status"),
        Index("ix_proposals_freelancer_created", "freelancer_id", "created_at"),
    )

    proposal_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(String, index=True)
    freelancer_id: Mapped[str] = mapped_column(String, index=True)
    message: Mapped[str] = mapped_column(String)
    proposed_amount: Mapped[float] = mapped_column(Float)
    estimated_days: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "_id": self.proposal_id,
            "proposalId": self.proposal_id,
            "jobId": self.job_id,
            "freelancerId": self.freelancer_id,
            "message": self.message,
            "proposedAmount": self.proposed_amount,
            "estimatedDays": self.estimated_days,
            "status": self.status,
            "createdAt": _isoformat(self.created_at),
        }


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_read_created", "user_id", "read", "created_at"),
    )

    notification_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    type: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(String)
    link: Mapped[str | None] = mapped_column(String, nullable=True)
    job_id: Mapped[str | None] = mapped_column(String, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "_id": self.notification_id,
            "notificationId": self.notification_id,
            "userId": self.user_id,
            "type": self.type,
            "title": self.title,
            "message": self.message,
            "link": self.link,
            "jobId": self.job_id,
            "read": self.read,
            "createdAt": _isoformat(self.created_at),
        }


class Report(Base):
    __tablename__ = "reports"

    report_id: Mapped[str] = mapped_column(String, primary_key=True)
    reporter_id: Mapped[str] = mapped_column(String)
    reported_id: Mapped[str] = mapped_column(String, index=True)
    reason: Mapped[str] = mapped_column(String)
    job_id: Mapped[str | None] = mapped_column(
        String, unique=True, nullable=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    @property
    def decrypted_reason(self) -> str:
        return decrypt_field(self.reason, aad=f"report:{self.report_id}") or ""


class Room(Base):
    __tablename__ = "rooms"

    room_id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class RoomMessage(Base):
    __tablename__ = "room_messages"
    __table_args__ = (Index("ix_room_messages_room_ts", "room_id", "timestamp"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    room_id: Mapped[str] = mapped_column(
        String, ForeignKey("rooms.room_id", ondelete="CASCADE"), index=True
    )
    sender_id: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(String)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, default=utc_now
    )

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "_id": self.id,
            "senderId": self.sender_id,
            "role": self.role,
            "message": decrypt_field(self.message, aad=f"room:{self.room_id}") or "",
            "timestamp": _isoformat(self.timestamp),
        }
