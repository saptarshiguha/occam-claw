"""Async event stream for LLM responses — inspired by pi-mono's EventStream."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, AsyncIterator, Literal

from occam.llm.types import AssistantMessage


# ---------------------------------------------------------------------------
# Stream events (mirrors pi-ai's AssistantMessageEvent)
# ---------------------------------------------------------------------------

@dataclass
class AssistantEvent:
    type: Literal[
        "text_start", "text_delta", "text_end",
        "thinking_start", "thinking_delta", "thinking_end",
        "tool_call_start", "tool_call_delta", "tool_call_end",
        "done", "error",
    ]
    content_index: int = 0
    delta: str = ""
    partial: AssistantMessage | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# EventStream — async queue that implements AsyncIterator
# ---------------------------------------------------------------------------

class EventStream:
    """Queue-backed async iterator for streaming LLM events.

    Usage::

        stream = EventStream()
        # Producer pushes events
        stream.push(AssistantEvent(type="text_delta", delta="Hello"))
        stream.end(final_message)

        # Consumer iterates
        async for event in stream:
            ...
        result = stream.result()
    """

    def __init__(self) -> None:
        self._queue: asyncio.Queue[AssistantEvent | None] = asyncio.Queue()
        self._result: AssistantMessage | None = None
        self._done = False

    def push(self, event: AssistantEvent) -> None:
        self._queue.put_nowait(event)

    def end(self, result: AssistantMessage) -> None:
        self._result = result
        self._done = True
        self._queue.put_nowait(None)  # sentinel

    def result(self) -> AssistantMessage | None:
        return self._result

    def __aiter__(self) -> AsyncIterator[AssistantEvent]:
        return self

    async def __anext__(self) -> AssistantEvent:
        item = await self._queue.get()
        if item is None:
            raise StopAsyncIteration
        return item
