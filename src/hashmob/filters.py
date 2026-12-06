"""Shared filters for listing and selecting downloads."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fnmatch import fnmatchcase
from typing import TypeVar

from hashmob.models import HashList

T = TypeVar("T", int, Decimal, date)
Range = tuple[T, T]
INTEGER = r"[0-9]+"
DECIMAL = r"[0-9]+(?:\.[0-9]+)?"


def numbers(values: Sequence[str], *, decimal: bool = False) -> tuple[Range, ...]:
    """Parse numbers and inclusive ranges separated by commas."""
    pattern = DECIMAL if decimal else INTEGER
    convert = Decimal if decimal else int
    result = []
    for value in values:
        for part in value.split(","):
            match = re.fullmatch(rf"({pattern})(?:\s*[-–]\s*({pattern}))?", part.strip())
            if not match:
                raise ValueError(f"{part!r} is not a valid number or range")
            lower = convert(match[1])
            upper = convert(match[2]) if match[2] else lower
            if lower > upper:
                raise ValueError(f"Range {part!r} has an end before its start")
            result.append((lower, upper))
    return tuple(result)


def dates(values: Sequence[str]) -> tuple[Range[date], ...]:
    """Parse UTC calendar dates and inclusive ranges delimited by two dots."""
    result = []
    for value in values:
        for part in value.split(","):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:\.\.\d{4}-\d{2}-\d{2})?", part.strip()):
                raise ValueError(f"Expected YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD, got {part!r}")
            lower, _, end = part.strip().partition("..")
            start_date = date.fromisoformat(lower)
            end_date = date.fromisoformat(end) if end else start_date
            if start_date > end_date:
                raise ValueError(f"Range {part!r} has an end before its start")
            result.append((start_date, end_date))
    return tuple(result)


def in_ranges(value: T | None, ranges: Sequence[Range[T]]) -> bool:
    return not ranges or (value is not None and any(lo <= value <= hi for lo, hi in ranges))


def glob_matches(value: str, patterns: Sequence[str]) -> bool:
    return not patterns or any(fnmatchcase(value.casefold(), p.casefold()) for p in patterns)


@dataclass(frozen=True, slots=True)
class ListFilters:
    ids: tuple[Range[int], ...] = ()
    names: tuple[str, ...] = ()
    modes: tuple[Range[int], ...] = ()
    algorithms: tuple[str, ...] = ()
    found: tuple[Range[int], ...] = ()
    left: tuple[Range[int], ...] = ()
    total: tuple[Range[int], ...] = ()
    progress: tuple[Range[int], ...] = ()
    recovered: tuple[Range[Decimal], ...] = ()
    visibility: tuple[Range[int], ...] = ()
    creators: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    created: tuple[Range[date], ...] = ()
    updated: tuple[Range[date], ...] = ()

    def mode_matches(self, mode: int) -> bool:
        return in_ranges(mode, self.modes)

    def matches(self, item: HashList) -> bool:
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
    oldest = datetime.min.replace(tzinfo=UTC)
    return sorted(items, key=lambda item: (item.created or oldest, item.id), reverse=True)
