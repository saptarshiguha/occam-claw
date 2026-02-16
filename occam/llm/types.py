"""Core LLM types — mirrors pi-mono's pi-ai type system with reasoning support."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


# ---------------------------------------------------------------------------
# Content blocks
# ---------------------------------------------------------------------------

@dataclass
class TextContent:
    type: Literal["text"] = "text"
    text: str = ""


@dataclass
class ThinkingContent:
    """Reasoning / extended-thinking block (Claude, o-series, etc.).

    ``thinking_signature`` is required by Anthropic for round-tripping
    thinking blocks back to the API.  Other providers may leave it empty.
    """
    type: Literal["thinking"] = "thinking"
    thinking: str = ""
    thinking_signature: str | None = None


@dataclass
class ImageContent:
    type: Literal["image"] = "image"
    media_type: str = "image/png"          # MIME
    data: str = ""                          # base64-encoded


@dataclass
class ToolCall:
    """A tool invocation requested by the assistant."""
    type: Literal["tool_use"] = "tool_use"
    id: str = ""
    name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

@dataclass
class UserMessage:
    role: Literal["user"] = "user"
    content: list[TextContent | ImageContent] = field(default_factory=list)


@dataclass
class AssistantMessage:
    """May contain text, thinking, and tool-call blocks — all preserved."""
    role: Literal["assistant"] = "assistant"
    content: list[TextContent | ThinkingContent | ToolCall] = field(default_factory=list)

    # Convenience helpers ------------------------------------------------

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.content if isinstance(b, TextContent))

    @property
    def thinking(self) -> str:
        return "".join(b.thinking for b in self.content if isinstance(b, ThinkingContent))

    @property
    def tool_calls(self) -> list[ToolCall]:
        return [b for b in self.content if isinstance(b, ToolCall)]


@dataclass
class ToolResultMessage:
    role: Literal["tool_result"] = "tool_result"
    tool_call_id: str = ""
    content: str = ""                       # JSON-encoded result
    is_error: bool = False


Message = UserMessage | AssistantMessage | ToolResultMessage


# ---------------------------------------------------------------------------
# Tool definitions (JSON-schema based, sent to the LLM)
# ---------------------------------------------------------------------------

@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)   # JSON Schema


# ---------------------------------------------------------------------------
# Tool execution result (returned by plugins)
# ---------------------------------------------------------------------------

@dataclass
class ToolResult:
    content: str                            # Textual result for the LLM
    details: dict[str, Any] | None = None   # Structured data for UI/logs
    is_error: bool = False


# ---------------------------------------------------------------------------
# Model descriptor
# ---------------------------------------------------------------------------

@dataclass
class Model:
    """Describes a model available via a provider.

    ``id`` is the provider-specific identifier, e.g.
    ``anthropic/claude-sonnet-4`` for OpenRouter.
    """
    id: str
    name: str
    provider: str = "openrouter"
    reasoning: bool = False
    vision: bool = True
    context_window: int = 200_000
    max_tokens: int = 8_192


# ---------------------------------------------------------------------------
# Pre-defined model catalogue (OpenRouter IDs)
# ---------------------------------------------------------------------------

MODELS: dict[str, Model] = {
    "claude-sonnet": Model(
        id="anthropic/claude-sonnet-4",
        name="Claude Sonnet 4",
        reasoning=True,
    ),
    "claude-opus": Model(
        id="anthropic/claude-opus-4",
        name="Claude Opus 4",
        reasoning=True,
        max_tokens=32_000,
    ),
    "gemini-pro": Model(
        id="google/gemini-2.5-pro",
        name="Gemini 2.5 Pro",
        reasoning=True,
        context_window=1_000_000,
    ),
    "gemini-flash": Model(
        id="google/gemini-2.5-flash",
        name="Gemini 2.5 Flash",
        reasoning=True,
        context_window=1_000_000,
    ),
}
