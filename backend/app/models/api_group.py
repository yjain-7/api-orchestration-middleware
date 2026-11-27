from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ATTEMPT_OUTCOME_ARRAY, JSONB_TYPE, pg_enum, utc_now
from app.models.enums import AttemptOutcome, ConfigStatus, InteractionMode, RoutingStrategy


class ApiGroup(Base):
    __tablename__ = "api_groups"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    interaction_mode: Mapped[InteractionMode] = mapped_column(
        pg_enum(InteractionMode, "interaction_mode"),
        default=InteractionMode.stateless,
        nullable=False,
    )
    routing_strategy: Mapped[RoutingStrategy] = mapped_column(
        pg_enum(RoutingStrategy, "routing_strategy"),
        default=RoutingStrategy.priority_failover,
        nullable=False,
    )
    fallback_on: Mapped[list[AttemptOutcome]] = mapped_column(
        ATTEMPT_OUTCOME_ARRAY,
        default=lambda: [
            AttemptOutcome.timeout,
            AttemptOutcome.network_error,
            AttemptOutcome.http_5xx,
            AttemptOutcome.rate_limited,
            AttemptOutcome.circuit_open,
        ],
        nullable=False,
    )
    status: Mapped[ConfigStatus] = mapped_column(pg_enum(ConfigStatus, "config_status", create_type=False), default=ConfigStatus.draft, nullable=False)
    payload_structure: Mapped[dict[str, Any]] = mapped_column(JSONB_TYPE, nullable=False)
    spec_version: Mapped[int] = mapped_column(default=1, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_api_groups_org_slug"),
    )


class ApiGroupItem(Base):
    __tablename__ = "api_group_items"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    group_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("api_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    api_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("apis.id", ondelete="RESTRICT"), nullable=False, index=True)
    priority: Mapped[int] = mapped_column(nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    weight: Mapped[int] = mapped_column(nullable=False, default=100)
    payload_structure: Mapped[dict[str, Any]] = mapped_column(JSONB_TYPE, nullable=False)
    spec_version: Mapped[int] = mapped_column(default=1, nullable=False)
    prompt_history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB_TYPE, default=list, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("group_id", "api_id", name="uq_api_group_items_group_api"),
    )
