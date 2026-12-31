import hashlib
import hmac
import json
import math
import secrets
import time
import urllib.parse
from collections import deque

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.config import settings
from app.schemas import LoginRequest, TelegramLoginRequest, UsernameOut

router = APIRouter(prefix="/auth", tags=["auth"])

_login_failures: dict[str, deque[float]] = {}


def _is_rate_limited(ip: str) -> int | None:
    entries = _login_failures.get(ip)
    if not entries:
        return None
    now = time.time()
    cutoff = now - settings.LOGIN_WINDOW_SECONDS
    while entries and entries[0] <= cutoff:
        entries.popleft()
    if not entries:
        _login_failures.pop(ip, None)
        return None
    if len(entries) < settings.LOGIN_MAX_FAILURES:
        return None
    remaining = settings.LOGIN_WINDOW_SECONDS - (now - entries[0])
    return max(1, math.ceil(remaining))


def _record_login_failure(ip: str) -> None:
    now = time.time()
    cutoff = now - settings.LOGIN_WINDOW_SECONDS
    entries = _login_failures.setdefault(ip, deque())
    while entries and entries[0] <= cutoff:
        entries.popleft()
    entries.append(now)


@router.post("/login", response_model=UsernameOut)
async def login(payload: LoginRequest, request: Request) -> UsernameOut:
    ip = request.client.host if request.client is not None else "unknown"
    retry_after = _is_rate_limited(ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Слишком много попыток входа. Подождите {retry_after} сек.",
        )

    username_ok = secrets.compare_digest(
        payload.username.encode("utf-8"), settings.ADMIN_USERNAME.encode("utf-8")
    )
    password_ok = secrets.compare_digest(
        payload.password.encode("utf-8"), settings.ADMIN_PASSWORD.encode("utf-8")
    )
    if not (username_ok and password_ok):
        _record_login_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
        )

    _login_failures.pop(ip, None)
    request.session["user"] = settings.ADMIN_USERNAME
    return UsernameOut(username=settings.ADMIN_USERNAME)


@router.post("/telegram", response_model=UsernameOut)
async def telegram_login(
    payload: TelegramLoginRequest, request: Request
) -> UsernameOut:
    bot_token = settings.TELEGRAM_BOT_TOKEN
    if not bot_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram login is not configured",
        )

    pairs = urllib.parse.parse_qsl(payload.init_data)
    fields = dict(pairs)
    received_hash = fields.get("hash")
    if not received_hash:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Telegram signature",
        )

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(pairs) if key != "hash"
    )
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Telegram signature",
        )

    try:
        auth_date = int(fields.get("auth_date") or 0)
    except (TypeError, ValueError):
        auth_date = 0
    if not auth_date or time.time() - auth_date > 86400:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Telegram data is too old",
        )

    admin_chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
    if admin_chat_id:
        telegram_user_id: object = None
        try:
            user_data = json.loads(fields.get("user") or "")
            if isinstance(user_data, dict):
                telegram_user_id = user_data.get("id")
        except (TypeError, ValueError, json.JSONDecodeError):
            telegram_user_id = None
        if telegram_user_id is None or str(telegram_user_id) != admin_chat_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for this Telegram user",
            )

    request.session["user"] = settings.ADMIN_USERNAME
    return UsernameOut(username=settings.ADMIN_USERNAME)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request) -> Response:
    request.session.clear()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UsernameOut)
async def me(request: Request) -> UsernameOut:
    username = request.session.get("user")
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    return UsernameOut(username=username)
