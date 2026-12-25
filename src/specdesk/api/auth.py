import asyncio
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from specdesk.api.deps import SessionDep, limit_login_attempts
from specdesk.config import get_settings
from specdesk.models import User
from specdesk.services.security import create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(limit_login_attempts)])


class Credentials(BaseModel):
    email: EmailStr
    # The upper limit stops someone making us hash megabytes of text.
    password: str = Field(min_length=8, max_length=128)


class Registration(Credentials):
    signup_code: str = Field(default="", max_length=200)


class UserOut(BaseModel):
    id: int
    email: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


@router.post("/register", status_code=201)
async def register(body: Registration, session: SessionDep) -> UserOut:
    expected = get_settings().signup_code
    if expected and not secrets.compare_digest(body.signup_code.encode(), expected.encode()):
        raise HTTPException(403, "The invite code is not correct.")
    # argon2 is slow on purpose; in a thread it does not block other requests.
    password_hash = await asyncio.to_thread(hash_password, body.password)
    user = User(email=body.email.lower(), password_hash=password_hash)
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as error:
        # The unique constraint decides. Checking first would leave a race between two requests.
        raise HTTPException(409, "This email is already registered.") from error
    return UserOut(id=user.id, email=user.email)


@router.post("/login")
async def login(body: Credentials, session: SessionDep) -> TokenOut:
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    password_hash = user.password_hash if user else None
    valid = await asyncio.to_thread(verify_password, body.password, password_hash)
    if user is None or not valid:
        raise HTTPException(401, "Wrong email or password.")
    return TokenOut(access_token=create_token(user.id))
