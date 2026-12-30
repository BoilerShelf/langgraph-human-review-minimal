"""The graph: draft, stop for a person, then send, draft again or close."""

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from app.schemas.run import OutboxItem
from app.services.drafting import write_draft
from app.services.outbox import Outbox


class State(TypedDict, total=False):
    message: str
    draft: str
    revision: int
    feedback: list[str]
    final: str
    status: Literal["sent", "closed"]


@dataclass
class Context:
    """What a call may need that is not part of the run. `model` is None when nothing drafts."""

    model: BaseChatModel | None = None


def build_graph(outbox: Outbox, max_revisions: int, timeout: float) -> CompiledStateGraph:
    async def draft(state: State, runtime: Runtime[Context]) -> dict[str, Any]:
        text = await write_draft(
            runtime.context.model,
            state["message"],
            state.get("draft", ""),
            state.get("feedback", []),
            timeout,
        )
        return {"draft": text, "revision": state.get("revision", 0) + 1}

    async def review(state: State) -> Command[Literal["send", "draft", "close"]]:
        # This node runs again from its first line on every resume, so nothing that changes
        # anything may come before interrupt(). Never put it in a try block: it raises to stop.
        decision = interrupt({"draft": state["draft"], "revision": state["revision"]})
        match decision["action"]:
            case "approve":
                return Command(goto="send", update={"final": state["draft"]})
            case "edit":
                return Command(goto="send", update={"final": decision["text"]})
            case "discard":
                return Command(goto="close")
        notes = [*state.get("feedback", []), decision["feedback"]]
        goto = "close" if state["revision"] >= max_revisions else "draft"
        return Command(goto=goto, update={"feedback": notes})

    async def send(state: State, config: RunnableConfig) -> dict[str, Any]:
        outbox.send(
            OutboxItem(
                run_id=config["configurable"]["thread_id"],
                revision=state["revision"],
                text=state["final"],
                edited=state["final"] != state["draft"],
            )
        )
        return {"status": "sent"}

    async def close(state: State) -> dict[str, Any]:
        return {"status": "closed"}

    graph = StateGraph(State, context_schema=Context)
    graph.add_node("draft", draft)
    graph.add_node("review", review)
    graph.add_node("send", send)
    graph.add_node("close", close)
    graph.add_edge(START, "draft")
    graph.add_edge("draft", "review")
    graph.add_edge("send", END)
    graph.add_edge("close", END)
    return graph.compile(checkpointer=InMemorySaver())
