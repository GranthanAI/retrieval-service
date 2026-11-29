from fastapi import FastAPI

from app.api.middleware import RequestIDMiddleware
from app.api.routers import health
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.sentry import init_sentry_from_settings
from app.lifespan import lifespan


def create_app() -> FastAPI:
    configure_logging()
    # Every DEPLOYMENT_MODE (api, worker, all) starts through this app, so the API process and the consumer/worker process both get it.
    init_sentry_from_settings(settings)

    app = FastAPI(
        title="Granthan Retrieval Service",
        description="Ingests uploaded documents into Milvus/OpenSearch and serves top-K relevant chunks over gRPC.",
        version="0.1.0",
        debug=settings.ENVIRONMENT == "development",
        lifespan=lifespan,
    )

    app.add_middleware(RequestIDMiddleware)
    app.include_router(health.router)

    return app


app = create_app()
