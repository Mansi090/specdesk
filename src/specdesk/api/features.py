from fastapi import APIRouter

from specdesk.config import get_settings

router = APIRouter(tags=["features"])


@router.get("/features")
async def features() -> dict[str, bool]:
    """What this installation offers, so the page shows only what works."""
    settings = get_settings()
    return {
        "answers": bool(settings.anthropic_api_key),
        "uploads": settings.uploads_enabled,
        "signup_code": bool(settings.signup_code),
    }
