from fastapi import APIRouter, Depends

from app.routers.dependencies import get_model_builder, get_run_service
from app.schemas.run import CreateRun, Decision, OutboxView, Run
from app.services.runs import ModelBuilder, RunService

router = APIRouter()


@router.post("/runs", status_code=201)
async def create_run(
    body: CreateRun,
    runs: RunService = Depends(get_run_service),
    build_model: ModelBuilder = Depends(get_model_builder),
) -> Run:
    return await runs.create(body.message, build_model)


@router.get("/runs/{run_id}")
async def get_run(run_id: str, runs: RunService = Depends(get_run_service)) -> Run:
    return await runs.get(run_id)


@router.post("/runs/{run_id}/decision")
async def decide(
    run_id: str,
    body: Decision,
    runs: RunService = Depends(get_run_service),
    build_model: ModelBuilder = Depends(get_model_builder),
) -> Run:
    return await runs.decide(run_id, body, build_model)


@router.post("/runs/{run_id}/retry")
async def retry(
    run_id: str,
    runs: RunService = Depends(get_run_service),
    build_model: ModelBuilder = Depends(get_model_builder),
) -> Run:
    return await runs.retry(run_id, build_model)


@router.get("/outbox")
async def outbox(runs: RunService = Depends(get_run_service)) -> OutboxView:
    return OutboxView(items=runs.outbox.items())
