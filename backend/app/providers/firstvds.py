import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.config import settings
from app.providers.base import (
    BalanceResult,
    ProviderError,
    ServiceRecord,
    TransactionRecord,
    to_utc_aware,
)

BASE_URL = "https://my.firstvds.ru/billmgr"
PAGE_SIZE = 1000
NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
CREDITED_STATUSES = {
    "зачислен",
    "зачислено",
    "оплачен",
    "оплачено",
    "проведен",
    "проведён",
    "paid",
    "credited",
}


def val(item: Any) -> str | None:
    """Extract a scalar string from BILLmanager's JSON conventions."""
    if item is None:
        return None
    if isinstance(item, dict):
        if "$" in item:
            raw = item["$"]
            return None if raw is None else str(raw)
        return None
    if isinstance(item, list):
        for element in item:
            extracted = val(element)
            if extracted is not None:
                return extracted
        return None
    return str(item)


def as_array(item: Any) -> list[Any]:
    if item is None:
        return []
    if isinstance(item, list):
        return item
    return [item]


def _as_dict(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if isinstance(item, list):
        for element in item:
            if isinstance(element, dict):
                return element
    return {}


def _parse_number(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    cleaned = raw.replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    match = NUMBER_RE.search(cleaned)
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(",", "."))
    except InvalidOperation:
        return None


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%d.%m.%Y %H:%M:%S",
            "%d.%m.%Y",
        ):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    return to_utc_aware(parsed)


def _normalize_currency(raw: str | None) -> str:
    if not raw:
        return "RUB"
    text = raw.strip()
    if not text:
        return "RUB"
    low = text.lower()
    if "руб" in low or "₽" in text or "rub" in low:
        return "RUB"
    if "$" in text or "usd" in low:
        return "USD"
    if "€" in text or "eur" in low:
        return "EUR"
    code = text.upper()[:3]
    return code or "RUB"


