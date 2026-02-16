"""Web search plugin — DuckDuckGo search."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from occam.llm.types import ToolDef, ToolResult
from occam.plugins import Plugin

logger = logging.getLogger(__name__)


class SearchPlugin(Plugin):
    name = "search"
    description = "Search the web and get the current date/time."

    def tools(self) -> list[ToolDef]:
        return [
            ToolDef(
                name="web_search",
                description="Search the web using DuckDuckGo.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query."},
                        "max_results": {
                            "type": "integer",
                            "description": "Max results (default 5).",
                        },
                    },
                    "required": ["query"],
                },
            ),
            ToolDef(
                name="get_current_datetime",
                description="Get the current date and time.",
                parameters={
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            ),
        ]

    async def execute(self, tool_name: str, params: dict) -> ToolResult:
        match tool_name:
            case "web_search":
                return await self._web_search(params)
            case "get_current_datetime":
                return self._get_datetime()
            case _:
                return ToolResult(content=f"Unknown tool: {tool_name}", is_error=True)

    async def _web_search(self, params: dict) -> ToolResult:
        try:
            from ddgs import DDGS

            query = params["query"]
            max_results = params.get("max_results", 5)
            results = DDGS().text(query, max_results=max_results)
            return ToolResult(content=json.dumps(results, indent=2))
        except ImportError:
            return ToolResult(content="ddgs package not installed", is_error=True)
        except Exception as exc:
            return ToolResult(content=f"Search failed: {exc}", is_error=True)

    def _get_datetime(self) -> ToolResult:
        now = datetime.now().astimezone()
        return ToolResult(content=now.strftime("%A, %B %d, %Y at %I:%M %p %Z"))
