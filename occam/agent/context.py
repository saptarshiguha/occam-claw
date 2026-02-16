"""Conversation context — message history with serialisation."""

from __future__ import annotations

import json
from typing import Any

from occam.llm.types import (
    AssistantMessage,
    Message,
    TextContent,
    ThinkingContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)


class Context:
    """Manages the ordered list of messages for a conversation thread.

    Handles conversion between the rich ``Message`` types and the
    JSON-serialisable dicts used for persistence.
    """

    def __init__(self, messages: list[Message] | None = None, max_messages: int = 50) -> None:
        self.messages: list[Message] = messages or []
        self.max_messages = max_messages

    def append(self, msg: Message) -> None:
        self.messages.append(msg)
        # Keep a rolling window so we don't blow context
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages:]

    def to_llm_messages(self) -> list[Message]:
        """Return a copy suitable for sending to the LLM."""
        return list(self.messages)

    # ------------------------------------------------------------------
    # Serialisation (for store persistence)
    # ------------------------------------------------------------------

    def serialize_message(self, msg: Message) -> dict[str, Any]:
        if isinstance(msg, UserMessage):
            return {
                "role": "user",
                "content": [
                    {"type": b.type, "text": b.text}
                    if isinstance(b, TextContent)
                    else {"type": "image", "media_type": b.media_type}
                    for b in msg.content
                ],
            }
        elif isinstance(msg, AssistantMessage):
            content = []
            for b in msg.content:
                if isinstance(b, TextContent):
                    content.append({"type": "text", "text": b.text})
                elif isinstance(b, ThinkingContent):
                    content.append({
                        "type": "thinking",
                        "thinking": b.thinking,
                        "thinking_signature": b.thinking_signature,
                    })
                elif isinstance(b, ToolCall):
                    content.append({
                        "type": "tool_use",
                        "id": b.id,
                        "name": b.name,
                        "arguments": b.arguments,
                    })
            return {"role": "assistant", "content": content}
        elif isinstance(msg, ToolResultMessage):
            return {
                "role": "tool_result",
                "tool_call_id": msg.tool_call_id,
                "content": msg.content,
                "is_error": msg.is_error,
            }
        return {}

    @staticmethod
    def deserialize_message(data: dict[str, Any]) -> Message | None:
        role = data.get("role")
        if role == "user":
            blocks = []
            for b in data.get("content", []):
                if b.get("type") == "text":
                    blocks.append(TextContent(text=b["text"]))
            return UserMessage(content=blocks)
        elif role == "assistant":
            blocks: list[TextContent | ThinkingContent | ToolCall] = []
            for b in data.get("content", []):
                if b.get("type") == "text":
                    blocks.append(TextContent(text=b["text"]))
                elif b.get("type") == "thinking":
                    blocks.append(ThinkingContent(
                        thinking=b.get("thinking", ""),
                        thinking_signature=b.get("thinking_signature"),
                    ))
                elif b.get("type") == "tool_use":
                    blocks.append(ToolCall(
                        id=b.get("id", ""),
                        name=b.get("name", ""),
                        arguments=b.get("arguments", {}),
                    ))
            return AssistantMessage(content=blocks)
        elif role == "tool_result":
            return ToolResultMessage(
                tool_call_id=data.get("tool_call_id", ""),
                content=data.get("content", ""),
                is_error=data.get("is_error", False),
            )
        return None
