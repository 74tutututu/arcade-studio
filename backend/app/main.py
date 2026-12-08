from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request

from app.config import Settings
from app.database import create_database_engine, create_session_factory
from app.health import dependencies_ready
from app.routers.auth import router as auth_router
from app.routers.games import router as games_router
from app.routers.publish import router as publish_router
from app.routers.tasks import router as tasks_router
from app.storage import create_storage_client


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an app. All state hangs off the returned instance, never module globals,
    so a second app (tests) cannot repoint the first one's database or bucket."""
    active_settings = settings if settings is not None else Settings()
    engine = create_database_engine(active_settings)
    storage = create_storage_client(active_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    application = FastAPI(title="Arcade Studio API", lifespan=lifespan)
    application.state.settings = active_settings
    application.state.engine = engine
    application.state.session_factory = create_session_factory(engine)
    application.state.storage = storage

    @application.get("/api/health")
    def health(request: Request) -> dict[str, str]:
        state = request.app.state
        if not dependencies_ready(state.engine, state.storage, state.settings.minio_bucket):
            raise HTTPException(status_code=503, detail="Service dependencies unavailable")
        return {"status": "ok"}

    application.include_router(auth_router)
    application.include_router(games_router)
    application.include_router(tasks_router)
    application.include_router(publish_router)

    return application


app = create_app()
