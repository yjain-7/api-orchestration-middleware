from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    owner = "owner"
    admin = "admin"
    member = "member"


class UserStatus(StrEnum):
    active = "active"
    invited = "invited"
    disabled = "disabled"


class ApiKind(StrEnum):
    http_api = "http_api"


class ApiCategory(StrEnum):
    otp = "otp"
    kyc = "kyc"
    payment = "payment"
    llm = "llm"
    custom = "custom"


class DataFormat(StrEnum):
    json = "json"


class AuthType(StrEnum):
    none = "none"
    api_key = "api_key"
    bearer_token = "bearer_token"
    basic_auth = "basic_auth"
    token_rotation = "token_rotation"
    hmac_signature = "hmac_signature"
    custom_headers = "custom_headers"


class ConfigStatus(StrEnum):
    draft = "draft"
    active = "active"
    disabled = "disabled"


class InteractionMode(StrEnum):
    stateless = "stateless"
    side_effect = "side_effect"
    async_webhook = "async_webhook"


class RoutingStrategy(StrEnum):
    priority_failover = "priority_failover"
    weighted = "weighted"
    lowest_cost = "lowest_cost"
    lowest_latency = "lowest_latency"


class ExecutionStatus(StrEnum):
    succeeded = "succeeded"
    failed = "failed"
    processing_async = "processing_async"


class AttemptOutcome(StrEnum):
    succeeded = "succeeded"
    timeout = "timeout"
    http_4xx = "http_4xx"
    http_5xx = "http_5xx"
    rate_limited = "rate_limited"
    auth_error = "auth_error"
    transform_error = "transform_error"
    circuit_open = "circuit_open"
    network_error = "network_error"


class RequestSource(StrEnum):
    api = "api"
    mcp = "mcp"
    playground = "playground"


class CostUnit(StrEnum):
    per_call = "per_call"
    per_1k_tokens = "per_1k_tokens"
    percentage_bps = "percentage_bps"


POSTGRES_ENUM_MAP: dict[str, type[StrEnum]] = {
    "user_role": UserRole,
    "user_status": UserStatus,
    "api_kind": ApiKind,
    "api_category": ApiCategory,
    "data_format": DataFormat,
    "auth_type": AuthType,
    "config_status": ConfigStatus,
    "interaction_mode": InteractionMode,
    "routing_strategy": RoutingStrategy,
    "execution_status": ExecutionStatus,
    "attempt_outcome": AttemptOutcome,
    "request_source": RequestSource,
    "cost_unit": CostUnit,
}
