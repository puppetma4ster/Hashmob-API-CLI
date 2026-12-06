"""Typed catalog records from the HashMob API."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum


class Category(StrEnum):
    OFFICIAL = "official"
    USER = "user"
    PREMIUM = "premium"

    @classmethod
    def from_list_flags(cls, data: dict) -> "Category":
        if data.get("premium") in (True, "1"):
            return cls.PREMIUM
        if data.get("official") in (True, "1"):
            return cls.OFFICIAL
        return cls.USER


class FileKind(StrEnum):
    FOUND = "found"
    LEFT = "left"


def api_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def api_date(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value)
        except ValueError:
            return None
        return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)
    return None


def api_text(value: object) -> str:
    return value if isinstance(value, str) else ""


@dataclass(frozen=True, slots=True)
class Algorithm:
    name: str
    mode: int | None


@dataclass(frozen=True, slots=True)
class HashList:
    id: int
    category: Category
    name: str
    hashmode: int | None
    algorithm: str
    algorithms: tuple[Algorithm, ...]
    found: int | None
    total: int | None
    progress: int | None
    visibility: int | None
    created: datetime | None
    updated: datetime | None
    creator: str
    notes: str

    @classmethod
    def from_api(cls, data: dict, category: Category) -> "HashList":
        list_id = api_int(data.get("id"))
        name = data.get("name")
        if list_id is None or list_id < 1 or not isinstance(name, str) or not name.strip():
            raise ValueError("Missing or invalid ID or name")
        variants = data.get("algorithms")
        algorithms = tuple(
            Algorithm(api_text(item.get("algorithm")), api_int(item.get("hash_type")))
            for item in variants
            if isinstance(item, dict)
        ) if isinstance(variants, list) else ()
        return cls(
            id=list_id,
            category=category,
            name=name,
            hashmode=api_int(data.get("hash_type")),
            algorithm=api_text(data.get("algorithm")),
            algorithms=algorithms,
            found=api_int(data.get("found_hashes")),
            total=api_int(data.get("total_hashes")),
            progress=api_int(data.get("progress")),
            visibility=api_int(data.get("visibility")),
            created=api_date(data.get("created_at")),
            updated=api_date(data.get("updated_at")),
            creator=api_text(data.get("creator_name")),
            notes=api_text(data.get("notes")),
        )

    @property
    def left(self) -> int | None:
        if self.total is None or self.found is None:
            return None
        return max(0, self.total - self.found)

    @property
    def recovered(self) -> Decimal | None:
        if not self.total or self.found is None:
            return None
        return (Decimal(100 * self.found) / self.total).quantize(Decimal("0.01"))

    @property
    def modes(self) -> tuple[int, ...]:
        """Return the primary hash mode followed by the variants in API order."""
        modes = (self.hashmode, *(variant.mode for variant in self.algorithms))
        return tuple(dict.fromkeys(mode for mode in modes if mode is not None and mode >= 0))

    @property
    def algorithm_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(
            name for name in (self.algorithm, *(item.name for item in self.algorithms)) if name
        ))
