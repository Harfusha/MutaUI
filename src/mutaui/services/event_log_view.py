"""Bound the event viewport to complete entries without retaining a second log."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Reversible, Sequence
from dataclasses import dataclass

EVENT_VIEW_BLOCK_LIMIT = 1000


@dataclass(frozen=True, slots=True)
class EventDisplayEntry:
    text: str
    blocks: int


def project_event_entry(text: str, oversized_notice: str) -> EventDisplayEntry:
    # Normalize display paragraph separators only. The original event deque
    # (and its full-text export) is deliberately untouched.
    normalized = (text.replace("\r\n", "\n").replace("\r", "\n")
                  .replace("\u2028", "\n").replace("\u2029", "\n"))
    blocks = normalized.count("\n") + 1
    if blocks <= EVENT_VIEW_BLOCK_LIMIT:
        return EventDisplayEntry(normalized, blocks)
    timestamp, separator, _message = normalized.partition("] ")
    prefix = f"{timestamp}{separator}" if normalized.startswith("[") and separator and "\n" not in timestamp else ""
    return EventDisplayEntry(prefix + oversized_notice, 1)


def project_event_suffix(
    entries: Reversible[str], localize: Callable[[str], str], oversized_notice: str,
) -> list[EventDisplayEntry]:
    """The newest complete contiguous view that fits the existing block cap."""
    suffix: deque[EventDisplayEntry] = deque()
    total = 0
    for original in reversed(entries):
        entry = project_event_entry(localize(original), oversized_notice)
        if total + entry.blocks > EVENT_VIEW_BLOCK_LIMIT:
            break
        suffix.appendleft(entry)
        total += entry.blocks
    return list(suffix)


class EventViewBudget:
    """Only block counts for already displayed entries, not their raw text."""

    def __init__(self, entries: Sequence[EventDisplayEntry] = ()) -> None:
        self.entries = deque(entry.blocks for entry in entries)
        self.total_blocks = sum(self.entries)

    def append(self, entry: EventDisplayEntry, *, retained_before: int, retained_after: int) -> int:
        """Return the number of whole old blocks that must leave the view."""
        removed_blocks = 0
        def drop_oldest() -> None:
            nonlocal removed_blocks
            blocks = self.entries.popleft()
            removed_blocks += blocks
            self.total_blocks -= blocks

        # A deque eviction may affect an entry already excluded by the block
        # cap. Only remove it from the view if that entry was actually shown.
        evicted = max(0, retained_before + 1 - retained_after)
        visible_evicted = max(0, evicted - (retained_before - len(self.entries)))
        for _ in range(min(visible_evicted, len(self.entries))):
            drop_oldest()
        while self.entries and self.total_blocks + entry.blocks > EVENT_VIEW_BLOCK_LIMIT:
            drop_oldest()
        self.entries.append(entry.blocks)
        self.total_blocks += entry.blocks
        return removed_blocks
