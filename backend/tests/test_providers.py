"""Your own model through MODEL_FACTORY, up to the draft. No key and no network."""

from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.exceptions import AppError
from app.providers import build_chat_model
from app.services.drafting import write_draft


class FakeLlamaIndexLLM:
    async def astream_chat(self, messages):
        async def stream():
            for part in ("Hello ", "there."):
                yield SimpleNamespace(delta=part)

        return stream()


def build_llm() -> FakeLlamaIndexLLM:
    return FakeLlamaIndexLLM()


def settings(factory: str) -> Settings:
    return Settings(_env_file=None, model_provider="custom", model_factory=factory)


async def test_llamaindex_model_writes_a_draft():
    model = build_chat_model(settings("tests.test_providers:build_llm"))

    assert await write_draft(model, "Hi", "", [], timeout=30) == "Hello there."


@pytest.mark.parametrize("factory", ["", "no_such_module:build", "builtins:dict"])
def test_bad_factory_is_named(factory):
    with pytest.raises(AppError) as error:
        build_chat_model(settings(factory))

    assert error.value.code == "MODEL_FACTORY_INVALID"
