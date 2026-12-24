from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.agent import router as agent_router
from app.api.attachments import router as attachments_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.notes import router as notes_router
from app.api.rag import router as rag_router
from app.core.config import settings
from app.services.cache import get_cache
from app.services.rate_limit import enforce_general_rate_limit


class GeneralAbuseMiddleware:
    """Lightweight ASGI throttle across all /api endpoints to stop button-mashing."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            request = Request(scope)
            path = request.url.path
            if path.startswith("/api/") and request.method != "OPTIONS":
                try:
                    app = scope.get("app")
                    cache = (getattr(app.state, "cache", None) if app is not None else None) or get_cache()
                    enforce_general_rate_limit(request, cache)
                except HTTPException as exc:
                    response = JSONResponse(
                        status_code=exc.status_code,
                        content={"detail": exc.detail},
                        headers=exc.headers,
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker = None
    if settings.inprocess_worker_enabled:
        from app.services.free_worker import InProcessWorker

        worker = InProcessWorker()
        worker.start()
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

    # Add the abuse throttle BEFORE CORS so CORS is outermost and attaches
    # Access-Control-Allow-Origin even to 429 responses.
    app.add_middleware(GeneralAbuseMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(attachments_router)
    app.include_router(notes_router)
    app.include_router(rag_router)
    app.include_router(agent_router)
    return app


app = create_app()
