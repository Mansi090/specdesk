"""Run with: uv run uvicorn --factory specdesk.main:create_app"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules

from arq.connections import ArqRedis
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from specdesk import api
from specdesk.api.errors import add_error_handlers
from specdesk.api.middleware import BodyLimitMiddleware, RequestIdMiddleware
from specdesk.config import get_settings
from specdesk.services.logs import configure_logging
from specdesk.services.security import require_jwt_secret

WEB_DIR = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await app.state.queue.aclose()


def create_app() -> FastAPI:
    configure_logging()
    require_jwt_secret()  # fail at startup, not on the first login
    settings = get_settings()
    app = FastAPI(title="SpecDesk", lifespan=lifespan)
    # Connects on first use, so a Redis outage breaks uploads but not login or search.
    app.state.queue = ArqRedis.from_url(settings.redis_url)
    # Multipart adds boundaries and form fields on top of the file, hence the extra 1 MB.
    app.add_middleware(BodyLimitMiddleware, max_bytes=(settings.max_upload_mb + 1) * 1024 * 1024)
    app.add_middleware(RequestIdMiddleware)  # added last, so it runs first
    add_error_handlers(app)
    # Any module in api/ that defines `router` is mounted; adding a feature never edits this file.
    for module in iter_modules(api.__path__, "specdesk.api."):
        if router := getattr(import_module(module.name), "router", None):
            app.include_router(router)
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    return app
