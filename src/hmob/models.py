"""Typed catalog records from the HashMob API."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum


class Category(StrEnum):
    """Source of a list in the public or authenticated catalog."""

    OFFICIAL = "official"
    USER = "user"
    PREMIUM = "premium"

    @classmethod
    def from_list_flags(cls, data: dict) -> "Category":
        """Infer the category from the flags on a row in the account catalog."""
        if data.get("premium") in (True, "1"):
            return cls.PREMIUM
        if data.get("official") in (True, "1"):
            return cls.OFFICIAL
        return cls.USER


class FileKind(StrEnum):
    """Download type and matching filename extension."""

    FOUND = "found"
    LEFT = "left"


def api_int(value: object) -> int | None:
    """Normalize integer metadata, which the API can send as a string."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def api_date(value: object) -> datetime | None:
    """Normalize an optional API timestamp to a timezone-aware UTC datetime."""
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value)  # Parsed timestamp before UTC conversion.
        except ValueError:
            return None
        return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)
    return None


def api_text(value: object) -> str:
    """Use empty text for absent or non-string API values."""
    return value if isinstance(value, str) else ""


@dataclass(frozen=True, slots=True)
class Algorithm:
    """Alternative algorithm reported for a hash list."""

    name: str  # Display name used by the algorithm filter and table.
    mode: int | None  # Numeric hash mode used to select found files.


@dataclass(frozen=True, slots=True)
class HashList:
    """List metadata shared by API decoding, catalog storage, and the CLI."""

    id: int  # Server identifier used in individual download URLs.
    category: Category  # Catalog source shown in the Category column.
    name: str  # List title used for display, filtering, and filenames.
    hashmode: int | None  # Primary algorithm number supplied by the list.
    algorithm: str  # Primary algorithm display name.
    algorithms: tuple[Algorithm, ...]  # Alternative algorithms in API order.
    found: int | None  # Number of recovered hashes.
    total: int | None  # Total hashes reported for the list.
    progress: int | None  # Server-side processing percentage.
    visibility: int | None  # Numeric API visibility code.
    created: datetime | None  # UTC creation timestamp used for default sorting.
    updated: datetime | None  # UTC timestamp of the last server-side change.
    creator: str  # Account name displayed for the uploader.
    notes: str  # Optional explanatory text supplied with the list.

    @classmethod
    def from_api(cls, data: dict, category: Category) -> "HashList":
        """Decode a raw list record for the given source category."""
        # A usable list needs an identifier and a title even when other fields are absent.
        list_id = api_int(data.get("id"))
        name = data.get("name")
        if list_id is None or list_id < 1 or not isinstance(name, str) or not name.strip():
            raise ValueError("Missing or invalid ID or name")
        variants = data.get("algorithms")  # Optional raw algorithm records.
        # Keep valid variant objects even when the API omits their hash mode.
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
        """Return the number of remaining hashes when both counts are available."""
        if self.total is None or self.found is None:
            return None
        return max(0, self.total - self.found)

    @property
    def recovered(self) -> Decimal | None:
        """Return the recovered percentage rounded to two decimal places."""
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
        """Return unique display names in primary-then-variant order."""
        return tuple(dict.fromkeys(
            name for name in (self.algorithm, *(item.name for item in self.algorithms)) if name
        ))
