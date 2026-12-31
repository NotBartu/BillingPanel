import math
import secrets
import time
from collections import deque

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.config import settings
from app.schemas import LoginRequest, UsernameOut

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
