"""Email channel — polls IMAP for new messages.

Setup instructions:
  1. Enable IMAP on your email provider (Gmail: Settings → Forwarding and
     POP/IMAP → Enable IMAP).
  2. For Gmail, create an App Password:
     Google Account → Security → 2-Step Verification → App Passwords.
  3. Configure config.toml:
       [channels.email]
       enabled = true
       imap_host = "imap.gmail.com"
       imap_port = 993
       user = "you@gmail.com"
       password_env = "OCCAM_EMAIL_PASSWORD"
       allowed_senders = ["you@gmail.com", "other@example.com"]
       poll_interval = 60
  4. Set the environment variable:
       export OCCAM_EMAIL_PASSWORD="your-app-password"

Replies are sent via whichever channel you configure as default (Signal by
default, since email drafting is handled by the email *plugin*, not this
channel).
"""

from __future__ import annotations

import asyncio
import email
import email.policy
import imaplib
import logging
import os
from typing import Awaitable, Callable

from occam.agent.types import Approval
from occam.channels import Channel, InboundMessage

logger = logging.getLogger(__name__)


class EmailChannel(Channel):
    def __init__(
        self,
        imap_host: str,
        user: str,
        password_env: str,
        allowed_senders: list[str],
        imap_port: int = 993,
        poll_interval: int = 60,
        reply_channel: Channel | None = None,
    ) -> None:
        super().__init__(allowed_senders=allowed_senders)
        self.imap_host = imap_host
        self.imap_port = imap_port
        self.user = user
        self.password = os.environ.get(password_env, "")
        self.poll_interval = poll_interval
        self.reply_channel = reply_channel

    async def listen(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        logger.info("Email: starting IMAP poller for %s", self.user)
        loop = asyncio.get_event_loop()

        while True:
            try:
                await loop.run_in_executor(None, self._poll, handler, loop)
            except Exception:
                logger.exception("Email: poll failed")
            await asyncio.sleep(self.poll_interval)

    def _poll(
        self,
        handler: Callable[[InboundMessage], Awaitable[None]],
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        with imaplib.IMAP4_SSL(self.imap_host, self.imap_port) as mail:
            mail.login(self.user, self.password)
            mail.select("INBOX")
            _, data = mail.search(None, "UNSEEN")

            for num in data[0].split():
                _, msg_data = mail.fetch(num, "(RFC822)")
                if not msg_data or not msg_data[0]:
                    continue
                raw = msg_data[0][1]
                parsed = email.message_from_bytes(raw, policy=email.policy.default)

                sender = parsed.get("From", "")
                # Extract bare email from "Name <email>" format
                if "<" in sender:
                    sender = sender.split("<")[1].rstrip(">")
                sender = sender.strip().lower()

                if not self.authenticate(sender):
                    logger.debug("Email: ignoring sender %s", sender)
                    continue

                subject = parsed.get("Subject", "(no subject)")
                body = ""
                if parsed.is_multipart():
                    for part in parsed.walk():
                        if part.get_content_type() == "text/plain":
                            body = part.get_content()
                            break
                else:
                    body = parsed.get_content()

                thread_id = f"email:{sender}:{subject}"
                text = f"[Email from {sender}] Subject: {subject}\n\n{body}".strip()

                async def reply_fn(t: str, tid: str = thread_id) -> None:
                    if self.reply_channel:
                        await self.reply_channel.send(tid, t)

                async def confirm_fn() -> Approval:
                    # Email is async — auto-approve or wait for Signal reply
                    return Approval(approved=True)

                msg = InboundMessage(
                    channel="email",
                    sender=sender,
                    text=text,
                    thread_id=thread_id,
                    reply=reply_fn,
                    get_confirmation=confirm_fn,
                )
                asyncio.run_coroutine_threadsafe(handler(msg), loop)

    async def send(self, thread_id: str, text: str) -> None:
        if self.reply_channel:
            await self.reply_channel.send(thread_id, text)
