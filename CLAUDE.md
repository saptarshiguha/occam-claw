# occam-agent — Development Context

This document captures the full state of the occam-agent project so that
development can be resumed in a new Claude Code session on a different machine
(your laptop Mac).

## What This Project Is

A personal AI assistant framework running on an always-on Mac.  Messages arrive
via multiple channels (Signal, iMessage, Email, CLI), get routed through an
LLM (via OpenRouter — supporting Claude, Gemini, GPT, etc.), and the assistant
can take actions through plugins (Calendar, Email, Web Search).  Before any
action is taken, the assistant explains its plan and waits for user confirmation.

The architecture is inspired by [pi-mono's agent-core](https://github.com/saptarshiguha/pi-mono)
(packages/agent + packages/ai), rewritten in Python.  We only needed agent-core
and its pi-ai dependency — not the TUI, web-ui, or coding-agent packages.

## Repository Layout

The repo contains TWO systems:

1. **Original occam-claw** (top-level `occam.py`, `llm.py`, `store.py`,
   `channels/`, `tools/`, `eval/`) — the existing Signal-only assistant using
   AWS Bedrock directly.  Left untouched.

2. **New occam-agent** (the `occam/` package) — the rewrite you're building:

```
occam/
├── __init__.py
├── app.py                      # Entry point, wires everything together
│
├── llm/                        # LLM abstraction layer (inspired by pi-ai)
│   ├── types.py                # Message, ThinkingContent, ToolCall, Model, ToolDef, etc.
│   ├── stream.py               # AsyncIterator-based EventStream
│   ├── registry.py             # Provider registry (extensible)
│   └── providers/
│       ├── base.py             # Abstract ApiProvider
│       └── openrouter.py       # OpenRouter provider (covers Claude, Gemini, etc.)
│
├── agent/                      # Agent loop (inspired by agent-core's agent-loop.ts)
│   ├── types.py                # AgentEvent, Approval dataclasses
│   ├── context.py              # Conversation context with serialization
│   └── loop.py                 # Core agent loop with confirmation gate
│
├── channels/                   # Input/output adapters (all authenticated)
│   ├── __init__.py             # Channel ABC, InboundMessage, Attachment
│   ├── cli.py                  # Interactive REPL for testing
│   ├── signal.py               # Signal via signal-cli-rest-api WebSocket
│   ├── email.py                # IMAP polling
│   └── imessage.py             # Apple Messages via chat.db + AppleScript
│
├── plugins/                    # Self-describing tool groups
│   ├── __init__.py             # Plugin ABC, PluginRegistry
│   ├── calendar.py             # Calendar.app + Reminders.app (6 tools, AppleScript)
│   ├── email_plugin.py         # Mail.app search + draft (3 tools, AppleScript)
│   └── search.py               # DuckDuckGo + current datetime
│
└── store/
    └── conversations.py        # JSONL-based conversation persistence
```

Supporting files:
- `config.agent.example.toml` — full config template
- `SETUP_AGENT.md` — detailed per-channel, per-plugin setup instructions
- `pyproject.toml` — updated with `occam-agent` entry point

## Key Design Decisions

### 1. OpenRouter as Single Provider
Instead of pi-mono's multi-provider registry with separate Anthropic, OpenAI,
Google implementations, we use a single `OpenRouterProvider` that talks the
OpenAI chat-completions wire format.  OpenRouter routes to the right backend
(Claude, Gemini, GPT, etc.) based on the model ID string.  This dramatically
simplifies the provider layer.

To switch models, you just change the `model` field in config.toml:
- `"claude-sonnet"` → `anthropic/claude-sonnet-4`
- `"gemini-pro"` → `google/gemini-2.5-pro`
- Or any raw OpenRouter model ID

### 2. Reasoning/Thinking Preserved
Pi-mono captures `ThinkingContent` blocks with signatures and round-trips them.
We do the same:
- `occam/llm/types.py:ThinkingContent` — stores thinking text + optional signature
- `occam/llm/providers/openrouter.py:_process_chunk()` — captures `reasoning`
  and `reasoning_content` fields from SSE chunks
- `occam/agent/context.py` — serializes/deserializes thinking blocks to JSONL
- The agent loop yields `AgentEvent(type="thinking")` so callers can display it

### 3. Confirmation Before Every Action
Unlike the original occam-claw (which executes tools immediately), the agent loop
in `occam/agent/loop.py` ALWAYS pauses at tool calls:
1. LLM returns tool_calls
2. `_format_plan()` builds a human-readable summary
3. Plan is sent to the user via `config.send_update` (the channel's reply fn)
4. Loop awaits `config.get_confirmation()` (channel-specific callback)
5. If rejected, user feedback is injected as a new user message and loop retries
6. If approved, tools execute and results go back to the LLM

### 4. Plugin Architecture
Each plugin is self-describing (`name`, `description`, `tools()`, `execute()`).
The system prompt includes all plugin descriptions automatically via
`PluginRegistry.system_prompt_section()`.  The LLM decides which tools to call
based on the user's request — no explicit routing logic.

### 5. Channel Concurrency
All channels run as concurrent `asyncio.Task`s via `asyncio.gather()`.
- **Signal**: WebSocket (push-based, no polling)
- **Email**: IMAP polling in a thread executor (`run_in_executor`)
- **iMessage**: SQLite polling of `~/Library/Messages/chat.db` in a thread executor
- **CLI**: stdin via thread executor

Blocking I/O (IMAP, SQLite, stdin, AppleScript) is always wrapped in
`run_in_executor` to avoid blocking the event loop.

### 6. AppleScript for macOS Integration
Calendar, Reminders, Mail, and iMessage all use AppleScript (`osascript -e`).
This means:
- No API keys needed for these services
- Works with any calendar/email account synced to the Mac
- Requires macOS Automation permissions (granted once in System Settings)

## How Channels Run Concurrently

```python
# app.py:256-258
tasks = [asyncio.create_task(ch.listen(handler)) for ch in channels]
await asyncio.gather(*tasks)
```

Each channel's `listen()` is a long-running coroutine:

| Channel   | Async Strategy           | Blocks On                                        |
|-----------|--------------------------|--------------------------------------------------|
| Signal    | WebSocket (push)         | `async for raw in ws:` — instant delivery        |
| Email     | Polling loop + executor  | `imaplib` in thread, then `asyncio.sleep(60)`    |
| iMessage  | Polling loop + executor  | `sqlite3` in thread, then `asyncio.sleep(5)`     |
| CLI       | `input()` in executor    | Blocks thread, not event loop                    |

They never block each other because blocking I/O runs in the thread pool.

## What Works Right Now

- Full package structure and imports
- LLM types with thinking/reasoning preservation
- OpenRouter provider with SSE streaming and tool call parsing
- Agent loop with confirmation flow
- All 4 channels (CLI, Signal, Email, iMessage)
- All 3 plugins (Calendar/Reminders, Email, Search)
- JSONL conversation persistence
- Config loading and plugin/channel wiring in app.py
- Entry point via `uv run occam-agent`

## Known Issues and TODOs

### Must Fix Before First Run

1. **Email channel auto-approves by design**.  Email is inherently async and
   one-way, so the email channel auto-approves tool calls (`email.py:117-119`).
   This is intentional — email messages trigger actions without a confirmation
   round-trip.  The other channels (Signal, iMessage, CLI) all have interactive
   confirmation flows.

2. **Store double-writes** (`app.py:185-194`).  The `handle_message` function
   appends the user message and final assistant message to the store, but the
   context already accumulates messages during the loop (including tool results).
   This needs cleanup — either store the full context or just the bookends,
   not both inconsistently.

3. **Signal WebSocket reconnection**.  If the connection drops, `listen()`
   currently exits.  Needs a retry loop with backoff.

4. **AppleScript date parsing**.  The Calendar plugin passes dates like
   `"2026-02-17"` to AppleScript's `date` command, but AppleScript's date
   parsing depends on the system locale.  May need to convert to a format
   AppleScript reliably parses (e.g., `"February 17, 2026"`).

5. **`agent_loop` is an async generator but is used with `async for`**.
   The confirmation-await inside a generator is correct but subtle — verify
   it works as expected end-to-end.

### Should Do Soon

6. **Foreground-only mode** — There is no background/daemon mode yet. The app
   runs in the foreground via `asyncio.run(main())`. There should be a config
   flag like `[agent] foreground = true` but currently this is the only mode.
   A `launchd` plist for background operation is documented in SETUP_AGENT.md
   but the app itself always runs in foreground.

7. **Graceful shutdown** — Handle SIGINT/SIGTERM to cleanly close WebSockets,
   IMAP connections, etc.

8. **Error recovery per channel** — If one channel's `listen()` throws, the
   `asyncio.gather` should not kill all other channels.  Use
   `return_exceptions=True` or wrap each task.

9. **Rate limiting / cost tracking** — OpenRouter returns usage in response
   headers and in the final SSE chunk.  Should capture and log this.

10. **Conversation pruning** — Context window management.  Currently just keeps
    the last 50 messages.  Should be smarter (token counting, summarization).

11. **Tests** — No tests yet for the new `occam/` package.  The existing
    `eval/` framework is for the original occam-claw.

### Nice To Have

12. **Telegram channel** — Was mentioned as a possibility.  Would follow the
    same Channel ABC pattern, using python-telegram-bot or similar.

13. **Image support in iMessage** — Currently only handles text messages from
    chat.db.  Image attachments are in a separate table.

14. **Plugin hot-reload** — Reload plugins without restarting the app.

15. **Multi-model routing** — Use a cheaper model for simple requests, expensive
    one for complex.  Config could specify `model` per plugin or per channel.

16. **Audit log** — Log all tool executions with timestamps, params, results
    to a separate file for review.

## How to Continue Development

```bash
# Clone and switch to the branch
git clone https://github.com/saptarshiguha/occam-claw.git
cd occam-claw
git checkout myclaw

# Install deps
uv sync

# Copy config and set API key
cp config.agent.example.toml config.toml
# Edit config.toml — enable cli channel, calendar + search plugins
export OPENROUTER_API_KEY="sk-or-v1-..."

# Run in CLI mode for testing
uv run occam-agent

# Or run directly
uv run python -m occam.app
```

### First thing to test
Enable only `[channels.cli]` and `[plugins.search]`.  Run `uv run occam-agent`
and try:
- "What time is it?" — should call `get_current_datetime` tool
- "Search for python async patterns" — should call `web_search`, ask for
  confirmation first

### Then test Calendar
Enable `[plugins.calendar]` and try:
- "What's on my calendar this week?"
- "Create a meeting with Bob tomorrow at 3pm"
These will fire AppleScript so must run on the Mac.

## Key Files to Read First

If you're resuming development, read these in order:
1. `occam/llm/types.py` — all the core data types
2. `occam/agent/loop.py` — the heart of the system
3. `occam/app.py` — how everything is wired
4. `occam/channels/__init__.py` — the Channel ABC and InboundMessage
5. `occam/plugins/__init__.py` — the Plugin ABC

## Design Principles

Drawn from pi-mono's agent-core:
- **Provider-agnostic**: Switch models by changing a string
- **Reasoning preserved**: Never throw away thinking tokens
- **Plugin-based**: Tools are grouped and self-describing
- **Confirmation gate**: Always explain before acting
- **Authenticated channels**: Only accept messages from allowed senders
- **Foreground process**: Runs continuously in foreground, no daemon mode
- **macOS native**: Uses AppleScript for Calendar, Mail, Messages, Reminders
