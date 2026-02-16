"""Abstract base for LLM API providers — mirrors pi-mono's ApiProvider interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncIterator

from occam.llm.types import AssistantMessage, Message, Model, ToolDef
from occam.llm.stream import AssistantEvent


class ApiProvider(ABC):
    """One provider = one API wire format.

    OpenRouter uses the OpenAI chat-completions format and can route to
    Claude, Gemini, Llama, etc. — so a single provider covers many models.
    """

    @abstractmethod
    async def stream(
        self,
        model: Model,
        messages: list[Message],
        tools: list[ToolDef],
        system: str,
        *,
        thinking: bool = False,
    ) -> AsyncIterator[AssistantEvent]:
        """Stream a completion.  Yields events; final event is ``done``."""
        ...

    @abstractmethod
    async def complete(
        self,
        model: Model,
        messages: list[Message],
        tools: list[ToolDef],
        system: str,
        *,
        thinking: bool = False,
    ) -> AssistantMessage:
        """Non-streaming convenience — calls stream() and collects."""
        ...
