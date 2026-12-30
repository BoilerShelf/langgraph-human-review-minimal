import os

import httpx
import pytest

from app.core.config import Settings, get_settings
from app.routers.dependencies import get_model_builder
from main import create_app
from tests.fakes import FakeModel

# No test may use a key from the machine or from backend/.env.
for name in (
    "MODEL_PROVIDER",
    "MODEL_NAME",
    "MODEL_API_KEY",
    "MODEL_FACTORY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
):
    os.environ.pop(name, None)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture
def model() -> FakeModel:
    return FakeModel(script=[], seen=[])


@pytest.fixture
def app(settings, model):
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_model_builder] = lambda: lambda: model
    return app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        yield client
