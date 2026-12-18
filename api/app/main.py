import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request

from app.config import get_settings

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not settings.API_KEY:
            logger.warning("API_KEY is empty. API authentication is disabled.")
        yield

    async def require_api_key(
        request: Request,
        key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    ) -> None:
        if not settings.API_KEY or request.scope["endpoint"] is health:
            return
        if key is None or not compare_digest(key.encode(), settings.API_KEY.encode()):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")

    app = FastAPI(
        title="Rajai Mode",
        lifespan=lifespan,
        dependencies=[Depends(require_api_key)],
        # FastAPI's built-in docs bypass route dependencies. Only enable them locally.
        openapi_url=None if settings.API_KEY else "/openapi.json",
    )

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app
