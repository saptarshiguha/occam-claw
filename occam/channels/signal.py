"""Signal channel — communicates via signal-cli-rest-api over WebSocket.

Setup instructions:
  1. Run signal-cli-rest-api (Docker):
       docker run -p 127.0.0.1:8080:8080 \
         -v ./data/signal:/home/.local/share/signal-cli \
         -e MODE=json-rpc \
         bbernhard/signal-cli-rest-api:latest
  2. Register / link your number:
       curl -X POST 'http://localhost:8080/v1/register/<number>'
     or link as secondary device via QR code.
  3. Configure config.toml:
       [channels.signal]
       enabled = true
       number = "+1234567890"
       api_url = "http://localhost:8080"
       allowed_senders = ["+1234567890"]   # your own number for Note-to-Self
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any, Awaitable, Callable

import aiohttp

from occam.agent.types import Approval
from occam.channels import Attachment, Channel, InboundMessage

logger = logging.getLogger(__name__)


class SignalChannel(Channel):
    def __init__(
        self,
        number: str,
        api_url: str,
        allowed_senders: list[str],
    ) -> None:
        super().__init__(allowed_senders=allowed_senders)
        self.number = number
        self.api_url = api_url.rstrip("/")
        # Pending confirmations keyed by thread_id
        self._pending_confirmations: dict[str, asyncio.Future[Approval]] = {}

    async def listen(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        ws_url = f"{self.api_url}/v1/receive/{self.number}"
        logger.info("Signal: connecting to %s", ws_url)

        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(ws_url) as ws:
                logger.info("Signal: connected")
                async for raw in ws:
                    if raw.type != aiohttp.WSMsgType.TEXT:
                        continue
                    try:
                        envelope = json.loads(raw.data).get("envelope", {})
                        await self._handle_envelope(envelope, handler)
                    except Exception:
                        logger.exception("Signal: failed to process message")

    async def _handle_envelope(
        self,
        envelope: dict[str, Any],
        handler: Callable[[InboundMessage], Awaitable[None]],
    ) -> None:
        data = envelope.get("dataMessage")
        if not data:
            return

        sender = envelope.get("source", "")
        if not self.authenticate(sender):
            logger.debug("Signal: ignoring unauthenticated sender %s", sender)
            return

        text = data.get("message", "").strip()
        timestamp = data.get("timestamp", 0)
        thread_id = f"signal:{sender}"

        # Handle reply to confirmation
        quote = data.get("quote")
        if quote:
            qt = str(quote.get("id", ""))
            for tid, future in list(self._pending_confirmations.items()):
                if not future.done():
                    approved = text.lower() in ("yes", "y", "ok", "confirm")
                    future.set_result(
                        Approval(approved=approved, feedback="" if approved else text)
                    )
                    del self._pending_confirmations[tid]
                    return

        if not text:
            return

        # Download attachments
        attachments = []
        for att in data.get("attachments", []):
            att_id = att.get("id")
            if att_id:
                att_data = await self._download_attachment(att_id)
                if att_data:
                    attachments.append(Attachment(
                        media_type=att.get("contentType", "application/octet-stream"),
                        data=att_data,
                        filename=att.get("filename", ""),
                    ))

        # Build confirmation callback
        async def get_confirmation() -> Approval:
            future: asyncio.Future[Approval] = asyncio.get_event_loop().create_future()
            self._pending_confirmations[thread_id] = future
            return await future

        msg = InboundMessage(
            channel="signal",
            sender=sender,
            text=text,
            thread_id=thread_id,
            attachments=attachments,
            reply=lambda t: self.send(thread_id, t),
            get_confirmation=get_confirmation,
        )
        await handler(msg)

    async def _download_attachment(self, att_id: str) -> bytes | None:
        url = f"{self.api_url}/v1/attachments/{att_id}"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.read()
        except Exception:
            logger.exception("Signal: failed to download attachment %s", att_id)
        return None

    async def send(self, thread_id: str, text: str) -> None:
        """Send a message back.  thread_id format: signal:<number>"""
        recipient = thread_id.removeprefix("signal:")
        url = f"{self.api_url}/v2/send"
        payload = {
            "message": text,
            "number": self.number,
            "recipients": [recipient],
        }
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload) as resp:
                    if resp.status not in (200, 201):
                        body = await resp.text()
                        logger.error("Signal send failed: %s %s", resp.status, body)
        except Exception:
            logger.exception("Signal: failed to send message")
