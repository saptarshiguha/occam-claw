"""OpenRouter provider — OpenAI-compatible API that routes to any model.

Supports Claude (with extended thinking), Gemini, GPT, Llama, etc.
Captures reasoning/thinking tokens when the model provides them.
"""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

import aiohttp

from occam.llm.providers.base import ApiProvider
from occam.llm.registry import ProviderRegistry
from occam.llm.stream import AssistantEvent
from occam.llm.types import (
    AssistantMessage,
    ImageContent,
    Message,
    Model,
    TextContent,
    ThinkingContent,
    ToolCall,
    ToolDef,
    ToolResultMessage,
    UserMessage,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(ApiProvider):
    """Talks to OpenRouter's ``/chat/completions`` endpoint with SSE streaming."""

    def __init__(self, api_key: str, base_url: str = BASE_URL) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def stream(
        self,
        model: Model,
        messages: list[Message],
        tools: list[ToolDef],
        system: str,
        *,
        thinking: bool = False,
    ) -> AsyncIterator[AssistantEvent]:
        body = self._build_request(model, messages, tools, system, thinking=thinking)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/saptarshiguha/occam-claw",
        }

        partial = AssistantMessage()

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self.base_url}/chat/completions",
                json=body,
                headers=headers,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    yield AssistantEvent(type="error", error=f"HTTP {resp.status}: {text}")
                    return

                async for line in resp.content:
                    decoded = line.decode("utf-8").strip()
                    if not decoded.startswith("data: "):
                        continue
                    payload = decoded[6:]
                    if payload == "[DONE]":
                        break

                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue

                    async for event in self._process_chunk(chunk, partial):
                        yield event

        yield AssistantEvent(type="done", partial=partial)

    async def complete(
        self,
        model: Model,
        messages: list[Message],
        tools: list[ToolDef],
        system: str,
        *,
        thinking: bool = False,
    ) -> AssistantMessage:
        result = AssistantMessage()
        async for event in self.stream(model, messages, tools, system, thinking=thinking):
            if event.type == "done":
                result = event.partial or result
            elif event.type == "error":
                raise RuntimeError(event.error)
        return result

    # ------------------------------------------------------------------
    # Request building
    # ------------------------------------------------------------------

    def _build_request(
        self,
        model: Model,
        messages: list[Message],
        tools: list[ToolDef],
        system: str,
        *,
        thinking: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model.id,
            "messages": self._convert_messages(system, messages),
            "stream": True,
            "max_tokens": model.max_tokens,
        }

        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]

        # Extended thinking — provider-specific.  OpenRouter passes through
        # to Anthropic for Claude models.
        if thinking and model.reasoning:
            body["include_reasoning"] = True

        return body

    def _convert_messages(
        self, system: str, messages: list[Message]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []

        if system:
            out.append({"role": "system", "content": system})

        for msg in messages:
            if isinstance(msg, UserMessage):
                content: list[dict[str, Any]] = []
                for block in msg.content:
                    if isinstance(block, TextContent):
                        content.append({"type": "text", "text": block.text})
                    elif isinstance(block, ImageContent):
                        content.append({
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{block.media_type};base64,{block.data}"
                            },
                        })
                out.append({"role": "user", "content": content})

            elif isinstance(msg, AssistantMessage):
                # Preserve thinking as text prefix for models that don't
                # natively support thinking blocks in the completions API.
                parts: list[dict[str, Any]] = []
                tool_calls_out: list[dict[str, Any]] = []
                for block in msg.content:
                    if isinstance(block, TextContent):
                        parts.append({"type": "text", "text": block.text})
                    elif isinstance(block, ThinkingContent):
                        # Round-trip thinking for context continuity
                        parts.append({"type": "text", "text": f"<thinking>{block.thinking}</thinking>"})
                    elif isinstance(block, ToolCall):
                        tool_calls_out.append({
                            "id": block.id,
                            "type": "function",
                            "function": {
                                "name": block.name,
                                "arguments": json.dumps(block.arguments),
                            },
                        })
                entry: dict[str, Any] = {"role": "assistant"}
                if parts:
                    entry["content"] = parts
                if tool_calls_out:
                    entry["tool_calls"] = tool_calls_out
                out.append(entry)

            elif isinstance(msg, ToolResultMessage):
                out.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id,
                    "content": msg.content,
                })

        return out

    # ------------------------------------------------------------------
    # SSE chunk processing
    # ------------------------------------------------------------------

    async def _process_chunk(
        self, chunk: dict[str, Any], partial: AssistantMessage
    ) -> AsyncIterator[AssistantEvent]:
        choices = chunk.get("choices", [])
        if not choices:
            return

        delta = choices[0].get("delta", {})

        # --- Reasoning / thinking (OpenRouter returns this for Claude) ---
        reasoning = delta.get("reasoning") or delta.get("reasoning_content")
        if reasoning:
            # Find or create thinking block
            thinking_blocks = [
                b for b in partial.content if isinstance(b, ThinkingContent)
            ]
            if not thinking_blocks:
                block = ThinkingContent(thinking=reasoning)
                partial.content.append(block)
                yield AssistantEvent(
                    type="thinking_start",
                    content_index=len(partial.content) - 1,
                    delta=reasoning,
                    partial=partial,
                )
            else:
                block = thinking_blocks[-1]
                block.thinking += reasoning
                yield AssistantEvent(
                    type="thinking_delta",
                    content_index=partial.content.index(block),
                    delta=reasoning,
                    partial=partial,
                )

        # --- Text content ---
        text = delta.get("content")
        if text:
            text_blocks = [b for b in partial.content if isinstance(b, TextContent)]
            if not text_blocks:
                block = TextContent(text=text)
                partial.content.append(block)
                yield AssistantEvent(
                    type="text_start",
                    content_index=len(partial.content) - 1,
                    delta=text,
                    partial=partial,
                )
            else:
                block = text_blocks[-1]
                block.text += text
                yield AssistantEvent(
                    type="text_delta",
                    content_index=partial.content.index(block),
                    delta=text,
                    partial=partial,
                )

        # --- Tool calls ---
        tool_calls = delta.get("tool_calls", [])
        for tc in tool_calls:
            idx = tc.get("index", 0)
            # Find existing or create new
            existing = [b for b in partial.content if isinstance(b, ToolCall)]
            while len(existing) <= idx:
                new_tc = ToolCall()
                partial.content.append(new_tc)
                existing.append(new_tc)

            tool_block = existing[idx]

            if tc_id := tc.get("id"):
                tool_block.id = tc_id
            if func := tc.get("function"):
                if name := func.get("name"):
                    tool_block.name = name
                if args := func.get("arguments"):
                    # Arguments arrive as string chunks
                    if not tool_block.arguments:
                        tool_block._raw_args = args  # type: ignore[attr-defined]
                    else:
                        tool_block._raw_args += args  # type: ignore[attr-defined]

                    try:
                        tool_block.arguments = json.loads(
                            getattr(tool_block, "_raw_args", args)
                        )
                    except json.JSONDecodeError:
                        pass  # partial JSON, will complete on next chunk

            yield AssistantEvent(
                type="tool_call_delta",
                content_index=partial.content.index(tool_block),
                partial=partial,
            )


# Auto-register
ProviderRegistry.register("openrouter", OpenRouterProvider)
