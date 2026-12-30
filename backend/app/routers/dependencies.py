from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.providers import build_chat_model
from app.services.runs import ModelBuilder, RunService


def get_model_builder(settings: Settings = Depends(get_settings)) -> ModelBuilder:
    """Gives the route a way to build the model, and lets tests swap it.

    The model is built only after the request has been checked, so a blank message gets 422
    and an unknown run gets 404 even when no key is set.
    """
    return lambda: build_chat_model(settings)


def get_run_service(request: Request) -> RunService:
    return request.app.state.runs
