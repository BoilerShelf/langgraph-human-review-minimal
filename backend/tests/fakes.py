"""A fake chat model. It lives in tests only."""

import asyncio
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class FakeModel(BaseChatModel):
    """Gives the scripted replies in turn, then "draft N". An exception in the script is raised."""

    script: list[Any] = []
    seen: list[str] = []
    delay: float = 0

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        raise NotImplementedError

    async def _agenerate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any):
        self.seen.append(messages[-1].text)
        await asyncio.sleep(self.delay)
        reply = self.script.pop(0) if self.script else f"draft {len(self.seen)}"
        if isinstance(reply, Exception):
            raise reply
        if not isinstance(reply, AIMessage):
            reply = AIMessage(content=reply)
        return ChatResult(generations=[ChatGeneration(message=reply)])
