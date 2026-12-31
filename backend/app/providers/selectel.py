import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.config import settings
from app.providers.base import (
    BalanceResult,
    ProviderError,
    TransactionRecord,
    to_utc_aware,
)

BASE_URL = "https://api.selectel.ru"
COINS_PER_RUBLE = Decimal(100)
PAGE_LIMIT = 500
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


class SelectelAdapter:
    def __init__(self, token: str) -> None:
        self._token = token

    @classmethod
    def from_settings(cls) -> "SelectelAdapter":
        token = settings.SELECTEL_API_TOKEN.strip()
        if not token:
            raise ProviderError(
                "Selectel: credentials are not configured (SELECTEL_API_TOKEN)"
            )
        return cls(token)

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        headers = {"X-Token": self._token, "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(
                    f"{BASE_URL}{path}", headers=headers, params=params
                )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Selectel: network error ({type(exc).__name__})"
            ) from exc
        if response.status_code >= 400:
            raise ProviderError(
                f"Selectel: API request failed (HTTP {response.status_code})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Selectel: invalid JSON response") from exc
        if not isinstance(payload, dict):
            raise ProviderError("Selectel: unexpected response format")
        status = payload.get("status")
        if status is not None and status != "success":
            raise ProviderError("Selectel: API returned error status")
        return payload

    async def fetch_balance(self) -> BalanceResult:
        payload = await self._get("/v3/balances")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ProviderError("Selectel: unexpected balance response")
        billings = data.get("billings")
        if not isinstance(billings, list) or not billings:
            raise ProviderError("Selectel: no billing found in balance response")
        primary = next(
            (
                billing
                for billing in billings
                if isinstance(billing, dict)
                and billing.get("billing_type") == "primary"
            ),
            None,
        )
        if primary is None:
            primary = billings[0] if isinstance(billings[0], dict) else None
        if primary is None or primary.get("balances_values_sum") is None:
            raise ProviderError("Selectel: balance value is missing")
        try:
            value = Decimal(str(primary["balances_values_sum"])) / COINS_PER_RUBLE
        except (InvalidOperation, ValueError) as exc:
            raise ProviderError("Selectel: invalid balance value") from exc
        settings_data = data.get("settings")
        raw_currency = (
            settings_data.get("currency") if isinstance(settings_data, dict) else None
        )
        currency = str(raw_currency).strip().upper() if raw_currency else "RUB"
        return BalanceResult(value=value, currency=currency or "RUB")

    async def fetch_transactions(self, since: datetime) -> list[TransactionRecord]:
        now = datetime.now(timezone.utc)
        created_from = to_utc_aware(since).strftime(DATE_FORMAT)
        created_to = now.strftime(DATE_FORMAT)
        records: list[TransactionRecord] = []
        offset = 0
        while True:
            payload = await self._get(
                "/v2/billing/transactions",
                params={
                    "created_from": created_from,
                    "created_to": created_to,
                    "limit": PAGE_LIMIT,
                    "offset": offset,
                },
            )
            data = payload.get("data")
            if not isinstance(data, list):
                data = []
            for item in data:
                records.append(_map_item(item))
            if len(data) < PAGE_LIMIT:
                break
            offset += PAGE_LIMIT
        return records


def _map_item(item: Any) -> TransactionRecord:
    if not isinstance(item, dict):
        raise ProviderError("Selectel: unexpected transaction item")
    price = item.get("price")
    if price is None:
        raise ProviderError("Selectel: transaction price is missing")
    try:
        amount = (abs(Decimal(str(price))) / COINS_PER_RUBLE).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ProviderError("Selectel: invalid transaction price") from exc

    created_raw = item.get("created")
    if not isinstance(created_raw, str):
        raise ProviderError("Selectel: transaction date is missing")
    try:
        created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProviderError("Selectel: invalid transaction date") from exc

    description = item.get("description")
    note: str | None = None
    if isinstance(description, dict):
        note = description.get("ru") or description.get("en")
    if not note:
        transaction_type = item.get("transaction_type")
        note = str(transaction_type) if transaction_type else None
    else:
        note = str(note)

    id_meta = item.get("id_meta")
    external_id: str
    ids = id_meta.get("id") if isinstance(id_meta, dict) else None
    if isinstance(ids, list) and ids:
        billing = id_meta.get("billing") if isinstance(id_meta, dict) else None
        external_id = f"selectel:{billing}:{','.join(str(i) for i in ids)}"
    else:
        raw = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
        external_id = "selectel:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    kind = "topup" if item.get("dir") == "incoming" else "charge"
    return TransactionRecord(
        external_id=external_id,
        kind=kind,
        amount=amount,
        currency="RUB",
        happened_at=to_utc_aware(created),
        note=note,
    )
