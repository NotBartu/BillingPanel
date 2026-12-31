from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Protocol


@dataclass
class BalanceResult:
    value: Decimal
    currency: str


@dataclass
class ServiceRecord:
    external_id: str
    name: str
    plan: str
    ip: str | None
    note: str | None = None


@dataclass
class TransactionRecord:
    external_id: str
    kind: str
    amount: Decimal
    currency: str
    happened_at: datetime
    note: str | None
    server_external_id: str | None = None


class ProviderError(Exception):
    """User-facing provider error; the message must not contain secrets."""


def to_utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ProviderAdapter(Protocol):
    async def fetch_balance(self) -> BalanceResult: ...

    async def fetch_transactions(self, since: datetime) -> list[TransactionRecord]: ...

    async def fetch_services(self) -> list[ServiceRecord]: ...
