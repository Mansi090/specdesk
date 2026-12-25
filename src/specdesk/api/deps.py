"""Shared dependencies. Routes ask for these by type, for example `user: CurrentUser`."""

from typing import Annotated

from arq.connections import ArqRedis
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.db import get_session
from specdesk.models import User
from specdesk.services.security import read_token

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
