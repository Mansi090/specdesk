from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import load_only

from specdesk.api.deps import CurrentUser, SessionDep
from specdesk.models import Answer, User

router = APIRouter(prefix="/answers", tags=["answers"])


class AnswerSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question: str
    status: str
    helpful: bool | None
    created_at: datetime


class AnswerOut(AnswerSummary):
    sources: list[dict[str, Any]]
    parts: list[dict[str, Any]]
    model: str
    cost_usd: float | None
    seconds: float


class Rating(BaseModel):
    helpful: bool


@router.get("")
async def list_answers(
    user: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AnswerSummary]:
    columns = [getattr(Answer, name) for name in AnswerSummary.model_fields]
    answers = await session.scalars(
        select(Answer)
        .where(Answer.user_id == user.id)
        .options(load_only(*columns))  # the stored passages are long
        .order_by(Answer.id.desc())
        .limit(limit)
    )
    return [AnswerSummary.model_validate(answer) for answer in answers]


@router.get("/{answer_id}")
async def get_answer(answer_id: int, user: CurrentUser, session: SessionDep) -> AnswerOut:
    return AnswerOut.model_validate(await _own_answer(answer_id, user, session))


@router.put("/{answer_id}/rating", status_code=204)
async def rate_answer(answer_id: int, body: Rating, user: CurrentUser, session: SessionDep) -> None:
    answer = await _own_answer(answer_id, user, session)
    answer.helpful = body.helpful
    await session.commit()


async def _own_answer(answer_id: int, user: User, session: SessionDep) -> Answer:
    answer = await session.get(Answer, answer_id)
    # The same reply for "not yours" and "does not exist", so ids reveal nothing.
    if answer is None or answer.user_id != user.id:
        raise HTTPException(404, "Answer not found.")
    return answer
