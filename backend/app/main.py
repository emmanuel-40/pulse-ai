from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.agent import router as agent_router
from app.api.attachments import router as attachments_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.notes import router as notes_router
from app.api.rag import router as rag_router
from app.core.config import settings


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
