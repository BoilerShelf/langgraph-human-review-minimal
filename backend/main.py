import logging

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.routers import runs
from app.services.runs import RunService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# The Google library quotes the provider's own error text when it retries. Our rule is to log only
# the error class and status code.
logging.getLogger("google_genai").setLevel(logging.ERROR)


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="langgraph-human-review-minimal")
    app.state.runs = RunService(settings or get_settings())
    register_exception_handlers(app)
    app.include_router(runs.router, prefix="/api/v1")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
