from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.db import get_session
from specdesk.retrieval.chunking import Strategy
from specdesk.retrieval.search import Hit, Mode, search

router = APIRouter(tags=["search"])


class HitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: int
    code: str
    title: str
    page: int
    clause: str | None
    text: str
    score: float


@router.get("/search", response_model=list[HitOut])
async def search_documents(
    q: Annotated[str, Query(min_length=2, max_length=500)],
    session: Annotated[AsyncSession, Depends(get_session)],
    mode: Mode = "hybrid",
    strategy: Strategy = "clause",
    k: Annotated[int, Query(ge=1, le=50)] = 10,
    rerank: bool = False,
) -> list[Hit]:
    return await search(session, q, mode=mode, strategy=strategy, k=k, rerank=rerank)
