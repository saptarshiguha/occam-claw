"""Calendar & Reminders plugin — uses AppleScript to interact with macOS Calendar.app and Reminders.app.

Setup instructions:
  1. Grant Terminal / Python "Automation" access to Calendar.app and Reminders.app:
       System Settings → Privacy & Security → Automation → Terminal →
         Calendar ✓
         Reminders ✓
  2. Ensure your calendars are synced (iCloud, Google, Exchange, etc.) in
     Calendar.app → Settings → Accounts.
  3. Configure config.toml:
       [plugins.calendar]
       enabled = true
       default_calendar = "Home"          # name of calendar for new events
       default_reminder_list = "Reminders" # name of reminder list
  4. No API keys needed — everything goes through macOS Calendar.app.

Supported tools:
  - search_events: query calendar events by date range and optional keyword
  - create_event: add a new calendar event
  - modify_event: update an existing event (title, time, notes, etc.)
  - search_reminders: query reminders
  - create_reminder: add a new reminder
  - complete_reminder: mark a reminder as complete
"""

from __future__ import annotations

import json
import logging
import subprocess
from datetime import datetime
from typing import Any

from occam.llm.types import ToolDef, ToolResult
from occam.plugins import Plugin

logger = logging.getLogger(__name__)


def _run_applescript(script: str) -> str:
    """Execute AppleScript and return stdout."""
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"AppleScript error: {result.stderr.strip()}")
    return result.stdout.strip()


