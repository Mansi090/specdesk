"""Shared dependencies. Routes ask for these by type, for example `user: CurrentUser`."""

from typing import Annotated

import structlog
from arq.connections import ArqRedis
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.db import get_session
from specdesk.models import User
from specdesk.services.security import read_token

log = structlog.get_logger()

LOGIN_ATTEMPTS = 20
LOGIN_WINDOW_S = 15 * 60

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


async def limit_login_attempts(request: Request, redis: QueueDep) -> None:
    """Slows down password guessing. Counted by address, so nobody can lock out someone else."""
    key = f"login:{request.client.host if request.client else 'unknown'}"
    try:
        attempts = await redis.incr(key)
        if attempts == 1:
            await redis.expire(key, LOGIN_WINDOW_S)
    except (RedisError, OSError):
        log.exception("login_limit_unavailable")  # a Redis outage must not stop logins
        return
    if attempts > LOGIN_ATTEMPTS:
        raise HTTPException(429, "Too many attempts. Please wait 15 minutes.")