class FirstVdsAdapter:
    def __init__(self, login: str, password: str) -> None:
        self._login = login
        self._password = password

    @classmethod
    def from_settings(cls) -> "FirstVdsAdapter":
        login = settings.FIRST_VDS_LOGIN.strip()
        password = settings.FIRST_VDS_PASSWORD
        if not login or not password:
            raise ProviderError(
                "FirstVDS: credentials are not configured "
                "(FIRST_VDS_LOGIN, FIRST_VDS_PASSWORD)"
            )
        return cls(login, password)

    async def _request_doc(
        self, func: str, extra_params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "func": func,
            "out": "json",
            "authinfo": f"{self._login}:{self._password}",
        }
        if extra_params:
            params.update(extra_params)
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(BASE_URL, params=params)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"FirstVDS: network error ({type(exc).__name__})"
            ) from exc
        if response.status_code >= 400:
            raise ProviderError(
                f"FirstVDS: API request failed (HTTP {response.status_code})"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("FirstVDS: invalid JSON response") from exc
        if not isinstance(payload, dict):
            raise ProviderError("FirstVDS: unexpected response format")
        doc = _as_dict(payload.get("doc"))
        if not doc:
            raise ProviderError("FirstVDS: empty API response")
        error = doc.get("error")
        if error:
            error_dict = _as_dict(error) if not isinstance(error, str) else {}
            error_obj = val(error_dict.get("$object")) if error_dict else val(error)
            error_type = val(error_dict.get("$type")) if error_dict else None
            if error_obj == "forbidden_auth_method" or (
                error_type == "auth" and error_obj == "forbidden_auth_method"
            ):
                raise ProviderError(
                    "FirstVDS: API access forbidden — add this server's IP to the "
                    "whitelist in the FirstVDS profile (Доступ к API)"
                )
            message = None
            if error_dict:
                message = val(error_dict.get("msg")) or val(error_dict.get("detail"))
            message = message or error_obj or "unknown API error"
            raise ProviderError(f"FirstVDS: {message}")
        return doc

    async def _fetch_pages(self, func: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1
        total: int | None = None
        while True:
            doc = await self._request_doc(func, {"p_cnt": PAGE_SIZE, "p_num": page})
            if total is None:
                total_raw = val(doc.get("p_elems"))
                if total_raw:
                    try:
                        total = int(total_raw)
                    except ValueError:
                        total = None
            batch = [
                item for item in as_array(doc.get("elem")) if isinstance(item, dict)
            ]
            rows.extend(batch)
            if len(batch) < PAGE_SIZE:
                break
            if total is not None and len(rows) >= total:
                break
            page += 1
            if page > 10000:
                break
        return rows

    async def fetch_balance(self) -> BalanceResult:
        doc = await self._request_doc("whoami")
        user = _as_dict(doc.get("user"))
        balance_raw = val(user.get("$balance"))
        if balance_raw is None:
            raise ProviderError("FirstVDS: balance is missing in whoami response")
        amount = _parse_number(balance_raw)
        if amount is None:
            raise ProviderError("FirstVDS: invalid balance value")
        currency = _normalize_currency(val(user.get("$currency")))
        return BalanceResult(value=amount, currency=currency)

    async def fetch_services(self) -> list[ServiceRecord]:
        doc = await self._request_doc("vds", {"p_cnt": "1000", "p_num": "1"})
        services: list[ServiceRecord] = []
        for row in as_array(doc.get("elem")):
            if not isinstance(row, dict):
                continue
            external_id = val(row.get("id"))
            if not external_id:
                continue
            full_name = val(row.get("name"))
            domain = val(row.get("domain"))
            name = domain or full_name or external_id
            plan = "VDS"
            if full_name and " #" in full_name:
                prefix = full_name.split(" #", 1)[0].strip()
                if prefix:
                    plan = prefix
            ip = val(row.get("ip")) or None
            services.append(
                ServiceRecord(
                    external_id=external_id,
                    name=name,
                    plan=plan,
                    ip=ip,
                    note=full_name,
                )
            )
        return services

    async def fetch_transactions(self, since: datetime) -> list[TransactionRecord]:
        since_utc = to_utc_aware(since)
        records: list[TransactionRecord] = []
        records.extend(await self._fetch_payments(since_utc))
        records.extend(await self._fetch_expenses(since_utc))
        return records

    async def _fetch_payments(self, since: datetime) -> list[TransactionRecord]:
        rows = await self._fetch_pages("payment")
        records: list[TransactionRecord] = []
        for row in rows:
            row_id = val(row.get("id"))
            if not row_id:
                continue
            amount_raw = (
                val(row.get("paymethodamount_iso"))
                or val(row.get("subaccountamount_iso"))
                or val(row.get("amount"))
            )
            amount = _parse_number(amount_raw)
            if amount is None:
                continue
            number = val(row.get("number")) or ""
            is_refund = number.lower().startswith("return")
            status = val(row.get("status"))
            status_norm = status.strip().lower() if status else None
            if is_refund:
                amount = -abs(amount)
            else:
                if status_norm and status_norm not in CREDITED_STATUSES:
                    continue
                amount = abs(amount)
            date_raw = val(row.get("pay_date")) or val(row.get("create_date"))
            happened_at = _parse_date(date_raw)
            if happened_at is None or happened_at < since:
                continue
            note = f"Payment {number}" if number else "Payment"
            records.append(
                TransactionRecord(
                    external_id=f"firstvds:payment:{row_id}",
                    kind="topup",
                    amount=amount,
                    currency="RUB",
                    happened_at=happened_at,
                    note=note,
                )
            )
        return records

    async def _fetch_expenses(self, since: datetime) -> list[TransactionRecord]:
        rows = await self._fetch_pages("expense")
        records: list[TransactionRecord] = []
        for row in rows:
            row_id = val(row.get("id"))
            if not row_id:
                continue
            amount = _parse_number(val(row.get("amount")))
            if amount is None:
                continue
            date_raw = val(row.get("realdate")) or val(row.get("realdate_l"))
            happened_at = _parse_date(date_raw)
            if happened_at is None or happened_at < since:
                continue
            note = val(row.get("locale_name")) or val(row.get("intname")) or "Expense"
            main_item = val(row.get("main_item")) or val(row.get("item"))
            records.append(
                TransactionRecord(
                    external_id=f"firstvds:expense:{row_id}",
                    kind="charge",
                    amount=abs(amount),
                    currency="RUB",
                    happened_at=happened_at,
                    note=note,
                    server_external_id=main_item or None,
                )
            )
        return records
