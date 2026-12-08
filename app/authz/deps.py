from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from app.auth.tokens import verify_token, TokenValidationError
from app.logs import LogEvent, write_log


class User(BaseModel):
    userid: str
    username: str
    role: str


security = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
):
    # Verify the bearer token and return the user from its claims. Every
    # rejection writes an audit event (decided 2026-12-08): these happen before
    # any route body runs, so the routes' own audit calls never see them.
    # Not middleware, so /health (no dependency) is still never logged.

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    def reject(reason: str) -> HTTPException:
        # No user_id or username: the token is unverified, so any claim in it
        # is attacker-controlled. Never log the token itself.
        write_log(LogEvent(
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            action="token validation",
            user_id=None,
            username=None,
            endpoint=request.url.path,
            result="fail",
            details={"reason": reason, "method": request.method},
        ))
        return credentials_exception

    if credentials is None:
        raise reject("401: no bearer token")

    try:
        payload = verify_token(credentials.credentials)
    except TokenValidationError:
        # Fixed reason, nothing from the exception: invalid signature, expired,
        # and malformed all land here.
        raise reject("401: token failed validation") from None

    userid = payload.get('sub')
    if not userid:
        raise reject("401: token has no sub")

    return User(
        userid=userid,
        username=payload.get('username'),
        role=payload.get('role'))