"""Apple Messages (iMessage) channel — uses AppleScript on macOS.

Setup instructions:
  1. This must run on a Mac that is always on and signed into iMessage.
  2. Grant Terminal / your Python process "Automation" access to Messages.app:
       System Settings → Privacy & Security → Automation → Terminal → Messages ✓
  3. Grant "Full Disk Access" if you want to read the Messages database directly
     (optional, the polling approach uses AppleScript instead):
       System Settings → Privacy & Security → Full Disk Access → Terminal ✓
  4. Configure config.toml:
       [channels.imessage]
       enabled = true
       allowed_senders = ["+1234567890", "user@icloud.com"]
       poll_interval = 5
  5. The first time a script runs, macOS will prompt you to allow access.
     Click "OK" to grant it.

How it works:
  - Polls the Messages SQLite database (~/Library/Messages/chat.db) for new
    messages since the last check.
  - Sends replies via AppleScript ``tell application "Messages"`` commands.
  - Confirmation works by waiting for the next message from the same sender.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Awaitable, Callable

from occam.agent.types import Approval
from occam.channels import Channel, InboundMessage

logger = logging.getLogger(__name__)

CHAT_DB = Path.home() / "Library" / "Messages" / "chat.db"


class IMessageChannel(Channel):
    def __init__(
        self,
        allowed_senders: list[str],
        poll_interval: int = 5,
    ) -> None:
        super().__init__(allowed_senders=allowed_senders)
        self.poll_interval = poll_interval
        self._last_rowid = 0
        self._pending_confirmations: dict[str, asyncio.Future[Approval]] = {}

    async def listen(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        logger.info("iMessage: starting poller (db=%s)", CHAT_DB)

        if not CHAT_DB.exists():
            logger.error("iMessage: chat.db not found at %s", CHAT_DB)
            return

        # Start from the latest message to avoid replaying history
        self._last_rowid = self._get_max_rowid()
        logger.info("iMessage: starting from ROWID %d", self._last_rowid)

        while True:
            try:
                await self._poll(handler)
            except Exception:
                logger.exception("iMessage: poll failed")
            await asyncio.sleep(self.poll_interval)

    async def _poll(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        loop = asyncio.get_event_loop()
        rows = await loop.run_in_executor(None, self._fetch_new_messages)

        for rowid, sender, text in rows:
            self._last_rowid = max(self._last_rowid, rowid)

            if not self.authenticate(sender):
                logger.debug("iMessage: ignoring sender %s", sender)
                continue

            # Check if this is a confirmation reply
            thread_id = f"imessage:{sender}"
            if thread_id in self._pending_confirmations:
                future = self._pending_confirmations.pop(thread_id)
                if not future.done():
                    approved = text.strip().lower() in ("yes", "y", "ok", "confirm")
                    future.set_result(
                        Approval(approved=approved, feedback="" if approved else text)
                    )
                continue

            async def get_confirmation(tid: str = thread_id) -> Approval:
                future: asyncio.Future[Approval] = loop.create_future()
                self._pending_confirmations[tid] = future
                return await future

            msg = InboundMessage(
                channel="imessage",
                sender=sender,
                text=text,
                thread_id=thread_id,
                reply=lambda t, s=sender: self._send_imessage(s, t),
                get_confirmation=get_confirmation,
            )
            await handler(msg)

    def _get_max_rowid(self) -> int:
        try:
            conn = sqlite3.connect(f"file:{CHAT_DB}?mode=ro", uri=True)
            cur = conn.execute("SELECT MAX(ROWID) FROM message")
            row = cur.fetchone()
            conn.close()
            return row[0] or 0
        except Exception:
            return 0

    def _fetch_new_messages(self) -> list[tuple[int, str, str]]:
        """Query chat.db for messages newer than _last_rowid."""
        results: list[tuple[int, str, str]] = []
        try:
            conn = sqlite3.connect(f"file:{CHAT_DB}?mode=ro", uri=True)
            cur = conn.execute(
                """
                SELECT m.ROWID, h.id, m.text
                FROM message m
                JOIN handle h ON m.handle_id = h.ROWID
                WHERE m.ROWID > ?
                  AND m.is_from_me = 0
                  AND m.text IS NOT NULL
                  AND m.text != ''
                ORDER BY m.ROWID ASC
                """,
                (self._last_rowid,),
            )
            results = cur.fetchall()
            conn.close()
        except Exception:
            logger.exception("iMessage: failed to read chat.db")
        return results

    async def _send_imessage(self, recipient: str, text: str) -> None:
        """Send an iMessage via AppleScript."""
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self._send_applescript, recipient, text)

    def _send_applescript(self, recipient: str, text: str) -> None:
        # Escape for AppleScript string
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        script = f'''
        tell application "Messages"
            set targetBuddy to buddy "{recipient}" of service "iMessage"
            send "{escaped}" to targetBuddy
        end tell
        '''
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:
            logger.exception("iMessage: failed to send to %s", recipient)

    async def send(self, thread_id: str, text: str) -> None:
        recipient = thread_id.removeprefix("imessage:")
        await self._send_imessage(recipient, text)
