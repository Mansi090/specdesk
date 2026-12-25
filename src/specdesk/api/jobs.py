from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from specdesk.api.deps import CurrentUser, SessionDep
from specdesk.models import Job

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    progress: int
    document_id: int | None
    error: str | None


@router.get("/{job_id}")
async def get_job(job_id: str, user: CurrentUser, session: SessionDep) -> JobOut:
    job = await session.get(Job, job_id)
    # 404 and not 403: a 403 would confirm that another user's job exists.
    if job is None or job.user_id != user.id:
        raise HTTPException(404, "Job not found.")
    return JobOut.model_validate(job)
