"""Plugin framework — self-describing tool groups.

Each plugin declares its name, description, and tools.  The agent's system
prompt includes all plugin descriptions so the LLM can route requests to
the right tools automatically.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from occam.llm.types import ToolDef, ToolResult


class Plugin(ABC):
    """Base class for all plugins.

    A plugin is a self-contained group of related tools (e.g. "calendar",
    "email", "search").  The LLM uses the plugin's ``description`` to
    decide which tools to call — no explicit routing logic needed.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier, e.g. ``'calendar'``."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """What this plugin does — included in the LLM system prompt."""
        ...

    @abstractmethod
    def tools(self) -> list[ToolDef]:
        """Return JSON-schema tool definitions for the LLM."""
        ...

    @abstractmethod
    async def execute(self, tool_name: str, params: dict) -> ToolResult:
        """Execute a named tool with the given parameters."""
        ...


class PluginRegistry:
    """Collects enabled plugins and builds system prompt sections."""

    def __init__(self) -> None:
        self._plugins: dict[str, Plugin] = {}

    def register(self, plugin: Plugin) -> None:
        self._plugins[plugin.name] = plugin

    def get(self, name: str) -> Plugin | None:
        return self._plugins.get(name)

    @property
    def all(self) -> list[Plugin]:
        return list(self._plugins.values())

    def system_prompt_section(self) -> str:
        """Build the plugin catalogue for the system prompt."""
        if not self._plugins:
            return ""
        lines = ["You have access to the following capabilities:\n"]
        for p in self._plugins.values():
            tool_names = ", ".join(t.name for t in p.tools())
            lines.append(f"- **{p.name}**: {p.description} (tools: {tool_names})")
        return "\n".join(lines)
