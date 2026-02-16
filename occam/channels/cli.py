"""CLI channel — interactive REPL for local development and testing."""

from __future__ import annotations

import asyncio
import sys
from typing import Awaitable, Callable

from occam.agent.types import Approval
from occam.channels import Attachment, Channel, InboundMessage


class CLIChannel(Channel):
    """Reads from stdin, writes to stdout.  Confirmation is a simple y/n prompt."""

    def __init__(self) -> None:
        super().__init__(allowed_senders=["local"])

    async def listen(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        loop = asyncio.get_event_loop()

        if sys.stdin.isatty():
            await self._interactive(handler, loop)
        else:
            await self._pipe(handler)

    async def _interactive(
        self,
        handler: Callable[[InboundMessage], Awaitable[None]],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        print("occam-agent CLI  (type 'quit' to exit)\n")
        confirmation_future: asyncio.Future[Approval] | None = None

        while True:
            try:
                text = await loop.run_in_executor(None, lambda: input("you> "))
            except (EOFError, KeyboardInterrupt):
                break

            text = text.strip()
            if not text:
                continue
            if text.lower() in ("quit", "exit"):
                break

            # If we're waiting for confirmation, resolve it
            if confirmation_future is not None and not confirmation_future.done():
                approved = text.lower() in ("yes", "y", "ok", "confirm")
                confirmation_future.set_result(
                    Approval(approved=approved, feedback="" if approved else text)
                )
                confirmation_future = None
                continue

            # Build confirmation callback
            async def get_confirmation() -> Approval:
                nonlocal confirmation_future
                confirmation_future = loop.create_future()
                return await confirmation_future

            msg = InboundMessage(
                channel="cli",
                sender="local",
                text=text,
                thread_id="cli:local",
                reply=self._reply,
                get_confirmation=get_confirmation,
            )
            await handler(msg)

    async def _pipe(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        for line in sys.stdin:
            text = line.strip()
            if text:
                msg = InboundMessage(
                    channel="cli",
                    sender="local",
                    text=text,
                    thread_id="cli:pipe",
                    reply=self._reply,
                    get_confirmation=self._auto_approve,
                )
                await handler(msg)

    async def _reply(self, text: str) -> None:
        print(f"\nassistant> {text}\n")

    async def _auto_approve(self) -> Approval:
        return Approval(approved=True)

    async def send(self, thread_id: str, text: str) -> None:
        print(f"[{thread_id}] {text}")
