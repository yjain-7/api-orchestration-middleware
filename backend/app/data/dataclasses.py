from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class CachedToken:
    token: str
    token_type: str
    expires_at: datetime


@dataclass
class RenderedRequest:
    url: str
    query: dict[str, Any]
    headers: dict[str, str]
    body: Any
