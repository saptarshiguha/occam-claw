"""Provider registry — maps provider names to ApiProvider implementations.

Inspired by pi-mono's api-registry.ts.  For now we ship OpenRouter only, but
the registry makes it trivial to add Bedrock, direct Anthropic, etc. later.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from occam.llm.providers.base import ApiProvider

_providers: dict[str, type["ApiProvider"]] = {}


class ProviderRegistry:
    """Singleton-style registry of LLM API providers."""

    @staticmethod
    def register(name: str, cls: type["ApiProvider"]) -> None:
        _providers[name] = cls

    @staticmethod
    def get(name: str) -> type["ApiProvider"]:
        if name not in _providers:
            raise KeyError(
                f"Unknown provider '{name}'. Available: {list(_providers.keys())}"
            )
        return _providers[name]

    @staticmethod
    def available() -> list[str]:
        return list(_providers.keys())
