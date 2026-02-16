"""JSONL-based conversation persistence."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from occam.agent.context import Context
from occam.llm.types import Message

logger = logging.getLogger(__name__)


class ConversationStore:
    """Stores conversations as JSONL files, one file per thread."""

    def __init__(self, data_dir: str = "data/conversations") -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, thread_id: str) -> Path:
        # Sanitise thread_id for filesystem
        safe = thread_id.replace("/", "_").replace(":", "_").replace(" ", "_")
        return self.data_dir / f"{safe}.jsonl"

    def load(self, thread_id: str, max_messages: int = 50) -> Context:
        """Load conversation history into a Context."""
        path = self._path(thread_id)
        messages: list[Message] = []

        if path.exists():
            lines = path.read_text().strip().split("\n")
            # Take the last max_messages lines
            for line in lines[-max_messages:]:
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                    msg = Context.deserialize_message(data)
                    if msg is not None:
                        messages.append(msg)
                except json.JSONDecodeError:
                    logger.warning("Skipping malformed line in %s", path)

        return Context(messages=messages, max_messages=max_messages)

    def append(self, thread_id: str, msg: Message) -> None:
        """Append a single message to the conversation file."""
        path = self._path(thread_id)
        ctx = Context()
        data = ctx.serialize_message(msg)
        with open(path, "a") as f:
            f.write(json.dumps(data) + "\n")
