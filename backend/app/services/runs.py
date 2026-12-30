"""The checks around the graph. LangGraph does not make these itself.

Resuming an unknown id starts a new run and calls the model, resuming a finished run does
nothing, and five approvals at once send five times. So every change takes the run's lock,
reads the state, checks it, and only then continues the graph.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.types import Command, StateSnapshot

from app.core.config import Settings
from app.core.exceptions import AppError
from app.schemas.run import Approve, Decision, Edit, Reject, Run, RunStatus
from app.services.graph import Context, build_graph
from app.services.outbox import Outbox

logger = logging.getLogger(__name__)

ModelBuilder = Callable[[], BaseChatModel]

# A gap that nobody filled in: [order number], {name}, <Your Name>.
PLACEHOLDER = re.compile(r"\[[^\[\]\n]*\]|\{[^{}\n]*\}|<[A-Za-z][A-Za-z _'-]*>")


def _config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


class RunService:
    def __init__(self, settings: Settings) -> None:
        self.outbox = Outbox()
        self._max_revisions = settings.max_revisions
        self._graph = build_graph(
            self.outbox, settings.max_revisions, settings.model_timeout_seconds
        )
        # One lock for each run that exists. It works in one process only.
        self._locks: dict[str, asyncio.Lock] = {}

    async def create(self, message: str, build_model: ModelBuilder) -> Run:
        model = build_model()  # before the run exists, so that a setup problem creates nothing
        run_id = uuid.uuid4().hex
        lock = self._locks[run_id] = asyncio.Lock()
        async with lock:
            await self._continue(run_id, {"message": message}, model)
        return await self.get(run_id)

    async def get(self, run_id: str) -> Run:
        lock = self._lock(run_id)
        state = await self._state(run_id)
        return self._view(run_id, state, busy=lock.locked())

    async def decide(self, run_id: str, decision: Decision, build_model: ModelBuilder) -> Run:
        async with self._lock(run_id):
            state = await self._state(run_id)
            if state.next != ("review",):
                raise AppError("RUN_NOT_WAITING", "This run is not waiting for a decision.", 409)
            values = state.values
            if decision.revision != values["revision"]:
                raise AppError(
                    "REVISION_MISMATCH",
                    "There is a newer draft. Read it before you decide.",
                    409,
                    {"revision": values["revision"]},
                )
            if isinstance(decision, Approve):
                self._check_complete(values["draft"])
            if isinstance(decision, Edit):
                self._check_complete(decision.text)
            redraft = isinstance(decision, Reject) and values["revision"] < self._max_revisions
            model = build_model() if redraft else None
            await self._continue(run_id, Command(resume=decision.model_dump()), model)
        return await self.get(run_id)

    async def retry(self, run_id: str, build_model: ModelBuilder) -> Run:
        async with self._lock(run_id):
            state = await self._state(run_id)
            if state.next in ((), ("review",)):
                raise AppError("RUN_NOT_WAITING", "This run did not fail.", 409)
            model = build_model() if state.next == ("draft",) else None
            await self._continue(run_id, None, model)  # None: go on from where it stopped
        return await self.get(run_id)

    def _lock(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            raise AppError(
                "RUN_NOT_FOUND",
                "There is no run with this id. Runs are cleared on restart.",
                404,
            )
        return lock

    async def _state(self, run_id: str) -> StateSnapshot:
        return await self._graph.aget_state(_config(run_id))

    async def _continue(self, run_id: str, step: Any, model: BaseChatModel | None) -> None:
        try:
            await self._graph.ainvoke(step, _config(run_id), context=Context(model))
        except Exception as error:
            # The class and status only: a provider's own message can quote the request.
            logger.warning(
                "run %s stopped: %s status=%s",
                run_id,
                type(error).__name__,
                getattr(error, "status_code", getattr(error, "code", None)),
            )
            raise AppError(
                "MODEL_ERROR",
                "The run stopped on a failure. Retry the run.",
                502,
                {"run_id": run_id},
            ) from error

    def _check_complete(self, text: str) -> None:
        found = PLACEHOLDER.findall(text)
        if found:
            raise AppError(
                "UNFILLED_PLACEHOLDER",
                "The text still has gaps. Edit it, or reject it and give the facts.",
                409,
                {"placeholders": found},
            )

    def _view(self, run_id: str, state: StateSnapshot, busy: bool) -> Run:
        values = state.values
        status: RunStatus
        if not state.next:
            status = values.get("status", "draft_failed" if not busy else "drafting")
        elif state.next == ("review",):
            status = "waiting_for_review"
        elif state.next == ("draft",):
            status = "drafting" if busy else "draft_failed"
        else:
            status = "finishing"
        revision = values.get("revision", 0)
        done = status in ("sent", "closed")
        return Run(
            run_id=run_id,
            status=status,
            message=values.get("message", ""),
            revision=revision,
            redrafts_left=0 if done else max(self._max_revisions - max(revision, 1), 0),
            draft=values.get("draft"),
            feedback=values.get("feedback", []),
            final=values.get("final"),
        )
