from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Numeric, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ATTEMPT_OUTCOME_ARRAY, JSONB_TYPE, pg_enum, utc_now
from app.models.enums import ApiCategory, ApiKind, AttemptOutcome, ConfigStatus, CostUnit, DataFormat


class Api(Base):
    __tablename__ = "apis"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[ApiKind] = mapped_column(pg_enum(ApiKind, "api_kind"), default=ApiKind.http_api, nullable=False)
    category: Mapped[ApiCategory] = mapped_column(pg_enum(ApiCategory, "api_category"), nullable=False)
    status: Mapped[ConfigStatus] = mapped_column(pg_enum(ConfigStatus, "config_status"), default=ConfigStatus.draft, nullable=False)
    request_format: Mapped[DataFormat] = mapped_column(pg_enum(DataFormat, "data_format"), default=DataFormat.json, nullable=False)
    response_format: Mapped[DataFormat] = mapped_column(pg_enum(DataFormat, "data_format", create_type=False), default=DataFormat.json, nullable=False)
    credential_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("api_credentials.id", ondelete="SET NULL"), nullable=True)
    cost_per_call: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    cost_unit: Mapped[CostUnit] = mapped_column(pg_enum(CostUnit, "cost_unit"), default=CostUnit.per_call, nullable=False)
    billable_outcomes: Mapped[list[AttemptOutcome]] = mapped_column(
        ATTEMPT_OUTCOME_ARRAY,
        default=lambda: [AttemptOutcome.succeeded],
        nullable=False,
    )
    payload_structure: Mapped[dict[str, Any]] = mapped_column(JSONB_TYPE, nullable=False)
    spec_version: Mapped[int] = mapped_column(default=1, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_apis_org_slug"),
    )
