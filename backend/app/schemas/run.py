"""Request and response bodies."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Feedback = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]

RunStatus = Literal["drafting", "draft_failed", "waiting_for_review", "finishing", "sent", "closed"]


class Request(BaseModel):
    # A misspelled field is an error, not something to drop in silence.
    model_config = ConfigDict(extra="forbid")


class CreateRun(Request):
    message: Message


class Reviewed(Request):
    revision: int = Field(ge=1, description="The draft the person was looking at.")


class Approve(Reviewed):
    action: Literal["approve"]


class Edit(Reviewed):
    action: Literal["edit"]
    text: Message


class Reject(Reviewed):
    action: Literal["reject"]
    feedback: Feedback


class Discard(Reviewed):
    action: Literal["discard"]


Decision = Annotated[Approve | Edit | Reject | Discard, Field(discriminator="action")]


class Run(BaseModel):
    run_id: str
    status: RunStatus
    message: str
    revision: int
    redrafts_left: int
    draft: str | None
    feedback: list[str]
    final: str | None


class OutboxItem(BaseModel):
    run_id: str
    revision: int
    text: str
    edited: bool


class OutboxView(BaseModel):
    items: list[OutboxItem]
    note: str = "Kept in memory. Cleared on restart."
