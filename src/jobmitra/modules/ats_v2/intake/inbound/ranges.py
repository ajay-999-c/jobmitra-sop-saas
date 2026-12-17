"""IST inputs and inclusive UTC millisecond intervals for Gmail."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import Problem

DAY = 86_400_000
IST = ZoneInfo("Asia/Kolkata")
REGULAR = ("last24", "since")
RANGED = (*REGULAR, "custom")


def minute(day, clock):
    if not day or not clock:
        raise Problem("Both dates and times are required.")
    value = f"{day} {clock}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", value):
        try:
            local = datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
            return int(local.timestamp()) * 1000
        except ValueError:
            pass
    raise Problem("Enter valid dates and times in IST.")


def bounds(kind, last, now, fields, verify_hours):
    if kind == "retry":
        return None, now
    if kind == "custom":
        start = minute(fields.get("from_date"), fields.get("from_time", "00:00"))
        end = minute(fields.get("to_date"), fields.get("to_time", "23:59"))
        if start >= end:
            raise Problem("Start must be earlier than end.")
        if end > now:
            raise Problem("Future dates and times are not allowed.")
        # Include the entire selected minute, except for the unelapsed part of this minute.
        return start, min(end + 59_999, now)
    if last is not None and last > now:
        raise Problem("System clock is behind the last successful sync. Check the clock.")
    if kind == "since":
        if last is None:
            raise Problem("Run Last 24 Hours first to establish a regular checkpoint.")
        return last, now
    if kind == "last24":
        return now - DAY, now
    if kind == "verify":
        floor = now - verify_hours * 3_600_000
        return max(last or floor, floor), now
    raise Problem("Unknown sync mode.")


def batches(start, end):
    # Keep the exact regular endpoints. Adjacent Gmail searches overlap in
    # epoch seconds, but no internalDate belongs to two processing batches.
    while end - start > DAY:
        yield start, start + DAY - 1
        start += DAY
    yield start, end
