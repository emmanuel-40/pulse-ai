from __future__ import annotations

import re

_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
DEFAULT_RECENT_COUNT = 3
MAX_RECENT_COUNT = 5

# Matches requests that are only about recency, e.g. "list recent notes",
# "can you show my last 3 notes?", "newest note please". A topical request like
# "recent notes about fame" does not match, so it still goes through search.
_PURE_RECENT_RE = re.compile(
    r"^\s*(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:(?:list|show|get|give|display|see|fetch)\s+)?(?:(?:me|my|the|all|some)\s+)*"
    r"(?:last|latest|recent|newest)\s*(?:(\d+)|(one|two|three|four|five))?\s*notes?"
    r"(?:\s+please)?\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def recent_notes_count(request: str) -> int | None:
    """Return N when the whole request just asks for the newest N notes."""
    match = _PURE_RECENT_RE.match(request or "")
    if not match:
        return None
    raw = match.group(1) or match.group(2)
    if raw is None:
        return DEFAULT_RECENT_COUNT
    count = int(raw) if raw.isdigit() else _COUNT_WORDS[raw.lower()]
    return max(1, min(count, MAX_RECENT_COUNT))
