import hashlib
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

import httpx

from app.config import settings
from app.providers.base import (
    BalanceResult,
    ProviderError,
    ServiceRecord,
    TransactionRecord,
    to_utc_aware,
)

IAM_TOKEN_URL = "https://iam.api.cloud.ru/api/v1/auth/token"
BILLING_BASE_URL = "https://billing.api.cloud.ru"
ORGANIZATION_BASE_URL = "https://organization.api.cloud.ru"
PAGE_SIZE = 5000
IP_RE = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}")

_VM_MARKERS = ("виртуальная машина", "virtual machine")


def _is_vm_resource(servname: str, resource_name: str) -> bool:
    """True when the consumption resource is a virtual machine instance."""
    name_low = (resource_name or "").lower()
    if name_low.startswith("vm-") and "disk" not in name_low:
        return True
    serv_low = (servname or "").lower()
    return any(marker in serv_low for marker in _VM_MARKERS)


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

    async def fetch_consumption_rows(
        self, days: int, start: datetime | None = None
    ) -> list[dict[str, Any]]:
        end_dt = datetime.now(timezone.utc)
        start_dt = (
            to_utc_aware(start) if start is not None else end_dt - timedelta(days=days)
        )
        start_date = _iso_z(start_dt)
        end_date = _iso_z(end_dt)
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
        return valid_rows

    async def fetch_transactions(self, since: datetime) -> list[TransactionRecord]:
        rows = await self.fetch_consumption_rows(settings.SYNC_LOOKBACK_DAYS, since)
        totals: dict[tuple[str, str, str], Decimal] = {}
        for row in rows:
            usedate = row.get("usedate")
            if not isinstance(usedate, str) or len(usedate) < 10:
                continue
            day = usedate[:10]
            servname = str(row.get("servname") or "")
            resource_raw = row.get("resource_id")
            resource_id = str(resource_raw).strip() if resource_raw is not None else ""
            raw_amount = row.get("amount_nds")
            try:
                amount = Decimal(str(raw_amount if raw_amount is not None else 0))
            except (InvalidOperation, ValueError) as exc:
                raise ProviderError("Cloud.ru: invalid consumption amount") from exc
            key = (day, servname, resource_id)
            totals[key] = totals.get(key, Decimal("0")) + amount

        records: list[TransactionRecord] = []
        for (day, servname, resource_id), total in totals.items():
            rounded = total.quantize(Decimal("0.01"))
            if rounded == 0:
                continue
            try:
                day_dt = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            digest = hashlib.sha256(
                f"{day}|{servname}|{resource_id}".encode("utf-8")
            ).hexdigest()
            records.append(
                TransactionRecord(
                    external_id=f"cloudru:charge:{digest}",
                    kind="charge",
                    amount=rounded,
                    currency="RUB",
                    happened_at=day_dt,
                    note=servname,
                    server_external_id=resource_id or None,
                )
            )
        records.sort(key=lambda record: record.happened_at)
        return records

    async def fetch_services(self) -> list[ServiceRecord]:
        rows = await self.fetch_consumption_rows(30)
        grouped: dict[str, dict[str, str]] = {}
        for row in rows:
            resource_raw = row.get("resource_id")
            resource_id = str(resource_raw).strip() if resource_raw is not None else ""
            if not resource_id:
                resource_id = "?"
            servname = str(row.get("servname") or "")
            resource_name = str(row.get("resource_name") or "")
            entry = grouped.setdefault(
                resource_id, {"servname": "", "resource_name": ""}
            )
            if not entry["servname"] and servname:
                entry["servname"] = servname
            if not entry["resource_name"] and resource_name:
                entry["resource_name"] = resource_name

        services: list[ServiceRecord] = []
        for resource_id in sorted(grouped):
            entry = grouped[resource_id]
            servname = entry["servname"]
            resource_name = entry["resource_name"] or servname
            # Only virtual machines are imported as servers; disks, object
            # storage and floating IPs stay transaction-level (no server link).
            if not _is_vm_resource(servname, resource_name):
                continue
            ip: str | None = None
            name = resource_name
            if "direct ip" in servname.lower():
                match = IP_RE.search(resource_name)
                if match:
                    ip = match.group(0)
                    name = ip
            if not name:
                name = servname or resource_id
            services.append(
                ServiceRecord(
                    external_id=resource_id,
                    name=name,
                    plan=servname,
                    ip=ip,
                    note=resource_name,
                )
            )
        return services


def _iso_z(value: datetime) -> str:
    return to_utc_aware(value).isoformat().replace("+00:00", "Z")
