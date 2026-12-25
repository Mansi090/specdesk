"""Shared dependencies. Routes ask for these by type, for example `user: CurrentUser`."""

import os
from datetime import timedelta
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.db import get_session
from specdesk.models import User
from specdesk.services.limits import count_up
from specdesk.services.security import read_token

LOGIN_ATTEMPTS = 20
LOGIN_WINDOW = timedelta(minutes=15)

SessionDep = Annotated[AsyncSession, Depends(get_session)]

_bearer = HTTPBearer(auto_error=False)  # we raise the 401 ourselves, with one message


async def current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    user_id = read_token(credentials.credentials) if credentials else None
    # Loaded on every request, so a deleted user's token stops working at once.
    user = await session.get(User, user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(401, "Please log in.", headers={"WWW-Authenticate": "Bearer"})
    return user


def get_queue(request: Request) -> ArqRedis:
    queue: ArqRedis = request.app.state.queue
    return queue


CurrentUser = Annotated[User, Depends(current_user)]
QueueDep = Annotated[ArqRedis, Depends(get_queue)]


async def limit_login_attempts(request: Request, session: SessionDep) -> None:
    """Slows down password guessing. Counted by address, so nobody can lock out someone else."""
    attempts = await count_up(session, f"login:{_address(request)}", LOGIN_WINDOW)
    if attempts > LOGIN_ATTEMPTS:
        raise HTTPException(429, "Too many attempts. Please wait 15 minutes.")


def _address(request: Request) -> str:
    # Vercel sets this header itself. Anywhere else a visitor could fake it.
    if "VERCEL" in os.environ and (address := request.headers.get("x-real-ip")):
        return address
    return request.client.host if request.client else "unknown"
