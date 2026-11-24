from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    JSON,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import (
    ApiCategory,
    ApiKind,
    AttemptOutcome,
    AuthType,
    ConfigStatus,
    CostUnit,
    DataFormat,
    ExecutionStatus,
    InteractionMode,
    RequestSource,
    RoutingStrategy,
    UserRole,
    UserStatus,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def pg_enum(enum_cls: type[StrEnum], name: str, create_type: bool = True) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda e: [m.value for m in e],
        create_type=create_type,
    )


JSONB_TYPE = JSON().with_variant(JSONB(), "postgresql")
ATTEMPT_OUTCOME_ARRAY = ARRAY(
    pg_enum(AttemptOutcome, name="attempt_outcome", create_type=False)
).with_variant(JSON(), "sqlite")


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    org_api_key_prefix: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    org_api_key_hash: Mapped[str] = mapped_column(Text, nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB_TYPE, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[UserRole] = mapped_column(pg_enum(UserRole, "user_role"), default=UserRole.member, nullable=False)
    status: Mapped[UserStatus] = mapped_column(pg_enum(UserStatus, "user_status"), default=UserStatus.active, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ApiCredential(Base):
    __tablename__ = "api_credentials"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    auth_type: Mapped[AuthType] = mapped_column(pg_enum(AuthType, "auth_type"), nullable=False)
    payload_structure: Mapped[dict[str, Any]] = mapped_column(JSONB_TYPE, default=dict, nullable=False)
    encrypted_secrets: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    encryption_key_id: Mapped[str] = mapped_column(Text, default="k1", nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApiCredentialToken(Base):
    __tablename__ = "api_credential_tokens"

    credential_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("api_credentials.id", ondelete="CASCADE"), primary_key=True)
    org_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    encrypted_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_type: Mapped[str] = mapped_column(Text, default="Bearer", nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refresh_count: Mapped[int] = mapped_column(default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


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
