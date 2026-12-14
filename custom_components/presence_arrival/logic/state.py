"""Keeping Journeys, timers and learning across restarts: plain data in, plain data out.

Everything the logic remembers is turned into JSON-safe values (times as ISO text,
gaps as seconds) and back, so the Home Assistant layer can hand it to its storage.
"""

from datetime import date, datetime, timedelta
from typing import Any


def encode(value: Any) -> Any:
    """Turn times, gaps and dates inside `value` into tagged JSON-safe values."""
    if isinstance(value, datetime):
        return {"$dt": value.isoformat()}
    if isinstance(value, date):
        return {"$date": value.isoformat()}
    if isinstance(value, timedelta):
        return {"$td": value.total_seconds()}
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [encode(v) for v in value]
    return value


def decode(value: Any) -> Any:
    """Undo `encode`; tuples come back as lists."""
    if isinstance(value, dict):
        if set(value) == {"$dt"}:
            return datetime.fromisoformat(value["$dt"])
        if set(value) == {"$date"}:
            return date.fromisoformat(value["$date"])
        if set(value) == {"$td"}:
            return timedelta(seconds=value["$td"])
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value
