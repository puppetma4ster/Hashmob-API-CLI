"""Shared filters for listing and selecting downloads."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fnmatch import fnmatchcase
from typing import TypeVar

from hashmob.models import HashList

T = TypeVar("T", int, Decimal, date)  # Types that can bound a filter range.
Range = tuple[T, T]  # Inclusive lower and upper bounds.
INTEGER = r"[0-9]+"  # Pattern for counts, IDs, and hash modes.
DECIMAL = r"[0-9]+(?:\.[0-9]+)?"  # Pattern for percentage filters.


def numbers(values: Sequence[str], *, decimal: bool = False) -> tuple[Range, ...]:
    """Parse repeated option values and use decimal bounds for percentages."""
    pattern = DECIMAL if decimal else INTEGER  # Accepted syntax for each bound.
    convert = Decimal if decimal else int  # Constructor for both parsed bounds.
    result = []  # Validated ranges in option order.
    # Each supplied value may contain several comma-separated alternatives.
    for value in values:
        for part in value.split(","):
            match = re.fullmatch(rf"({pattern})(?:\s*[-–]\s*({pattern}))?", part.strip())
            if not match:
                raise ValueError(f"{part!r} is not a valid number or range")
            lower = convert(match[1])  # Inclusive lower bound.
            upper = convert(match[2]) if match[2] else lower  # A single value is a one-point range.
            if lower > upper:
                raise ValueError(f"Range {part!r} has an end before its start")
            result.append((lower, upper))
    return tuple(result)


def dates(values: Sequence[str]) -> tuple[Range[date], ...]:
    """Parse UTC calendar dates and inclusive ranges delimited by two dots."""
    result = []  # Validated UTC calendar ranges.
    for value in values:
        for part in value.split(","):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:\.\.\d{4}-\d{2}-\d{2})?", part.strip()):
                raise ValueError(f"Expected YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD, got {part!r}")
            lower, _, end = part.strip().partition("..")  # Date strings before parsing.
            start_date = date.fromisoformat(lower)  # Inclusive first day.
            end_date = date.fromisoformat(end) if end else start_date  # Inclusive last day.
            if start_date > end_date:
                raise ValueError(f"Range {part!r} has an end before its start")
            result.append((start_date, end_date))
    return tuple(result)


def in_ranges(value: T | None, ranges: Sequence[Range[T]]) -> bool:
    """Match a value against any inclusive range or accept an unset filter."""
    return not ranges or (value is not None and any(lo <= value <= hi for lo, hi in ranges))


def glob_matches(value: str, patterns: Sequence[str]) -> bool:
    """Match a string against any of the case-insensitive shell globs."""
    return not patterns or any(fnmatchcase(value.casefold(), p.casefold()) for p in patterns)


@dataclass(frozen=True, slots=True)
class ListFilters:
    """Parsed list filters. Within a field, any supplied alternative can match."""

    ids: tuple[Range[int], ...] = ()  # Hashlist ID ranges.
    names: tuple[str, ...] = ()  # List name globs.
    modes: tuple[Range[int], ...] = ()  # Primary and alternative hash mode ranges.
    algorithms: tuple[str, ...] = ()  # Algorithm display name globs.
    found: tuple[Range[int], ...] = ()  # Recovered-hash count ranges.
    left: tuple[Range[int], ...] = ()  # Remaining-hash count ranges.
    total: tuple[Range[int], ...] = ()  # Total-hash count ranges.
    progress: tuple[Range[int], ...] = ()  # Server processing percentage ranges.
    recovered: tuple[Range[Decimal], ...] = ()  # Recovered-hash percentage ranges.
    visibility: tuple[Range[int], ...] = ()  # API visibility code ranges.
    creators: tuple[str, ...] = ()  # Uploader name globs.
    notes: tuple[str, ...] = ()  # List note globs.
    created: tuple[Range[date], ...] = ()  # Creation dates and inclusive UTC ranges.
    updated: tuple[Range[date], ...] = ()  # Last-update dates and inclusive UTC ranges.

    def mode_matches(self, mode: int) -> bool:
        """Check a candidate hash mode against the supplied mode filter."""
        return in_ranges(mode, self.modes)

    def matches(self, item: HashList) -> bool:
        """Apply every supplied field filter to a list record."""
        return (
            in_ranges(item.id, self.ids)
            and glob_matches(item.name, self.names)
            and (not self.modes or any(self.mode_matches(mode) for mode in item.modes))
            and (not self.algorithms or any(
                glob_matches(name, self.algorithms) for name in item.algorithm_names or ("",)
            ))
            and in_ranges(item.found, self.found)
            and in_ranges(item.left, self.left)
            and in_ranges(item.total, self.total)
            and in_ranges(item.progress, self.progress)
            and in_ranges(item.recovered, self.recovered)
            and in_ranges(item.visibility, self.visibility)
            and glob_matches(item.creator, self.creators)
            and glob_matches(item.notes, self.notes)
            and in_ranges(item.created.date() if item.created else None, self.created)
            and in_ranges(item.updated.date() if item.updated else None, self.updated)
        )


def newest_first(items: Iterable[HashList]) -> list[HashList]:
    """Sort list records by creation time and then ID, both descending."""
    oldest = datetime.min.replace(tzinfo=UTC)  # Fallback that places missing dates last.
    return sorted(items, key=lambda item: (item.created or oldest, item.id), reverse=True)
