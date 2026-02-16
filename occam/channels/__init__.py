"""Channel abstractions — authenticated message adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from occam.agent.types import Approval


@dataclass
class Attachment:
    media_type: str          # MIME type
    data: bytes              # raw bytes
    filename: str = ""


@dataclass
class InboundMessage:
    """Normalised message from any channel."""
    channel: str             # "signal" | "email" | "imessage" | "cli"
    sender: str              # phone, email, apple-id
    text: str
    thread_id: str
    attachments: list[Attachment] = field(default_factory=list)

    # Callbacks bound by the channel implementation
    reply: Callable[[str], Awaitable[None]] = field(default=None)  # type: ignore[assignment]
    get_confirmation: Callable[[], Awaitable[Approval]] = field(default=None)  # type: ignore[assignment]


class Channel(ABC):
    """Base class for all input/output channels.

    Each channel is responsible for:
    1. Listening for messages
    2. Authenticating the sender
    3. Normalising into ``InboundMessage``
    4. Providing ``reply`` and ``get_confirmation`` callbacks
    """

    def __init__(self, allowed_senders: list[str]) -> None:
        self.allowed_senders = allowed_senders

    def authenticate(self, sender: str) -> bool:
        """Return True if the sender is in the allow-list."""
        return sender in self.allowed_senders

    @abstractmethod
    async def listen(
        self, handler: Callable[[InboundMessage], Awaitable[None]]
    ) -> None:
        """Start listening and call handler for each authenticated message."""
        ...

    @abstractmethod
    async def send(self, thread_id: str, text: str) -> None:
        """Send a message to the given thread."""
        ...
