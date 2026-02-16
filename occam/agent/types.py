"""Agent-level types — events emitted by the agent loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from occam.llm.types import AssistantMessage, ToolCall, ToolResult


@dataclass
class AgentEvent:
    """Events yielded by ``agent_loop``.

    ``confirm_needed`` pauses execution and waits for the user to approve
    or reject the proposed tool calls.
    """
    type: Literal[
        "thinking",          # reasoning chunk arrived
        "text_delta",        # assistant text chunk
        "confirm_needed",    # tool calls proposed — awaiting approval
        "tool_start",        # about to execute a tool
        "tool_done",         # tool finished
        "done",              # loop complete, final answer ready
        "error",             # unrecoverable error
    ]
    message: AssistantMessage | None = None
    tool_call: ToolCall | None = None
    tool_result: ToolResult | None = None
    plan: str = ""                       # human-readable plan for confirm
    delta: str = ""
    error: str = ""


@dataclass
class Approval:
    """User response to a confirmation request."""
    approved: bool = False
    feedback: str = ""                   # user correction if rejected
