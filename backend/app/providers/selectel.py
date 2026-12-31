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
    ServiceRecord,
    TransactionRecord,
    to_utc_aware,
)

BASE_URL = "https://api.selectel.ru"
KEYSTONE_URL = "https://cloud.api.selcloud.ru/identity/v3/auth/tokens"
ACCOUNT_PROJECTS_URL = "https://api.selectel.ru/v2/projects"
COINS_PER_RUBLE = Decimal(100)
PAGE_LIMIT = 500
DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


class SelectelAdapter:
    def __init__(
        self,
        token: str,
        service_user: str = "",
        service_password: str = "",
        account_id: str = "",
        projects: str = "",
    ) -> None:
        self._token = token
        self._service_user = service_user
        self._service_password = service_password
        self._account_id = account_id
        self._projects = projects

    @classmethod
    def from_settings(cls) -> "SelectelAdapter":
        token = settings.SELECTEL_API_TOKEN.strip()
        service_user = settings.SELECTEL_SERVICE_USER.strip()
        service_password = settings.SELECTEL_SERVICE_PASSWORD
        account_id = settings.SELECTEL_ACCOUNT_ID.strip()
        has_iam = bool(service_user and service_password and account_id)
        if not token and not has_iam:
            raise ProviderError("Selectel: credentials are not configured")
        return cls(
            token,
            service_user=service_user,
            service_password=service_password,
            account_id=account_id,
            projects=settings.SELECTEL_PROJECTS.strip(),
        )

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

    async def _post_keystone(self, scope: dict[str, Any]) -> httpx.Response:
        payload = {
            "auth": {
                "identity": {
                    "methods": ["password"],
                    "password": {
                        "user": {
                            "name": self._service_user,
                            "domain": {"name": self._account_id},
                            "password": self._service_password,
                        }
                    },
                },
                "scope": scope,
            }
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                return await client.post(KEYSTONE_URL, json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Selectel: network error ({type(exc).__name__})"
            ) from exc

    async def _iam_get(self, url: str, token: str) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                return await client.get(
                    url,
                    headers={"X-Auth-Token": token, "Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Selectel: network error ({type(exc).__name__})"
            ) from exc

    async def fetch_services(self) -> list[ServiceRecord]:
        if not (self._service_user and self._service_password and self._account_id):
            raise ProviderError(
                "Selectel: cloud credentials are not configured "
                "(SELECTEL_SERVICE_USER, SELECTEL_SERVICE_PASSWORD, "
                "SELECTEL_ACCOUNT_ID)"
            )

        project_names: list[str] = []
        if self._projects:
            project_names = [
                name.strip() for name in self._projects.split(",") if name.strip()
            ]
        else:
            account_response = await self._post_keystone(
                {"domain": {"name": self._account_id}}
            )
            if account_response.status_code >= 400:
                raise ProviderError(
                    "Selectel: authentication failed "
                    f"(HTTP {account_response.status_code})"
                )
            account_token = _parse_keystone_token(account_response)
            projects_response = await self._iam_get(ACCOUNT_PROJECTS_URL, account_token)
            if projects_response.status_code >= 400:
                raise ProviderError(
                    "Selectel: failed to list projects "
                    f"(HTTP {projects_response.status_code})"
                )
            try:
                projects_payload = projects_response.json()
            except ValueError as exc:
                raise ProviderError("Selectel: invalid projects response") from exc
            raw_projects = (
                projects_payload.get("projects")
                if isinstance(projects_payload, dict)
                else None
            )
            if not isinstance(raw_projects, list):
                raise ProviderError("Selectel: unexpected projects response")
            for item in raw_projects:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                if isinstance(name, str) and name.strip():
                    project_names.append(name.strip())
        project_names = list(dict.fromkeys(project_names))

        services: list[ServiceRecord] = []
        seen_external_ids: set[str] = set()
        flavor_cache: dict[str, str | None] = {}
        last_error: str | None = None
        for project_name in project_names:
            project_response = await self._post_keystone(
                {
                    "project": {
                        "name": project_name,
                        "domain": {"name": self._account_id},
                    }
                }
            )
            if 400 <= project_response.status_code < 500:
                continue
            if project_response.status_code >= 500:
                raise ProviderError(
                    "Selectel: authentication failed "
                    f"(HTTP {project_response.status_code})"
                )
            project_token, project_body = _parse_keystone_token_and_body(
                project_response
            )
            nova_bases = _extract_nova_urls(project_body)
            for region, nova_url in nova_bases:
                try:
                    servers_response = await self._iam_get(
                        f"{nova_url}/servers/detail", project_token
                    )
                except ProviderError as exc:
                    last_error = str(exc)
                    continue
                if servers_response.status_code != 200:
                    last_error = f"HTTP {servers_response.status_code}"
                    continue
                try:
                    servers_payload = servers_response.json()
                except ValueError:
                    last_error = "invalid servers response"
                    continue
                raw_servers = (
                    servers_payload.get("servers")
                    if isinstance(servers_payload, dict)
                    else None
                )
                if not isinstance(raw_servers, list):
                    continue
                for server in raw_servers:
                    if not isinstance(server, dict):
                        continue
                    server_id = server.get("id")
                    if not server_id:
                        continue
                    server_id_str = str(server_id)
                    name = str(server.get("name") or server_id_str)
                    ip = _extract_server_ips(server.get("addresses"))
                    plan = "Cloud server"
                    flavor = server.get("flavor")
                    flavor_id = flavor.get("id") if isinstance(flavor, dict) else None
                    if flavor_id:
                        cache_key = str(flavor_id)
                        if cache_key in flavor_cache:
                            flavor_name = flavor_cache[cache_key]
                        else:
                            flavor_name = await self._fetch_flavor_name(
                                nova_url, project_token, cache_key
                            )
                            flavor_cache[cache_key] = flavor_name
                        if flavor_name:
                            plan = flavor_name
                    external_id = f"selectel:{region}:{server_id_str}"
                    if external_id in seen_external_ids:
                        continue
                    seen_external_ids.add(external_id)
                    services.append(
                        ServiceRecord(
                            external_id=external_id,
                            name=name,
                            plan=plan,
                            ip=ip,
                            note=None,
                        )
                    )
        if not services and last_error is not None:
            raise ProviderError(f"Selectel: could not list servers ({last_error})")
        return services

    async def _fetch_flavor_name(
        self, nova_url: str, token: str, flavor_id: str
    ) -> str | None:
        try:
            response = await self._iam_get(f"{nova_url}/flavors/{flavor_id}", token)
        except ProviderError:
            return None
        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        flavor = payload.get("flavor") if isinstance(payload, dict) else None
        if not isinstance(flavor, dict):
            return None
        raw_name = flavor.get("name") or flavor.get("original_name")
        return str(raw_name) if raw_name else None

    async def fetch_balance(self) -> BalanceResult:
        if not self._token:
            raise ProviderError(
                "Selectel: credentials are not configured (SELECTEL_API_TOKEN)"
            )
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
        if not self._token:
            raise ProviderError(
                "Selectel: credentials are not configured (SELECTEL_API_TOKEN)"
            )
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


def _parse_keystone_token_and_body(
    response: httpx.Response,
) -> tuple[str, dict[str, Any]]:
    token = response.headers.get("X-Subject-Token")
    if not token:
        raise ProviderError("Selectel: authentication failed (no token)")
    try:
        body = response.json()
    except ValueError as exc:
        raise ProviderError("Selectel: invalid authentication response") from exc
    if not isinstance(body, dict):
        raise ProviderError("Selectel: unexpected authentication response")
    return token, body


def _parse_keystone_token(response: httpx.Response) -> str:
    token, _ = _parse_keystone_token_and_body(response)
    return token


def _extract_nova_urls(body: dict[str, Any]) -> list[tuple[str, str]]:
    """Return (region, base_url) pairs for every compute endpoint in the
    Keystone catalog. Public endpoints (no ``admin-`` host) go first: the
    ``admin-*.cloud.api.servercore.com`` hosts do not resolve publicly.
    """
    token_obj = body.get("token")
    catalog = token_obj.get("catalog") if isinstance(token_obj, dict) else None
    if not isinstance(catalog, list):
        return []
    public: list[tuple[str, str]] = []
    admin: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in catalog:
        if not isinstance(entry, dict) or entry.get("type") != "compute":
            continue
        endpoints = entry.get("endpoints")
        if not isinstance(endpoints, list):
            continue
        for endpoint in endpoints:
            if not isinstance(endpoint, dict):
                continue
            url = endpoint.get("url")
            region = endpoint.get("region")
            if not isinstance(url, str) or not url or not isinstance(region, str):
                continue
            base = url.rstrip("/")
            pair = (region, base)
            if pair in seen:
                continue
            seen.add(pair)
            if "/admin-" in base:
                admin.append(pair)
            else:
                public.append(pair)
    return public + admin


def _extract_server_ips(addresses: Any) -> str | None:
    if not isinstance(addresses, dict):
        return None
    ips: list[str] = []
    for entries in addresses.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            addr = entry.get("addr")
            if addr:
                ips.append(str(addr))
    unique_ips = list(dict.fromkeys(ips))
    return ", ".join(unique_ips) if unique_ips else None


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
