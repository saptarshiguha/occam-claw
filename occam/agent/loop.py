"""Agent loop — the core run-loop with confirmation.

Inspired by pi-mono's ``agent-loop.ts``.  Key difference: we always pause
and ask the user for approval before executing tool calls.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, AsyncIterator, Awaitable, Callable

from occam.llm.types import (
    AssistantMessage,
    TextContent,
    ToolCall,
    ToolDef,
    ToolResultMessage,
    UserMessage,
)
from occam.llm.stream import AssistantEvent
from occam.agent.context import Context
from occam.agent.types import AgentEvent, Approval

if TYPE_CHECKING:
    from occam.llm.providers.base import ApiProvider
    from occam.llm.types import Model
    from occam.plugins import Plugin


logger = logging.getLogger(__name__)

MAX_TURNS = 10  # safety limit on tool-call loops


@dataclass
class AgentLoopConfig:
    provider: "ApiProvider"
    model: "Model"
    system_prompt: str
    plugins: list["Plugin"] = field(default_factory=list)
    require_confirmation: bool = True
    thinking: bool = True

    # Callbacks — wired by the app layer to the originating channel
    get_confirmation: Callable[[], Awaitable[Approval]] | None = None
    send_update: Callable[[str], Awaitable[None]] | None = None

    def all_tool_defs(self) -> list[ToolDef]:
        """Collect tool definitions from all plugins."""
        defs: list[ToolDef] = []
        for plugin in self.plugins:
            defs.extend(plugin.tools())
        return defs

    def plugin_for_tool(self, tool_name: str) -> "Plugin | None":
        """Find the plugin that owns a given tool."""
        for plugin in self.plugins:
            if any(t.name == tool_name for t in plugin.tools()):
                return plugin
        return None


def _format_plan(tool_calls: list[ToolCall]) -> str:
    """Build a human-readable summary of what the agent wants to do."""
    lines = ["I'd like to do the following:\n"]
    for i, tc in enumerate(tool_calls, 1):
        args = json.dumps(tc.arguments, indent=2, default=str)
        lines.append(f"{i}. **{tc.name}**\n```\n{args}\n```")
    lines.append("\nReply *yes* to confirm, or tell me what to change.")
    return "\n".join(lines)


async def agent_loop(
    context: Context,
    config: AgentLoopConfig,
) -> AsyncIterator[AgentEvent]:
    """Run the agent loop.

    Yields ``AgentEvent`` objects so the caller can stream updates to the
    user.  The loop pauses at ``confirm_needed`` events and waits for the
    ``config.get_confirmation`` callback to return.
    """
    for _turn in range(MAX_TURNS):
        # --- 1. Call the LLM -----------------------------------------------
        assistant_msg = AssistantMessage()
        async for event in config.provider.stream(
            model=config.model,
            messages=context.to_llm_messages(),
            tools=config.all_tool_defs(),
            system=config.system_prompt,
            thinking=config.thinking and config.model.reasoning,
        ):
            # Forward streaming events for real-time UI
            if event.type == "thinking_delta":
                yield AgentEvent(type="thinking", delta=event.delta)
            elif event.type == "text_delta":
                yield AgentEvent(type="text_delta", delta=event.delta)
            elif event.type == "done":
                assistant_msg = event.partial or assistant_msg

        context.append(assistant_msg)

        # --- 2. No tool calls → we're done --------------------------------
        if not assistant_msg.tool_calls:
            yield AgentEvent(type="done", message=assistant_msg)
            return

        # --- 3. Confirmation gate ------------------------------------------
        if config.require_confirmation and config.get_confirmation:
            plan = _format_plan(assistant_msg.tool_calls)

            # Notify the user what we want to do
            if config.send_update:
                await config.send_update(plan)

            yield AgentEvent(type="confirm_needed", plan=plan)

            approval = await config.get_confirmation()

            if not approval.approved:
                # User rejected — inject feedback and loop again
                context.append(UserMessage(content=[
                    TextContent(text=approval.feedback or "Please try a different approach.")
                ]))
                continue

        # --- 4. Execute approved tool calls --------------------------------
        for tc in assistant_msg.tool_calls:
            plugin = config.plugin_for_tool(tc.name)
            if plugin is None:
                result_msg = ToolResultMessage(
                    tool_call_id=tc.id,
                    content=f"Unknown tool: {tc.name}",
                    is_error=True,
                )
            else:
                yield AgentEvent(type="tool_start", tool_call=tc)
                try:
                    result = await plugin.execute(tc.name, tc.arguments)
                    result_msg = ToolResultMessage(
                        tool_call_id=tc.id,
                        content=result.content,
                        is_error=result.is_error,
                    )
                    yield AgentEvent(type="tool_done", tool_call=tc, tool_result=result)
                except Exception as exc:
                    logger.exception("Tool %s failed", tc.name)
                    result_msg = ToolResultMessage(
                        tool_call_id=tc.id,
                        content=f"Error: {exc}",
                        is_error=True,
                    )

            context.append(result_msg)

        # Loop back — LLM sees tool results and decides what to do next

    # Exhausted turns
    yield AgentEvent(type="error", error="Reached maximum number of tool-call turns.")
