import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.config import settings
from app.schemas import LoginRequest, UsernameOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=UsernameOut)
async def login(payload: LoginRequest, request: Request) -> UsernameOut:
    username_ok = secrets.compare_digest(
        payload.username.encode("utf-8"), settings.ADMIN_USERNAME.encode("utf-8")
    )
    password_ok = secrets.compare_digest(
        payload.password.encode("utf-8"), settings.ADMIN_PASSWORD.encode("utf-8")
    )
    if not (username_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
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
