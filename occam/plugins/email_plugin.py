"""Email plugin — search and draft emails via AppleScript (Mail.app).

Setup instructions:
  1. Ensure Mail.app is configured with your email accounts.
  2. Grant Terminal / Python "Automation" access to Mail.app:
       System Settings → Privacy & Security → Automation → Terminal → Mail ✓
  3. Configure config.toml:
       [plugins.email]
       enabled = true
       # Optional: map friendly names to account names as they appear in Mail.app
       accounts = { work = "Google - work@company.com", personal = "iCloud" }
  4. No API keys needed — everything goes through macOS Mail.app.

Supported tools:
  - search_email: search across one or all inboxes by keyword, sender, date range
  - draft_email: create a draft (never sends) — the user reviews and sends manually
  - list_mailboxes: list available mailboxes/accounts

Notes:
  - Drafts are created in Mail.app's Drafts folder — they are NEVER sent automatically.
  - The user can review, edit, and send from Mail.app or any synced device.
"""

from __future__ import annotations

import logging
import subprocess
from typing import Any

from occam.llm.types import ToolDef, ToolResult
from occam.plugins import Plugin

logger = logging.getLogger(__name__)


def _run_applescript(script: str) -> str:
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"AppleScript error: {result.stderr.strip()}")
    return result.stdout.strip()


class EmailPlugin(Plugin):
    name = "email"
    description = (
        "Search email and create drafts via macOS Mail.app. "
        "Supports multiple inboxes/accounts. "
        "Drafts are NEVER sent automatically — only saved for user review."
    )

    def __init__(self, accounts: dict[str, str] | None = None) -> None:
        self.accounts = accounts or {}

    def tools(self) -> list[ToolDef]:
        return [
            ToolDef(
                name="search_email",
                description=(
                    "Search emails by keyword, sender, subject, or date range. "
                    "Can search a specific account/inbox or all accounts."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "keyword": {
                            "type": "string",
                            "description": "Search term to look for in subject and body.",
                        },
                        "sender": {
                            "type": "string",
                            "description": "Filter by sender email address.",
                        },
                        "subject": {
                            "type": "string",
                            "description": "Filter by subject line (partial match).",
                        },
                        "account": {
                            "type": "string",
                            "description": (
                                "Account/inbox to search. Use list_mailboxes to see available accounts. "
                                "Omit to search all accounts."
                            ),
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "Maximum number of results (default 10).",
                        },
                        "mailbox": {
                            "type": "string",
                            "description": "Specific mailbox name (e.g. 'INBOX', 'Sent', 'Archive'). Default 'INBOX'.",
                        },
                    },
                    "required": [],
                },
            ),
            ToolDef(
                name="draft_email",
                description=(
                    "Create an email draft in Mail.app. The draft is SAVED but NEVER SENT. "
                    "The user will review and send it manually."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of recipient email addresses.",
                        },
                        "subject": {"type": "string", "description": "Email subject line."},
                        "body": {"type": "string", "description": "Email body text."},
                        "cc": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional CC recipients.",
                        },
                        "account": {
                            "type": "string",
                            "description": "Account to send from. Uses default if omitted.",
                        },
                    },
                    "required": ["to", "subject", "body"],
                },
            ),
            ToolDef(
                name="list_mailboxes",
                description="List all available email accounts and mailboxes in Mail.app.",
                parameters={
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            ),
        ]

    async def execute(self, tool_name: str, params: dict) -> ToolResult:
        try:
            match tool_name:
                case "search_email":
                    return await self._search_email(params)
                case "draft_email":
                    return await self._draft_email(params)
                case "list_mailboxes":
                    return await self._list_mailboxes()
                case _:
                    return ToolResult(content=f"Unknown tool: {tool_name}", is_error=True)
        except Exception as exc:
            logger.exception("Email plugin error in %s", tool_name)
            return ToolResult(content=f"Error: {exc}", is_error=True)

    async def _search_email(self, params: dict) -> ToolResult:
        keyword = params.get("keyword", "")
        sender = params.get("sender", "")
        subject_filter = params.get("subject", "")
        account_key = params.get("account", "")
        max_results = params.get("max_results", 10)
        mailbox_name = params.get("mailbox", "INBOX")

        # Resolve account alias
        account = self.accounts.get(account_key, account_key)

        # Build whose clause
        conditions = []
        if keyword:
            kw_escaped = keyword.replace('"', '\\"')
            conditions.append(f'(content contains "{kw_escaped}" or subject contains "{kw_escaped}")')
        if sender:
            s_escaped = sender.replace('"', '\\"')
            conditions.append(f'sender contains "{s_escaped}"')
        if subject_filter:
            subj_escaped = subject_filter.replace('"', '\\"')
            conditions.append(f'subject contains "{subj_escaped}"')

        whose_clause = ""
        if conditions:
            whose_clause = "whose " + " and ".join(conditions)

        if account:
            account_escaped = account.replace('"', '\\"')
            mailbox_ref = f'mailbox "{mailbox_name}" of account "{account_escaped}"'
        else:
            mailbox_ref = f'mailbox "{mailbox_name}" of every account'

        script = f'''
        set output to ""
        set resultCount to 0
        tell application "Mail"
            try
                set msgs to (every message of {mailbox_ref} {whose_clause})
                repeat with msg in msgs
                    if resultCount ≥ {max_results} then exit repeat
                    set msgSubject to subject of msg
                    set msgSender to sender of msg
                    set msgDate to date received of msg
                    set msgExcerpt to (text 1 thru (min of {{200, length of (content of msg)}}) of content of msg)
                    set output to output & "FROM: " & msgSender & linefeed
                    set output to output & "DATE: " & (msgDate as string) & linefeed
                    set output to output & "SUBJECT: " & msgSubject & linefeed
                    set output to output & "EXCERPT: " & msgExcerpt & linefeed
                    set output to output & "---" & linefeed
                    set resultCount to resultCount + 1
                end repeat
            end try
        end tell
        if output = "" then set output to "No emails found matching your search."
        return output
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)

    async def _draft_email(self, params: dict) -> ToolResult:
        to_list = params["to"]
        subject = params["subject"].replace('"', '\\"')
        body = params["body"].replace('"', '\\"')
        cc_list = params.get("cc", [])
        account_key = params.get("account", "")

        # Build recipient blocks
        to_block = ""
        for addr in to_list:
            to_block += f'\n            make new to recipient at end of to recipients with properties {{address:"{addr}"}}'

        cc_block = ""
        for addr in cc_list:
            cc_block += f'\n            make new cc recipient at end of cc recipients with properties {{address:"{addr}"}}'

        account = self.accounts.get(account_key, account_key)
        account_prop = ""
        if account:
            account_prop = f', sender:"{account}"'

        script = f'''
        tell application "Mail"
            set newDraft to make new outgoing message with properties {{subject:"{subject}", content:"{body}", visible:true{account_prop}}}
            tell newDraft{to_block}{cc_block}
            end tell
            -- Save as draft (do NOT send)
        end tell
        return "Draft created: '{subject}' to {', '.join(to_list)}. Open Mail.app to review and send."
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)

    async def _list_mailboxes(self) -> ToolResult:
        script = '''
        set output to ""
        tell application "Mail"
            repeat with acct in every account
                set acctName to name of acct
                set output to output & "ACCOUNT: " & acctName & linefeed
                repeat with mbox in every mailbox of acct
                    set output to output & "  - " & name of mbox & linefeed
                end repeat
                set output to output & linefeed
            end repeat
        end tell
        return output
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)
