import math
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

ServerCycleLiteral = Literal[
    "balance", "monthly", "quarterly", "semiannual", "annual", "once"
]
TransactionKindLiteral = Literal["topup", "charge"]
SourceLiteral = Literal["manual", "api", "email"]


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_utc(dt: datetime) -> str:
    return ensure_utc(dt).isoformat()


UTCDateTime = Annotated[
    datetime, PlainSerializer(_serialize_utc, return_type=str, when_used="json")
]


def _check_finite(value: float | None) -> float | None:
    if value is not None and not math.isfinite(value):
        raise ValueError("must be a finite number")
    return value


class LoginRequest(BaseModel):
    username: str
    password: str


class TelegramLoginRequest(BaseModel):
    init_data: str


class UsernameOut(BaseModel):
    username: str


class ProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    kind: str


class ForecastOut(BaseModel):
    account_id: int
    avg_daily_charge: float | None
    days_left: float | None
    depletion_date: UTCDateTime | None
    recommended_topup_30d: float | None
    currency: str
    balance: float | None


class AccountOut(BaseModel):
    id: int
    provider_id: int
    provider_slug: str
    provider_name: str
    name: str
    note: str | None
    currency: str
    archived: bool
    created_at: UTCDateTime
    last_balance: float | None
    last_balance_at: UTCDateTime | None
    last_sync_at: UTCDateTime | None
    last_sync_error: str | None
    forecast: ForecastOut | None = None
    alert_balance_rub: float | None = None
    alert_days_left: float | None = None


class SyncResultOut(BaseModel):
    account_id: int
    balance: float | None
    snapshots_added: int
    transactions_added: int
    error: str | None


class SyncAllOut(BaseModel):
    results: list[SyncResultOut]


class AccountCreate(BaseModel):
    provider_id: int
    name: str = Field(min_length=1)
    note: str | None = None
    currency: str = Field(default="RUB", min_length=3, max_length=3)


class AccountUpdate(BaseModel):
    name: str = Field(default=None, min_length=1)
    note: str | None = None
    archived: bool = Field(default=None)
    alert_balance_rub: float | None = None
    alert_days_left: float | None = None


class SnapshotOut(BaseModel):
    id: int
    account_id: int
    value: float
    currency: str
    taken_at: UTCDateTime
    source: str


class SnapshotCreate(BaseModel):
    value: float
    currency: str = Field(default="RUB", min_length=3, max_length=3)
    taken_at: datetime | None = None
    source: SourceLiteral = "manual"

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: float) -> float:
        return _check_finite(value)

    @field_validator("taken_at")
    @classmethod
    def normalize_taken_at(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class ServerOut(BaseModel):
    id: int
    account_id: int
    name: str
    plan: str
    ip: str | None
    price: float | None
    currency: str
    cycle: str
    discount_pct: float | None
    note: str | None
    next_charge_at: UTCDateTime | None
    archived: bool
    created_at: UTCDateTime
    spend_30d: float | None = None


class ServerCreate(BaseModel):
    account_id: int
    name: str = Field(min_length=1)
    plan: str = Field(min_length=1)
    ip: str | None = None
    price: float | None = None
    currency: str = Field(default="RUB", min_length=3, max_length=3)
    cycle: ServerCycleLiteral = "balance"
    discount_pct: float | None = None
    note: str | None = None
    next_charge_at: datetime | None = None

    @field_validator("price", "discount_pct")
    @classmethod
    def validate_finite(cls, value: float | None) -> float | None:
        return _check_finite(value)

    @field_validator("next_charge_at")
    @classmethod
    def normalize_next_charge_at(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class ServerUpdate(BaseModel):
    name: str = Field(default=None, min_length=1)
    plan: str = Field(default=None, min_length=1)
    ip: str | None = None
    price: float | None = None
    currency: str = Field(default=None, min_length=3, max_length=3)
    cycle: ServerCycleLiteral = Field(default=None)
    discount_pct: float | None = None
    note: str | None = None
    next_charge_at: datetime | None = None
    archived: bool = Field(default=None)

    @field_validator("price", "discount_pct")
    @classmethod
    def validate_finite(cls, value: float | None) -> float | None:
        return _check_finite(value)

    @field_validator("next_charge_at")
    @classmethod
    def normalize_next_charge_at(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class TransactionOut(BaseModel):
    id: int
    account_id: int
    account_name: str
    provider_slug: str
    server_id: int | None
    server_name: str | None
    kind: str
    amount: float
    currency: str
    happened_at: UTCDateTime
    source: str
    external_id: str | None
    note: str | None


class TransactionCreate(BaseModel):
    account_id: int
    server_id: int | None = None
    kind: TransactionKindLiteral
    amount: float
    currency: str = Field(default="RUB", min_length=3, max_length=3)
    happened_at: datetime | None = None
    source: SourceLiteral = "manual"
    external_id: str | None = None
    note: str | None = None

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value: float) -> float:
        return _check_finite(value)

    @field_validator("happened_at")
    @classmethod
    def normalize_happened_at(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class TransactionUpdate(BaseModel):
    server_id: int | None = None
    kind: TransactionKindLiteral = Field(default=None)
    amount: float = Field(default=None)
    currency: str = Field(default=None, min_length=3, max_length=3)
    happened_at: datetime = Field(default=None)
    note: str | None = None

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value: float | None) -> float | None:
        return _check_finite(value)

    @field_validator("happened_at")
    @classmethod
    def normalize_happened_at(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class DashboardOut(BaseModel):
    month_label: str
    month_topups: float
    month_charges: float
    month_net: float
    accounts_count: int
    servers_count: int
    accounts: list[AccountOut]
    recent_transactions: list[TransactionOut]


class DailyPointOut(BaseModel):
    date: str
    charges: float
    topups: float


class DailyOut(BaseModel):
    days: list[DailyPointOut]
