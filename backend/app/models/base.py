from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import ARRAY, Enum as SAEnum, JSON
from sqlalchemy.dialects.postgresql import JSONB

from app.models.enums import AttemptOutcome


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