class CalendarPlugin(Plugin):
    name = "calendar"
    description = (
        "Manage macOS Calendar events and Reminders. "
        "Search, create, and modify calendar events and reminders. "
        "Works with all calendars synced to Calendar.app (iCloud, Google, Exchange, etc.)."
    )

    def __init__(
        self,
        default_calendar: str = "Home",
        default_reminder_list: str = "Reminders",
    ) -> None:
        self.default_calendar = default_calendar
        self.default_reminder_list = default_reminder_list

    def tools(self) -> list[ToolDef]:
        return [
            ToolDef(
                name="search_events",
                description="Search calendar events within a date range, optionally filtering by keyword.",
                parameters={
                    "type": "object",
                    "properties": {
                        "start_date": {
                            "type": "string",
                            "description": "Start date in YYYY-MM-DD format.",
                        },
                        "end_date": {
                            "type": "string",
                            "description": "End date in YYYY-MM-DD format.",
                        },
                        "keyword": {
                            "type": "string",
                            "description": "Optional keyword to filter event titles/notes.",
                        },
                        "calendar_name": {
                            "type": "string",
                            "description": "Optional calendar name. Searches all if omitted.",
                        },
                    },
                    "required": ["start_date", "end_date"],
                },
            ),
            ToolDef(
                name="create_event",
                description="Create a new calendar event.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Event title."},
                        "start_datetime": {
                            "type": "string",
                            "description": "Start date-time in 'YYYY-MM-DD HH:MM' format.",
                        },
                        "end_datetime": {
                            "type": "string",
                            "description": "End date-time in 'YYYY-MM-DD HH:MM' format.",
                        },
                        "notes": {"type": "string", "description": "Optional notes."},
                        "location": {"type": "string", "description": "Optional location."},
                        "calendar_name": {
                            "type": "string",
                            "description": "Calendar name. Uses default if omitted.",
                        },
                        "all_day": {
                            "type": "boolean",
                            "description": "Whether this is an all-day event.",
                        },
                    },
                    "required": ["title", "start_datetime", "end_datetime"],
                },
            ),
            ToolDef(
                name="modify_event",
                description="Modify an existing calendar event found by title and date.",
                parameters={
                    "type": "object",
                    "properties": {
                        "original_title": {
                            "type": "string",
                            "description": "Current title of the event to find.",
                        },
                        "event_date": {
                            "type": "string",
                            "description": "Date of the event in YYYY-MM-DD to disambiguate.",
                        },
                        "new_title": {"type": "string", "description": "New title."},
                        "new_start": {
                            "type": "string",
                            "description": "New start in 'YYYY-MM-DD HH:MM'.",
                        },
                        "new_end": {
                            "type": "string",
                            "description": "New end in 'YYYY-MM-DD HH:MM'.",
                        },
                        "new_notes": {"type": "string"},
                        "new_location": {"type": "string"},
                    },
                    "required": ["original_title", "event_date"],
                },
            ),
            ToolDef(
                name="search_reminders",
                description="Search reminders, optionally filtering by list name and completion status.",
                parameters={
                    "type": "object",
                    "properties": {
                        "list_name": {
                            "type": "string",
                            "description": "Reminder list name. Searches all if omitted.",
                        },
                        "include_completed": {
                            "type": "boolean",
                            "description": "Include completed reminders (default false).",
                        },
                        "keyword": {
                            "type": "string",
                            "description": "Optional keyword filter.",
                        },
                    },
                    "required": [],
                },
            ),
            ToolDef(
                name="create_reminder",
                description="Create a new reminder.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Reminder title."},
                        "due_date": {
                            "type": "string",
                            "description": "Optional due date in 'YYYY-MM-DD HH:MM' format.",
                        },
                        "notes": {"type": "string", "description": "Optional notes."},
                        "list_name": {
                            "type": "string",
                            "description": "Reminder list. Uses default if omitted.",
                        },
                    },
                    "required": ["title"],
                },
            ),
            ToolDef(
                name="complete_reminder",
                description="Mark a reminder as completed by title.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": "Title of the reminder to complete.",
                        },
                        "list_name": {"type": "string"},
                    },
                    "required": ["title"],
                },
            ),
        ]

    async def execute(self, tool_name: str, params: dict) -> ToolResult:
        try:
            match tool_name:
                case "search_events":
                    return await self._search_events(params)
                case "create_event":
                    return await self._create_event(params)
                case "modify_event":
                    return await self._modify_event(params)
                case "search_reminders":
                    return await self._search_reminders(params)
                case "create_reminder":
                    return await self._create_reminder(params)
                case "complete_reminder":
                    return await self._complete_reminder(params)
                case _:
                    return ToolResult(content=f"Unknown tool: {tool_name}", is_error=True)
        except Exception as exc:
            logger.exception("Calendar plugin error in %s", tool_name)
            return ToolResult(content=f"Error: {exc}", is_error=True)

    # ------------------------------------------------------------------
    # Calendar events
    # ------------------------------------------------------------------

    async def _search_events(self, params: dict) -> ToolResult:
        start = params["start_date"]
        end = params["end_date"]
        keyword = params.get("keyword", "")
        cal_name = params.get("calendar_name", "")

        cal_filter = f'of calendar "{cal_name}"' if cal_name else "of every calendar"

        script = f'''
        set startDate to date "{start}"
        set endDate to (date "{end}") + 1 * days
        set output to ""
        tell application "Calendar"
            set matchingEvents to (every event {cal_filter} whose start date ≥ startDate and start date < endDate)
            repeat with evt in matchingEvents
                set evtTitle to summary of evt
                set evtStart to start date of evt
                set evtEnd to end date of evt
                set evtNotes to description of evt
                set evtLoc to location of evt
                set output to output & "TITLE: " & evtTitle & linefeed
                set output to output & "START: " & (evtStart as string) & linefeed
                set output to output & "END: " & (evtEnd as string) & linefeed
                if evtLoc is not missing value then
                    set output to output & "LOCATION: " & evtLoc & linefeed
                end if
                if evtNotes is not missing value then
                    set output to output & "NOTES: " & evtNotes & linefeed
                end if
                set output to output & "---" & linefeed
            end repeat
        end tell
        return output
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)

        if keyword:
            events = output.split("---")
            events = [e for e in events if keyword.lower() in e.lower()]
            output = "---".join(events)

        if not output.strip():
            output = "No events found in that date range."

        return ToolResult(content=output)

    async def _create_event(self, params: dict) -> ToolResult:
        title = params["title"].replace('"', '\\"')
        start_dt = params["start_datetime"]
        end_dt = params["end_datetime"]
        notes = params.get("notes", "").replace('"', '\\"')
        location = params.get("location", "").replace('"', '\\"')
        cal = params.get("calendar_name", self.default_calendar)
        all_day = params.get("all_day", False)

        props = f'summary:"{title}", start date:(date "{start_dt}"), end date:(date "{end_dt}")'
        if all_day:
            props += ", allday event:true"
        if notes:
            props += f', description:"{notes}"'
        if location:
            props += f', location:"{location}"'

        script = f'''
        tell application "Calendar"
            tell calendar "{cal}"
                make new event with properties {{{props}}}
            end tell
        end tell
        return "Event created: {title} from {start_dt} to {end_dt}"
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)

    async def _modify_event(self, params: dict) -> ToolResult:
        title = params["original_title"].replace('"', '\\"')
        event_date = params["event_date"]

        # Build property updates
        updates = []
        if new_title := params.get("new_title"):
            updates.append(f'set summary of evt to "{new_title.replace(chr(34), chr(92)+chr(34))}"')
        if new_start := params.get("new_start"):
            updates.append(f'set start date of evt to date "{new_start}"')
        if new_end := params.get("new_end"):
            updates.append(f'set end date of evt to date "{new_end}"')
        if new_notes := params.get("new_notes"):
            updates.append(f'set description of evt to "{new_notes.replace(chr(34), chr(92)+chr(34))}"')
        if new_loc := params.get("new_location"):
            updates.append(f'set location of evt to "{new_loc.replace(chr(34), chr(92)+chr(34))}"')

        if not updates:
            return ToolResult(content="No changes specified.", is_error=True)

        update_block = "\n                ".join(updates)

        script = f'''
        set targetDate to date "{event_date}"
        set endOfDay to targetDate + 1 * days
        tell application "Calendar"
            set matchingEvents to (every event of every calendar whose summary is "{title}" and start date ≥ targetDate and start date < endOfDay)
            if (count of matchingEvents) = 0 then
                return "No event found with title '{title}' on {event_date}"
            end if
            set evt to item 1 of matchingEvents
            {update_block}
        end tell
        return "Event updated successfully."
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    async def _search_reminders(self, params: dict) -> ToolResult:
        list_name = params.get("list_name", "")
        include_completed = params.get("include_completed", False)
        keyword = params.get("keyword", "")

        list_filter = f'of list "{list_name}"' if list_name else "of every list"
        completed_filter = "" if include_completed else "whose completed is false"

        script = f'''
        set output to ""
        tell application "Reminders"
            set allReminders to (every reminder {list_filter} {completed_filter})
            repeat with r in allReminders
                set rName to name of r
                set rBody to body of r
                set rDue to due date of r
                set rDone to completed of r
                set output to output & "TITLE: " & rName & linefeed
                if rDue is not missing value then
                    set output to output & "DUE: " & (rDue as string) & linefeed
                end if
                if rBody is not missing value then
                    set output to output & "NOTES: " & rBody & linefeed
                end if
                set output to output & "COMPLETED: " & (rDone as string) & linefeed
                set output to output & "---" & linefeed
            end repeat
        end tell
        return output
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)

        if keyword:
            items = output.split("---")
            items = [i for i in items if keyword.lower() in i.lower()]
            output = "---".join(items)

        if not output.strip():
            output = "No reminders found."

        return ToolResult(content=output)

    async def _create_reminder(self, params: dict) -> ToolResult:
        title = params["title"].replace('"', '\\"')
        list_name = params.get("list_name", self.default_reminder_list)
        notes = params.get("notes", "").replace('"', '\\"')
        due_date = params.get("due_date", "")

        props = f'name:"{title}"'
        if notes:
            props += f', body:"{notes}"'
        if due_date:
            props += f', due date:(date "{due_date}")'

        script = f'''
        tell application "Reminders"
            tell list "{list_name}"
                make new reminder with properties {{{props}}}
            end tell
        end tell
        return "Reminder created: {title}"
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)

    async def _complete_reminder(self, params: dict) -> ToolResult:
        title = params["title"].replace('"', '\\"')
        list_name = params.get("list_name", "")

        list_filter = f'of list "{list_name}"' if list_name else "of every list"

        script = f'''
        tell application "Reminders"
            set matchingReminders to (every reminder {list_filter} whose name is "{title}" and completed is false)
            if (count of matchingReminders) = 0 then
                return "No incomplete reminder found with title '{title}'"
            end if
            set completed of item 1 of matchingReminders to true
        end tell
        return "Reminder completed: {title}"
        '''

        import asyncio
        loop = asyncio.get_event_loop()
        output = await loop.run_in_executor(None, _run_applescript, script)
        return ToolResult(content=output)
