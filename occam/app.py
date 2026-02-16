"""Application entry point — wires channels, plugins, LLM, and the agent loop.

Usage:
    python -m occam.app              # or: occam-agent (via pyproject.toml script)
    python -m occam.app --config config.toml
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
import os
import sys
from pathlib import Path
from typing import Any

if sys.version_info < (3, 11):
    import tomli as tomllib
else:
    import tomllib

from occam.agent.context import Context
from occam.agent.loop import AgentLoopConfig, agent_loop
from occam.agent.types import AgentEvent
from occam.channels import InboundMessage
from occam.llm.types import ImageContent, Model, TextContent, UserMessage, MODELS
from occam.llm.providers import OpenRouterProvider
from occam.plugins import Plugin, PluginRegistry
from occam.store import ConversationStore

logger = logging.getLogger(__name__)


def load_config(path: str = "config.toml") -> dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def build_system_prompt(plugin_registry: PluginRegistry, extra: str = "") -> str:
    parts = [
        "You are a personal AI assistant. Be concise and helpful.",
        "When you need to take actions, you MUST use the tools provided.",
        "Always confirm what you understood and what you plan to do before acting.",
    ]
    plugin_section = plugin_registry.system_prompt_section()
    if plugin_section:
        parts.append(plugin_section)
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


def create_plugins(config: dict[str, Any]) -> PluginRegistry:
    registry = PluginRegistry()

    plugins_cfg = config.get("plugins", {})

    if plugins_cfg.get("calendar", {}).get("enabled", False):
        from occam.plugins.calendar import CalendarPlugin
        cal_cfg = plugins_cfg["calendar"]
        registry.register(CalendarPlugin(
            default_calendar=cal_cfg.get("default_calendar", "Home"),
            default_reminder_list=cal_cfg.get("default_reminder_list", "Reminders"),
        ))

    if plugins_cfg.get("email", {}).get("enabled", False):
        from occam.plugins.email_plugin import EmailPlugin
        email_cfg = plugins_cfg["email"]
        registry.register(EmailPlugin(
            accounts=email_cfg.get("accounts", {}),
        ))

    if plugins_cfg.get("search", {}).get("enabled", False):
        from occam.plugins.search import SearchPlugin
        registry.register(SearchPlugin())

    return registry


def create_channels(config: dict[str, Any]) -> list:
    channels = []
    ch_cfg = config.get("channels", {})

    if ch_cfg.get("cli", {}).get("enabled", True):
        from occam.channels.cli import CLIChannel
        channels.append(CLIChannel())

    signal_ch = None
    if ch_cfg.get("signal", {}).get("enabled", False):
        from occam.channels.signal import SignalChannel
        sig_cfg = ch_cfg["signal"]
        signal_ch = SignalChannel(
            number=sig_cfg["number"],
            api_url=sig_cfg.get("api_url", "http://localhost:8080"),
            allowed_senders=sig_cfg.get("allowed_senders", []),
        )
        channels.append(signal_ch)

    if ch_cfg.get("email", {}).get("enabled", False):
        from occam.channels.email import EmailChannel
        em_cfg = ch_cfg["email"]
        channels.append(EmailChannel(
            imap_host=em_cfg["imap_host"],
            user=em_cfg["user"],
            password_env=em_cfg.get("password_env", "OCCAM_EMAIL_PASSWORD"),
            allowed_senders=em_cfg.get("allowed_senders", []),
            imap_port=em_cfg.get("imap_port", 993),
            poll_interval=em_cfg.get("poll_interval", 60),
            reply_channel=signal_ch,
        ))

    if ch_cfg.get("imessage", {}).get("enabled", False):
        from occam.channels.imessage import IMessageChannel
        im_cfg = ch_cfg["imessage"]
        channels.append(IMessageChannel(
            allowed_senders=im_cfg.get("allowed_senders", []),
            poll_interval=im_cfg.get("poll_interval", 5),
        ))

    return channels


async def handle_message(
    msg: InboundMessage,
    provider: OpenRouterProvider,
    model: Model,
    plugin_registry: PluginRegistry,
    store: ConversationStore,
    system_prompt: str,
    require_confirmation: bool,
) -> None:
    """Process a single inbound message through the agent loop."""

    # Load conversation history
    context = store.load(msg.thread_id)

    # Build user message (with optional image attachments)
    content: list[TextContent | ImageContent] = [TextContent(text=msg.text)]
    for att in msg.attachments:
        if att.media_type.startswith("image/"):
            content.append(ImageContent(
                media_type=att.media_type,
                data=base64.b64encode(att.data).decode(),
            ))

    user_msg = UserMessage(content=content)
    context.append(user_msg)

    # Configure the agent loop
    loop_config = AgentLoopConfig(
        provider=provider,
        model=model,
        system_prompt=system_prompt,
        plugins=plugin_registry.all,
        require_confirmation=require_confirmation,
        get_confirmation=msg.get_confirmation,
        send_update=msg.reply,
    )

    # Run the loop and handle events
    final_text = ""
    async for event in agent_loop(context, loop_config):
        match event.type:
            case "thinking":
                logger.debug("Thinking: %s", event.delta[:80])
            case "text_delta":
                pass  # streaming — could forward to UI
            case "confirm_needed":
                pass  # confirmation sent via send_update in the loop
            case "tool_start":
                logger.info("Executing tool: %s", event.tool_call.name if event.tool_call else "?")
            case "tool_done":
                logger.info("Tool done: %s", event.tool_call.name if event.tool_call else "?")
            case "done":
                if event.message:
                    final_text = event.message.text
            case "error":
                final_text = f"Sorry, something went wrong: {event.error}"

    if final_text:
        await msg.reply(final_text)

    # Persist the full conversation (including tool calls, reasoning, etc.)
    store.append(msg.thread_id, user_msg)
    for m in context.messages:
        if m is not user_msg:
            pass  # Already appended during the loop
    # Append only the final assistant message for a clean history
    if context.messages and hasattr(context.messages[-1], "role"):
        last = context.messages[-1]
        if getattr(last, "role", None) == "assistant":
            store.append(msg.thread_id, last)


async def main(config_path: str = "config.toml") -> None:
    config = load_config(config_path)

    # LLM provider
    llm_cfg = config.get("llm", {})
    api_key = os.environ.get(llm_cfg.get("api_key_env", "OPENROUTER_API_KEY"), "")
    if not api_key:
        logger.error("Set %s environment variable", llm_cfg.get("api_key_env", "OPENROUTER_API_KEY"))
        sys.exit(1)

    provider = OpenRouterProvider(
        api_key=api_key,
        base_url=llm_cfg.get("base_url", "https://openrouter.ai/api/v1"),
    )

    # Model
    model_name = llm_cfg.get("model", "claude-sonnet")
    model = MODELS.get(model_name)
    if model is None:
        # Allow raw OpenRouter model IDs
        model = Model(id=model_name, name=model_name)

    # Plugins
    plugin_registry = create_plugins(config)
    logger.info("Plugins: %s", [p.name for p in plugin_registry.all])

    # Store
    store_cfg = config.get("store", {})
    store = ConversationStore(data_dir=store_cfg.get("data_dir", "data/conversations"))

    # System prompt
    agent_cfg = config.get("agent", {})
    system_prompt = build_system_prompt(
        plugin_registry,
        extra=agent_cfg.get("system_prompt", ""),
    )
    require_confirmation = agent_cfg.get("confirmation", True)

    # Channels
    channels = create_channels(config)
    if not channels:
        logger.error("No channels enabled")
        sys.exit(1)

    logger.info("Starting channels: %s", [type(c).__name__ for c in channels])

    async def handler(msg: InboundMessage) -> None:
        try:
            await handle_message(
                msg, provider, model, plugin_registry, store,
                system_prompt, require_confirmation,
            )
        except Exception:
            logger.exception("Error handling message from %s", msg.sender)
            try:
                await msg.reply("Sorry, I encountered an error processing your request.")
            except Exception:
                pass

    # Launch all channels concurrently
    tasks = [asyncio.create_task(ch.listen(handler)) for ch in channels]
    await asyncio.gather(*tasks)


def cli() -> None:
    """CLI entry point."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    parser = argparse.ArgumentParser(description="occam-agent")
    parser.add_argument("--config", default="config.toml", help="Config file path")
    args = parser.parse_args()

    asyncio.run(main(args.config))


if __name__ == "__main__":
    cli()
