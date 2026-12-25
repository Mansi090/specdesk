from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from specdesk.api.deps import CurrentUser, SessionDep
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
    user: CurrentUser,  # results contain the standards' text, so same rule as /documents
    session: SessionDep,
    mode: Mode = "hybrid",
    strategy: Strategy = "clause",
    k: Annotated[int, Query(ge=1, le=50)] = 10,
    rerank: bool = False,
    document_id: int | None = None,
) -> list[Hit]:
    return await search(
        session, q, mode=mode, strategy=strategy, k=k, rerank=rerank, document_id=document_id
    )
