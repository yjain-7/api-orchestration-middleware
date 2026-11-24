"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-11-22 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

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
    POSTGRES_ENUM_MAP,
    RequestSource,
    RoutingStrategy,
    UserRole,
    UserStatus,
)

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def pg_enum(name: str, enum_cls: type) -> postgresql.ENUM:
    return postgresql.ENUM(
        *[e.value for e in enum_cls],
        name=name,
        create_type=False,
    )


def upgrade() -> None:
    for enum_name, enum_cls in POSTGRES_ENUM_MAP.items():
        vals = ", ".join(f"'{e.value}'" for e in enum_cls)
        op.execute(f"CREATE TYPE {enum_name} AS ENUM ({vals});")

    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("org_api_key_prefix", sa.Text(), nullable=False),
        sa.Column("org_api_key_hash", sa.Text(), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)
    op.create_index("ix_organizations_org_api_key_prefix", "organizations", ["org_api_key_prefix"], unique=False)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", pg_enum("user_role", UserRole), nullable=False, server_default=sa.text("'member'")),
        sa.Column("status", pg_enum("user_status", UserStatus), nullable=False, server_default=sa.text("'active'")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
    )
    op.create_index("ix_users_org_id", "users", ["org_id"], unique=False)
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "api_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("auth_type", pg_enum("auth_type", AuthType), nullable=False),
        sa.Column("payload_structure", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("encrypted_secrets", sa.LargeBinary(), nullable=False),
        sa.Column("encryption_key_id", sa.Text(), nullable=False, server_default=sa.text("'k1'")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_credentials_org_id", "api_credentials", ["org_id"], unique=False)
    op.create_index("ix_api_credentials_created_by", "api_credentials", ["created_by"], unique=False)
    op.create_index("ix_api_credentials_updated_by", "api_credentials", ["updated_by"], unique=False)

    op.create_table(
        "api_credential_tokens",
        sa.Column("credential_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("encrypted_token", sa.LargeBinary(), nullable=False),
        sa.Column("token_type", sa.Text(), nullable=False, server_default=sa.text("'Bearer'")),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refresh_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["credential_id"], ["api_credentials.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("credential_id"),
    )
    op.create_index("ix_api_credential_tokens_org_id", "api_credential_tokens", ["org_id"], unique=False)

    op.create_table(
        "apis",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("kind", pg_enum("api_kind", ApiKind), nullable=False, server_default=sa.text("'http_api'")),
        sa.Column("category", pg_enum("api_category", ApiCategory), nullable=False),
        sa.Column("status", pg_enum("config_status", ConfigStatus), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("request_format", pg_enum("data_format", DataFormat), nullable=False, server_default=sa.text("'json'")),
        sa.Column("response_format", pg_enum("data_format", DataFormat), nullable=False, server_default=sa.text("'json'")),
        sa.Column("credential_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("cost_per_call", sa.Numeric(precision=12, scale=6), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_unit", pg_enum("cost_unit", CostUnit), nullable=False, server_default=sa.text("'per_call'")),
        sa.Column("billable_outcomes", postgresql.ARRAY(pg_enum("attempt_outcome", AttemptOutcome)), nullable=False, server_default=sa.text("'{succeeded}'::attempt_outcome[]")),
        sa.Column("payload_structure", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["credential_id"], ["api_credentials.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "slug", name="uq_apis_org_slug"),
    )
    op.create_index("ix_apis_org_id", "apis", ["org_id"], unique=False)
    op.create_index("ix_apis_credential_id", "apis", ["credential_id"], unique=False)
    op.create_index("ix_apis_created_by", "apis", ["created_by"], unique=False)
    op.create_index("ix_apis_updated_by", "apis", ["updated_by"], unique=False)

    op.create_table(
        "api_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("interaction_mode", pg_enum("interaction_mode", InteractionMode), nullable=False, server_default=sa.text("'stateless'")),
        sa.Column("routing_strategy", pg_enum("routing_strategy", RoutingStrategy), nullable=False, server_default=sa.text("'priority_failover'")),
        sa.Column(
            "fallback_on",
            postgresql.ARRAY(pg_enum("attempt_outcome", AttemptOutcome)),
            nullable=False,
            server_default=sa.text("'{timeout,network_error,http_5xx,rate_limited,circuit_open}'::attempt_outcome[]"),
        ),
        sa.Column("status", pg_enum("config_status", ConfigStatus), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("payload_structure", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "slug", name="uq_api_groups_org_slug"),
    )
    op.create_index("ix_api_groups_org_id", "api_groups", ["org_id"], unique=False)
    op.create_index("ix_api_groups_created_by", "api_groups", ["created_by"], unique=False)
    op.create_index("ix_api_groups_updated_by", "api_groups", ["updated_by"], unique=False)

    op.create_table(
        "api_group_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("weight", sa.Integer(), nullable=False, server_default=sa.text("100")),
        sa.Column("payload_structure", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("prompt_history", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["group_id"], ["api_groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["api_id"], ["apis.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "api_id", name="uq_api_group_items_group_api"),
    )
    op.create_index("ix_api_group_items_group_id", "api_group_items", ["group_id"], unique=False)
    op.create_index("ix_api_group_items_api_id", "api_group_items", ["api_id"], unique=False)
    op.create_index("ix_api_group_items_created_by", "api_group_items", ["created_by"], unique=False)
    op.create_index("ix_api_group_items_updated_by", "api_group_items", ["updated_by"], unique=False)

    op.create_table(
        "group_execution_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_spec_version", sa.Integer(), nullable=False),
        sa.Column("source", pg_enum("request_source", RequestSource), nullable=False, server_default=sa.text("'api'")),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("status", pg_enum("execution_status", ExecutionStatus), nullable=False),
        sa.Column("winning_api_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("total_response_time_ms", sa.Integer(), nullable=False),
        sa.Column("total_cost", sa.Numeric(precision=12, scale=6), nullable=False, server_default=sa.text("0")),
        sa.Column("request_masked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("response_masked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["api_groups.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["winning_api_id"], ["apis.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_group_exec_org_created", "group_execution_logs", ["org_id", "created_at"], unique=False)
    op.create_index("ix_group_exec_org_group_created", "group_execution_logs", ["org_id", "group_id", "created_at"], unique=False)
    op.create_index("ix_group_exec_group_id", "group_execution_logs", ["group_id"], unique=False)
    op.create_index("ix_group_exec_winning_api_id", "group_execution_logs", ["winning_api_id"], unique=False)
    op.create_index(
        "uq_group_exec_idempotency",
        "group_execution_logs",
        ["org_id", "group_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "api_execution_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_execution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_spec_version", sa.Integer(), nullable=False),
        sa.Column("api_spec_version", sa.Integer(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("http_status_code", sa.Integer(), nullable=True),
        sa.Column("outcome", pg_enum("attempt_outcome", AttemptOutcome), nullable=False),
        sa.Column("response_time_ms", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Numeric(precision=12, scale=6), nullable=False, server_default=sa.text("0")),
        sa.Column("request_masked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("response_masked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["group_execution_id"], ["group_execution_logs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["api_groups.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["api_id"], ["apis.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_execution_logs_group_execution_id", "api_execution_logs", ["group_execution_id"], unique=False)
    op.create_index("ix_api_exec_org_group_api_created", "api_execution_logs", ["org_id", "group_id", "api_id", "created_at"], unique=False)
    op.create_index("ix_api_exec_org_api_created", "api_execution_logs", ["org_id", "api_id", "created_at"], unique=False)
    op.create_index("ix_api_exec_group_id", "api_execution_logs", ["group_id"], unique=False)
    op.create_index("ix_api_exec_api_id", "api_execution_logs", ["api_id"], unique=False)

    for tbl in (
        "organizations",
        "users",
        "api_credentials",
        "api_credential_tokens",
        "apis",
        "api_groups",
        "api_group_items",
        "group_execution_logs",
        "api_execution_logs",
    ):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for tbl in (
        "api_execution_logs",
        "group_execution_logs",
        "api_group_items",
        "api_groups",
        "apis",
        "api_credential_tokens",
        "api_credentials",
        "users",
        "organizations",
    ):
        op.drop_table(tbl)

    for enum_name in reversed(list(POSTGRES_ENUM_MAP.keys())):
        op.execute(f"DROP TYPE IF EXISTS {enum_name};")
