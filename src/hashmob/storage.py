"""DuckDB storage for local catalog snapshots."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path

import duckdb

from hashmob.config import catalog_path
from hashmob.exceptions import CatalogError
from hashmob.models import Algorithm, Category, HashList

# Catalog records, combined mode indexes, and the last successful refresh timestamp.
SCHEMA = """
CREATE TABLE IF NOT EXISTS hashlists (
    id BIGINT NOT NULL,
    category VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    hashmode BIGINT,
    algorithm VARCHAR NOT NULL,
    algorithms STRUCT(name VARCHAR, mode BIGINT)[] NOT NULL,
    found BIGINT,
    total BIGINT,
    progress BIGINT,
    visibility BIGINT,
    created TIMESTAMP,
    updated TIMESTAMP,
    creator VARCHAR NOT NULL,
    notes VARCHAR NOT NULL,
    PRIMARY KEY (id, category)
);
CREATE TABLE IF NOT EXISTS combined_modes (
    endpoint VARCHAR NOT NULL,
    hashmode BIGINT NOT NULL,
    PRIMARY KEY (endpoint, hashmode)
);
CREATE TABLE IF NOT EXISTS catalog_state (
    singleton BOOLEAN PRIMARY KEY CHECK (singleton),
    refreshed_at TIMESTAMP NOT NULL
);
"""

# Shared column order for snapshot writes and conversion back to HashList fields.
LIST_FIELDS = (
    "id", "category", "name", "hashmode", "algorithm", "algorithms", "found",
    "total", "progress", "visibility", "created", "updated", "creator", "notes",
)


@contextmanager
def open_catalog(
    *, writable: bool = False, path: Path | None = None,
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open the configured catalog or an explicitly supplied path in the requested mode."""
    path = path if path is not None else catalog_path()  # Effective database location.
    if writable:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not path.exists():
        raise CatalogError("The local catalog does not exist. Run 'hashmob --update' to create it.")
    try:
        with duckdb.connect(str(path), read_only=not writable) as connection:
            yield connection
    except duckdb.Error as error:
        raise CatalogError(f"Local catalog database error: {error}") from error


def initialize_catalog(path: Path) -> None:
    """Create missing catalog tables at path."""
    with open_catalog(writable=True, path=path) as connection:
        connection.execute(SCHEMA)


def replace_catalog(
    lists: Iterable[HashList], combined: dict[str, set[int]], *, path: Path | None = None,
) -> None:
    """Replace list records and successful combined indexes in one transaction."""
    with open_catalog(writable=True, path=path) as connection:
        connection.execute(SCHEMA)
        connection.execute("BEGIN")
        connection.execute("DELETE FROM hashlists; DELETE FROM catalog_state")
        fields = ", ".join(LIST_FIELDS)  # Target column names for the INSERT.
        source_fields = ", ".join(f"row_data.{field}" for field in LIST_FIELDS)  # Struct projections.
        rows = iter(lists)  # Consume catalog records in bounded batches.
        while batch := list(islice(rows, 1_000)):  # Next set of model records to insert.
            records = []  # Current batch converted to structs DuckDB can insert.
            for item in batch:
                record = asdict(item)  # Convert model fields and nested algorithms to plain data.
                record["category"] = item.category.value
                # Catalog timestamps are stored as UTC without a timezone extension.
                for field in ("created", "updated"):
                    if record[field] is not None:
                        record[field] = record[field].astimezone(UTC).replace(tzinfo=None)
                records.append(record)
            connection.execute(
                f"INSERT INTO hashlists ({fields}) SELECT {source_fields} "
                "FROM UNNEST(?) AS input(row_data) ON CONFLICT DO NOTHING",
                [records],
            )
        # Replace each successfully fetched index, including successful empty indexes.
        for endpoint, modes in combined.items():
            connection.execute("DELETE FROM combined_modes WHERE endpoint = ?", [endpoint])
            if modes:
                connection.execute(
                    "INSERT INTO combined_modes SELECT ?, UNNEST(?::BIGINT[])",
                    [endpoint, sorted(modes)],
                )
        connection.execute(
            "INSERT INTO catalog_state VALUES (true, ?)",
            [datetime.now(UTC).replace(tzinfo=None)],
        )
        connection.commit()


def last_refresh(connection: duckdb.DuckDBPyConnection) -> datetime | None:
    """Return the UTC timestamp of the last successful snapshot refresh."""
    row = connection.execute("SELECT refreshed_at FROM catalog_state").fetchone()  # Optional singleton row.
    return row[0].replace(tzinfo=UTC) if row else None


def read_lists(
    connection: duckdb.DuckDBPyConnection, categories: Iterable[Category],
) -> Iterator[HashList]:
    """Read the selected categories from connection and restore typed list records."""
    fields = ", ".join(LIST_FIELDS)  # Column order used to unpack each result row.
    rows = connection.execute(  # List rows restricted to the requested sources.
        f"SELECT {fields} FROM hashlists WHERE category IN (SELECT UNNEST(?::VARCHAR[]))",
        [[category.value for category in categories]],
    ).fetchall()
    for row in rows:
        data = dict(zip(LIST_FIELDS, row, strict=True))  # Named fields for HashList construction.
        data["category"] = Category(data["category"])
        data["algorithms"] = tuple(Algorithm(**value) for value in data["algorithms"])
        for field in ("created", "updated"):
            if data[field] is not None:
                data[field] = data[field].replace(tzinfo=UTC)
        yield HashList(**data)


def read_combined_modes(connection: duckdb.DuckDBPyConnection, endpoint: str) -> set[int]:
    """Read the cached hash modes for a specific combined index endpoint."""
    rows = connection.execute(  # Single-column mode rows for the selected index.
        "SELECT hashmode FROM combined_modes WHERE endpoint = ?", [endpoint]
    ).fetchall()
    return {mode for (mode,) in rows}


def read_official_modes(connection: duckdb.DuckDBPyConnection) -> set[int]:
    """Read the distinct primary modes present in the official catalog."""
    rows = connection.execute(  # Single-column mode rows from the official catalog.
        "SELECT DISTINCT hashmode FROM hashlists WHERE category = ? AND hashmode IS NOT NULL",
        [Category.OFFICIAL.value],
    ).fetchall()
    return {mode for (mode,) in rows}
