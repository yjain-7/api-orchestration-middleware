from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import JSONB_TYPE, pg_enum, utc_now
from app.models.enums import AttemptOutcome, ExecutionStatus, RequestSource


class GroupExecutionLog(Base):
    __tablename__ = "group_execution_logs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("api_groups.id", ondelete="RESTRICT"), nullable=False)
    group_spec_version: Mapped[int] = mapped_column(nullable=False)
    source: Mapped[RequestSource] = mapped_column(pg_enum(RequestSource, "request_source"), default=RequestSource.api, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ExecutionStatus] = mapped_column(pg_enum(ExecutionStatus, "execution_status"), nullable=False)
    winning_api_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("apis.id", ondelete="SET NULL"), nullable=True)
    attempt_count: Mapped[int] = mapped_column(nullable=False, default=1)
    fallback_used: Mapped[bool] = mapped_column(nullable=False, default=False)
    total_response_time_ms: Mapped[int] = mapped_column(nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    request_masked: Mapped[dict[str, Any] | None] = mapped_column(JSONB_TYPE, nullable=True)
    response_masked: Mapped[dict[str, Any] | None] = mapped_column(JSONB_TYPE, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_group_exec_org_created", "org_id", "created_at"),
        Index("ix_group_exec_org_group_created", "org_id", "group_id", "created_at"),
        Index(
            "uq_group_exec_idempotency",
            "org_id",
            "group_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class ApiExecutionLog(Base):
    __tablename__ = "api_execution_logs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    group_execution_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("group_execution_logs.id", ondelete="CASCADE"), nullable=False, index=True)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("api_groups.id", ondelete="RESTRICT"), nullable=False)
    api_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("apis.id", ondelete="RESTRICT"), nullable=False)
    item_spec_version: Mapped[int] = mapped_column(nullable=False)
    api_spec_version: Mapped[int] = mapped_column(nullable=False)
    attempt_number: Mapped[int] = mapped_column(nullable=False)
    http_status_code: Mapped[int | None] = mapped_column(nullable=True)
    outcome: Mapped[AttemptOutcome] = mapped_column(pg_enum(AttemptOutcome, "attempt_outcome"), nullable=False)
    response_time_ms: Mapped[int] = mapped_column(nullable=False)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    request_masked: Mapped[dict[str, Any] | None] = mapped_column(JSONB_TYPE, nullable=True)
    response_masked: Mapped[dict[str, Any] | None] = mapped_column(JSONB_TYPE, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_api_exec_org_group_api_created", "org_id", "group_id", "api_id", "created_at"),
        Index("ix_api_exec_org_api_created", "org_id", "api_id", "created_at"),
    )
