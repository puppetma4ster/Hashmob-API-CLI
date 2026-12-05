"""Catalog search and selection of server-generated combined left files."""

from collections.abc import Callable, Iterable, Iterator

from .api import HashMobAPI
from .downloads import Download
from .filters import ListFilters, glob_matches, newest_first
from .models import Category, FileKind, HashList


def search(
    api: HashMobAPI,
    categories: Iterable[Category],
    filters: ListFilters,
    status: Callable[[str], None],
    warn: Callable[[str], None],
) -> list[HashList]:
    selected = []
    for category in categories:
        status(f"Reading the {category} catalog …")
        count = 0
        for item in api.catalog(category, warn):
            count += 1
            if filters.matches(item):
                selected.append(item)
        status(f"{category}: {count} lists read.")
    return newest_first(selected)


def combined_downloads(
    api: HashMobAPI,
    categories: tuple[Category, ...],
    filters: ListFilters,
    status: Callable[[str], None],
    warn: Callable[[str], None],
) -> Iterator[Download]:
    sources = []
    if not categories:
        sources.extend((
            ("combined", "combined_left"),
            ("combined-premium", "combined_left_premium"),
        ))
    if Category.PREMIUM in categories:
        sources.append(("combined-premium", "combined_left_premium"))
    for name, endpoint in sources:
        if glob_matches(name, filters.names):
            status(f"Reading hash modes for {name} …")
            for mode in sorted(api.combined_modes(endpoint)):
                if filters.mode_matches(mode):
                    yield Download(name, mode, FileKind.LEFT, f"downloads/{endpoint}/{mode}")

    name = "combined-official"
    if Category.OFFICIAL in categories and glob_matches(name, filters.names):
        status("Looking up hash modes for combined-official …")
        # Derive official modes from the official catalog and the public combined index.
        official_modes = {
            item.hashmode for item in api.catalog(Category.OFFICIAL, warn)
            if item.hashmode is not None
        }
        modes = official_modes & api.combined_modes("combined_left")
        for mode in sorted(modes):
            if filters.mode_matches(mode):
                yield Download(name, mode, FileKind.LEFT, f"downloads/official_combined_left/{mode}")
