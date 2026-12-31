import hashlib
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

import httpx

from app.config import settings
from app.providers.base import (
    BalanceResult,
    ProviderError,
    TransactionRecord,
    to_utc_aware,
)

IAM_TOKEN_URL = "https://iam.api.cloud.ru/api/v1/auth/token"
BILLING_BASE_URL = "https://billing.api.cloud.ru"
ORGANIZATION_BASE_URL = "https://organization.api.cloud.ru"
PAGE_SIZE = 5000


class CloudRuAdapter:
    def __init__(self, key_id: str, secret: str, agreement_id: str) -> None:
        self._key_id = key_id
        self._secret = secret
        self._agreement_id = agreement_id
        self._token: str | None = None

    @classmethod
    def from_settings(cls) -> "CloudRuAdapter":
        key_id = settings.CLOUD_RU_KEY_ID.strip()
        secret = settings.CLOUD_RU_SECRET_ID.strip()
        agreement_id = settings.CLOUD_RU_AGREEMENT_ID.strip()
        if not key_id or not secret or not agreement_id:
            raise ProviderError(
                "Cloud.ru: credentials are not configured "
                "(CLOUD_RU_KEY_ID, CLOUD_RU_SECRET_ID, CLOUD_RU_AGREEMENT_ID)"
            )
        return cls(key_id, secret, agreement_id)

    async def _fetch_token(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    IAM_TOKEN_URL,
                    json={"keyId": self._key_id, "secret": self._secret},
                )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Cloud.ru: network error ({type(exc).__name__})"
            ) from exc
        if response.status_code == 403:
            raise ProviderError(
                "Cloud.ru: access denied (HTTP 403) — check that the service "
                "account has the required role/permissions"
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"Cloud.ru: authentication failed (HTTP {response.status_code})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Cloud.ru: invalid authentication response") from exc
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not token:
            raise ProviderError("Cloud.ru: authentication failed (no access_token)")
        return str(token)

    async def _get_token(self) -> str:
        if not self._token:
            self._token = await self._fetch_token()
        return self._token

    async def _request(self, url: str, params: dict[str, Any] | None = None) -> Any:
        for attempt in range(2):
            token = await self._get_token()
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    response = await client.get(
                        url,
                        headers={"Authorization": f"Bearer {token}"},
                        params=params,
                    )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Cloud.ru: network error ({type(exc).__name__})"
                ) from exc
            if response.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if response.status_code == 401:
                raise ProviderError("Cloud.ru: authentication failed (HTTP 401)")
            if response.status_code == 403:
                raise ProviderError(
                    "Cloud.ru: access denied (HTTP 403) — check that the service "
                    "account has the required role/permissions"
                )
            if response.status_code >= 400:
                raise ProviderError(
                    f"Cloud.ru: API request failed (HTTP {response.status_code})"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise ProviderError("Cloud.ru: invalid JSON response") from exc
        raise ProviderError("Cloud.ru: authentication failed")

    async def fetch_balance(self) -> BalanceResult:
        safe_agreement = quote(self._agreement_id, safe="")
        payload = await self._request(
            f"{BILLING_BASE_URL}/v1/agreement/{safe_agreement}"
        )
        if not isinstance(payload, dict) or payload.get("balance") is None:
            raise ProviderError("Cloud.ru: balance value is missing")
        try:
            value = Decimal(str(payload["balance"]))
        except (InvalidOperation, ValueError) as exc:
            raise ProviderError("Cloud.ru: invalid balance value") from exc
        return BalanceResult(value=value, currency="RUB")

    async def fetch_transactions(self, since: datetime) -> list[TransactionRecord]:
        start_date = _iso_z(since)
        end_date = _iso_z(datetime.now(timezone.utc))
        rows: list[dict[str, Any]] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()
        while True:
            params: dict[str, Any] = {
                "agreement_id": self._agreement_id,
                "start_date": start_date,
                "end_date": end_date,
                "page_filter.page_size": PAGE_SIZE,
            }
            if page_token:
                params["page_filter.page_token"] = page_token
            payload = await self._request(
                f"{ORGANIZATION_BASE_URL}/v2/consumption", params=params
            )
            if not isinstance(payload, dict):
                raise ProviderError("Cloud.ru: unexpected consumption response")
            batch = payload.get("consumptions")
            if isinstance(batch, list):
                rows.extend(item for item in batch if isinstance(item, dict))
            next_token = payload.get("next_page_token")
            if not next_token:
                break
            next_token = str(next_token)
            if next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            page_token = next_token

        # Later rows with the same id override earlier ones; deleted rows drop the id.
        by_id: dict[str, dict[str, Any] | None] = {}
        anonymous: list[dict[str, Any]] = []
        for row in rows:
            row_id = row.get("id")
            is_deleted = bool(row.get("is_delete"))
            if row_id is None:
                if not is_deleted:
                    anonymous.append(row)
                continue
            key = str(row_id)
            by_id[key] = None if is_deleted else row
        valid_rows = [row for row in by_id.values() if row is not None]
        valid_rows.extend(anonymous)

        totals: dict[tuple[str, str], Decimal] = {}
        for row in valid_rows:
            usedate = row.get("usedate")
            if not isinstance(usedate, str) or len(usedate) < 10:
                continue
            day = usedate[:10]
            servname = str(row.get("servname") or "")
            raw_amount = row.get("amount_nds")
            try:
                amount = Decimal(str(raw_amount if raw_amount is not None else 0))
            except (InvalidOperation, ValueError) as exc:
                raise ProviderError("Cloud.ru: invalid consumption amount") from exc
            key = (day, servname)
            totals[key] = totals.get(key, Decimal("0")) + amount

        records: list[TransactionRecord] = []
        for (day, servname), total in totals.items():
            rounded = total.quantize(Decimal("0.01"))
            if rounded == 0:
                continue
            try:
                day_dt = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            digest = hashlib.sha256(f"{day}|{servname}".encode("utf-8")).hexdigest()
            records.append(
                TransactionRecord(
                    external_id=f"cloudru:charge:{digest}",
                    kind="charge",
                    amount=rounded,
                    currency="RUB",
                    happened_at=day_dt,
                    note=servname,
                )
            )
        records.sort(key=lambda record: record.happened_at)
        return records


def _iso_z(value: datetime) -> str:
    return to_utc_aware(value).isoformat().replace("+00:00", "Z")
