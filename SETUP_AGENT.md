# occam-agent Setup Guide

A personal AI assistant framework with multi-channel input, multi-model LLM support via OpenRouter, and a plugin-based tool system. Runs on an always-on Mac.

## Prerequisites

- macOS (required for AppleScript-based Calendar, Mail, iMessage, and Reminders integration)
- Python 3.12+
- [uv](https://github.com/astral-sh/uv) package manager (recommended)

## Quick Start

```bash
# 1. Install dependencies
uv sync

# 2. Copy and edit config
cp config.agent.example.toml config.toml
# Edit config.toml with your settings

# 3. Set your OpenRouter API key
export OPENROUTER_API_KEY="sk-or-..."

# 4. Run (CLI mode for testing)
uv run occam-agent
```

---

## OpenRouter Setup

1. Sign up at [openrouter.ai](https://openrouter.ai)
2. Create an API key at [openrouter.ai/keys](https://openrouter.ai/keys)
3. Add credits (pay-as-you-go)
4. Set the environment variable:
   ```bash
   export OPENROUTER_API_KEY="sk-or-v1-..."
   ```
5. Choose a model in `config.toml`:
   ```toml
   [llm]
   model = "claude-sonnet"              # Claude Sonnet 4
   # model = "claude-opus"              # Claude Opus 4
   # model = "gemini-pro"               # Gemini 2.5 Pro
   # model = "google/gemini-2.5-flash"  # raw OpenRouter ID also works
   ```

OpenRouter routes to the right provider automatically. You can switch models at any time without changing code.

---

## Channel Setup

### CLI Channel (default, no setup needed)

Enabled by default. Interactive REPL for testing:

```toml
[channels.cli]
enabled = true
```

### Signal Channel

Communicates via [signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api).

1. **Run signal-cli-rest-api**:
   ```bash
   docker run -d \
     --name signal-api \
     -p 127.0.0.1:8080:8080 \
     -v ./data/signal:/home/.local/share/signal-cli \
     -e MODE=json-rpc \
     bbernhard/signal-cli-rest-api:latest
   ```

2. **Register or link your number**:
   ```bash
   # Register (new number):
   curl -X POST 'http://localhost:8080/v1/register/+1234567890'

   # Or link as secondary device (keeps your phone as primary):
   curl 'http://localhost:8080/v1/qrcodelink?device_name=occam-agent' \
     --output qr.png
   # Scan QR code with Signal on your phone
   ```

3. **Configure**:
   ```toml
   [channels.signal]
   enabled = true
   number = "+1234567890"
   api_url = "http://localhost:8080"
   allowed_senders = ["+1234567890"]   # your own number (Note-to-Self)
   ```

4. **Test**: Send yourself a message on Signal. The agent replies in the same conversation.

### Email Channel

Polls an IMAP inbox for new messages.

1. **Enable IMAP** on your email provider:
   - **Gmail**: Settings → Forwarding and POP/IMAP → Enable IMAP
   - **iCloud**: Enabled by default

2. **Create an App Password** (required for Gmail with 2FA):
   - Google Account → Security → 2-Step Verification → App Passwords
   - Generate a password for "Mail"

3. **Set the password**:
   ```bash
   export OCCAM_EMAIL_PASSWORD="your-app-password"
   ```

4. **Configure**:
   ```toml
   [channels.email]
   enabled = true
   imap_host = "imap.gmail.com"
   imap_port = 993
   user = "you@gmail.com"
   password_env = "OCCAM_EMAIL_PASSWORD"
   allowed_senders = ["you@gmail.com", "trusted@example.com"]
   poll_interval = 60
   ```

5. **Note**: Email replies are sent via Signal by default (since email sending is handled by the email *plugin*, not this channel). To change this, configure a different `reply_channel`.

### iMessage Channel (Apple Messages)

Reads from the Messages SQLite database and sends via AppleScript. **macOS only.**

1. **Grant permissions** (System Settings → Privacy & Security):
   - **Automation**: Terminal (or your Python process) → Messages ✓
   - **Full Disk Access**: Terminal ✓ (required to read `~/Library/Messages/chat.db`)

2. **Verify database access**:
   ```bash
   sqlite3 ~/Library/Messages/chat.db "SELECT COUNT(*) FROM message"
   ```
   If this returns a number, you're good. If "permission denied", grant Full Disk Access.

3. **Configure**:
   ```toml
   [channels.imessage]
   enabled = true
   allowed_senders = ["+1234567890", "friend@icloud.com"]
   poll_interval = 5
   ```

4. **First run**: macOS will prompt to allow Terminal to control Messages.app. Click "OK".

5. **Note**: The agent polls `chat.db` every `poll_interval` seconds for new messages from `allowed_senders` and sends replies via AppleScript. Only messages from allowed senders are processed.

---

## Plugin Setup

### Calendar Plugin (macOS Calendar.app + Reminders.app)

Uses AppleScript — works with all calendars synced to Calendar.app (iCloud, Google, Exchange, etc.).

1. **Grant permissions** (System Settings → Privacy & Security → Automation):
   - Terminal → Calendar ✓
   - Terminal → Reminders ✓

2. **Ensure calendars are synced**: Calendar.app → Settings → Accounts

3. **Find your calendar names**:
   Open Calendar.app and note the names of your calendars (e.g., "Home", "Work", "Family").

4. **Configure**:
   ```toml
   [plugins.calendar]
   enabled = true
   default_calendar = "Home"
   default_reminder_list = "Reminders"
   ```

5. **Available tools**:
   - `search_events` — search by date range and keyword
   - `create_event` — create a new event (title, time, location, notes, all-day)
   - `modify_event` — update an existing event
   - `search_reminders` — search reminders by list, keyword, completion status
   - `create_reminder` — create a new reminder with optional due date
   - `complete_reminder` — mark a reminder as done

### Email Plugin (macOS Mail.app)

Searches email and creates drafts. **Drafts are NEVER sent automatically.**

1. **Grant permissions** (System Settings → Privacy & Security → Automation):
   - Terminal → Mail ✓

2. **Ensure accounts are configured** in Mail.app → Settings → Accounts

3. **Discover account names** (run the agent and use the `list_mailboxes` tool, or check Mail.app sidebar)

4. **Configure**:
   ```toml
   [plugins.email]
   enabled = true

   [plugins.email.accounts]
   work = "Google - work@company.com"
   personal = "iCloud"
   ```

5. **Available tools**:
   - `search_email` — search by keyword, sender, subject across any account/mailbox
   - `draft_email` — create a draft (saved to Drafts, never sent)
   - `list_mailboxes` — discover all accounts and mailbox names

### Search Plugin (Web)

DuckDuckGo web search + current date/time.

```toml
[plugins.search]
enabled = true
```

No additional setup needed.

---

## macOS Permissions Checklist

For an always-on Mac running all features:

| Permission | Path | Apps |
|---|---|---|
| **Automation** | System Settings → Privacy & Security → Automation | Terminal → Messages, Calendar, Reminders, Mail |
| **Full Disk Access** | System Settings → Privacy & Security → Full Disk Access | Terminal (for iMessage chat.db) |

If running via `launchd` or a custom wrapper, grant permissions to that process instead of Terminal.

---

## Running as a Background Service (launchd)

For an always-on Mac, create a launchd plist:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.occam.agent</string>
    <key>ProgramArguments</key>
    <array>
        <string>/path/to/uv</string>
        <string>run</string>
        <string>--project</string>
        <string>/path/to/occam-claw</string>
        <string>occam-agent</string>
        <string>--config</string>
        <string>/path/to/occam-claw/config.toml</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>OPENROUTER_API_KEY</key>
        <string>sk-or-v1-...</string>
        <key>OCCAM_EMAIL_PASSWORD</key>
        <string>your-app-password</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/path/to/occam-claw/data/occam.log</string>
    <key>StandardErrorPath</key>
    <string>/path/to/occam-claw/data/occam.err</string>
</dict>
</plist>
```

Install:
```bash
cp com.occam.agent.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.occam.agent.plist
```

---

## Architecture

```
Channel (Signal/Email/iMessage/CLI)
   │  authenticate sender
   ▼
InboundMessage
   │
   ▼
handle_message()
   ├── Load conversation context from store
   ├── Build user message (text + images)
   ▼
agent_loop()
   ├── Call LLM (OpenRouter → Claude/Gemini/etc.)
   ├── LLM returns text + tool_calls
   ├── ── CONFIRMATION ──
   │   Send plan to user, wait for "yes" or correction
   ├── Execute approved tools (via plugins)
   ├── Return tool results to LLM
   └── Loop until done
   ▼
Reply via channel, persist to store
```

Key design principles (inspired by [pi-mono agent-core](https://github.com/saptarshiguha/pi-mono)):
- **Provider-agnostic LLM**: OpenRouter covers Claude, Gemini, GPT, etc. with one API
- **Reasoning preserved**: Thinking/reasoning tokens captured and stored (not lost)
- **Plugin-based tools**: Self-describing plugins with their own tool definitions
- **Confirmation gate**: Agent always explains what it will do and asks before acting
- **Authenticated channels**: Each channel only accepts messages from allowed senders
