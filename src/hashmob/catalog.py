"""Catalog search and selection of server-generated combined left files."""

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from duckdb import DuckDBPyConnection

from hashmob.api import HashMobAPI
from hashmob.downloads import Download
from hashmob.exceptions import ApiError
from hashmob.filters import ListFilters, glob_matches, newest_first
from hashmob.models import Category, FileKind, HashList
from hashmob.storage import read_combined_modes, read_official_modes, replace_catalog

# Map names shown in the CLI to the corresponding API index endpoints.
COMBINED_SOURCES = {
    "combined": "combined_left",
    "combined-premium": "combined_left_premium",
}


def refresh_catalog(
    api: HashMobAPI,
    warn: Callable[[str], None],
    path: Path,
) -> None:
    """Fetch catalogs through api and publish their snapshot at path."""
    lists = [item for category in Category for item in api.catalog(category, warn)]  # Public snapshot rows.
    combined = {}  # Only refreshed indexes are passed to storage for replacement.
    for endpoint in COMBINED_SOURCES.values():
        try:
            combined[endpoint] = api.combined_modes(endpoint)
        except ApiError as error:
            warn(f"Could not refresh the {endpoint} index. Any cached entries will be reused. {error}")
    replace_catalog(lists, combined, path=path)


def search(items: Iterable[HashList], filters: ListFilters) -> list[HashList]:
    """Return records that match all active filters, ordered newest first."""
    return newest_first(item for item in items if filters.matches(item))


def combined_downloads(
    connection: DuckDBPyConnection,
    categories: tuple[Category, ...],
    filters: ListFilters,
    status: Callable[[str], None],
) -> Iterator[Download]:
    """Choose combined downloads from cached modes for the selected categories."""
    sources = []  # Display name and endpoint pairs selected for this command.
    if not categories:
        sources.extend(COMBINED_SOURCES.items())
    if Category.PREMIUM in categories:
        sources.append(("combined-premium", COMBINED_SOURCES["combined-premium"]))
    for name, endpoint in sources:
        if glob_matches(name, filters.names):
            status(f"Reading hash modes for {name} …")
            for mode in sorted(read_combined_modes(connection, endpoint)):
                if filters.mode_matches(mode):
                    yield Download(name, mode, FileKind.LEFT, f"downloads/{endpoint}/{mode}")

    name = "combined-official"  # Display name used for filtering and naming these files.
    if Category.OFFICIAL in categories and glob_matches(name, filters.names):
        status("Looking up hash modes for combined-official …")
        # Derive official modes from the official catalog and the public combined index.
        modes = read_official_modes(connection) & read_combined_modes(connection, COMBINED_SOURCES["combined"])
        for mode in sorted(modes):
            if filters.mode_matches(mode):
                yield Download(name, mode, FileKind.LEFT, f"downloads/official_combined_left/{mode}")
