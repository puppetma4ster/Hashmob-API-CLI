"""Entry point for the HashMob CLI."""

from pathlib import Path
from typing import Annotated

import httpx
import typer

from ..api import BASE_URL, ApiError, HashMobAPI
from ..catalog import combined_downloads, search
from ..downloads import download_destinations, individual_downloads
from ..filters import ListFilters
from ..models import Category, FileKind
from .options import (
    Algorithms, Created, Creators, Debug, Found, Ids, Left, Modes, Names,
    Notes, Official, Premium, Progress, Recovered, Total, Updated, User,
    Visibility, parse_filters, selected_categories,
)
from .output import COLUMNS, DEFAULT_COLUMNS, Output, parse_columns, show_table

app = typer.Typer(
    help="Browse HashMob lists and download files through the v2 API.",
    context_settings={"help_option_names": ["-h", "--help"]},
    add_completion=False,
    no_args_is_help=True,
)


def http_client() -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL,
        follow_redirects=True,
        timeout=httpx.Timeout(60.0, connect=10.0),
    )


@app.command("list")
def list_command(
    ids: Ids = None,
    names: Names = None,
    modes: Modes = None,
    algorithms: Algorithms = None,
    found: Found = None,
    left: Left = None,
    total: Total = None,
    progress: Progress = None,
    recovered: Recovered = None,
    visibility: Visibility = None,
    creators: Creators = None,
    notes: Notes = None,
    created: Created = None,
    updated: Updated = None,
    official: Official = False,
    user: User = False,
    premium: Premium = False,
    length: Annotated[int, typer.Option(
        "--length", "--lengh", "-l", min=1,
        help="Maximum number of matches to show, for example -l 5 or --length 100.",
    )] = 50,
    columns: Annotated[str, typer.Option(
        "--columns", help=f"Select columns, for example id,name,hashmode or all. Available columns are {', '.join(COLUMNS)}.",
    )] = DEFAULT_COLUMNS,
    debug: Debug = False,
) -> None:
    """Show the newest matching lists in a table.

    By default, search official, user, and premium lists. Repeated filters
    for the same field accept any match. Filters on different fields must
    all match. Glob matching is case-insensitive.

    \b
    Example
      hashmob list --official --name 'audit-?*' --hashmode 100-1000 -l 5
    """
    filters = parse_filters(
        ids, names, modes, algorithms, found, left, total, progress, recovered,
        visibility, creators, notes, created, updated,
    )
    visible_columns = parse_columns(columns)
    categories = selected_categories(official, user, premium) or tuple(Category)
    output = Output(debug)
    try:
        with http_client() as client:
            items = search(HashMobAPI(client), categories, filters, output.status, output.warning)
    except ApiError as error:
        output.error(str(error))
        raise typer.Exit(1) from error
    visible = items[:length]
    if not items:
        output.warning("No lists match the filters.")
    show_table(visible, visible_columns, len(visible), len(items))
    if items:
        output.success(f"Displayed {len(visible)} of {len(items)} matching lists.")


@app.command("load", no_args_is_help=True)
def load_command(
    ids: Ids = None,
    names: Names = None,
    modes: Modes = None,
    algorithms: Algorithms = None,
    found_count: Found = None,
    left_count: Left = None,
    total: Total = None,
    progress: Progress = None,
    recovered: Recovered = None,
    visibility: Visibility = None,
    creators: Creators = None,
    notes: Notes = None,
    created: Created = None,
    updated: Updated = None,
    official: Official = False,
    user: User = False,
    premium: Premium = False,
    found: Annotated[bool, typer.Option("--found", help="Download found files by hash mode.")] = False,
    left: Annotated[bool, typer.Option("--left", help="Download left files.")] = False,
    combined: Annotated[bool, typer.Option(
        "--combined", help="Download combined left files. Filter with --name and --hashmode.",
    )] = False,
    output_dir: Annotated[Path, typer.Option(
        "--output-dir", "-o", file_okay=False, dir_okay=True,
        help="Destination directory, for example ./downloads. Defaults to the current working directory.",
    )] = Path("."),
    debug: Debug = False,
) -> None:
    """Download files by list ID or select multiple lists with filters.

    By default, search all three catalogs. Combined left downloads default
    to the public and premium aggregates. Quote glob patterns. Ranges
    include both endpoints.

    \b
    Examples
      hashmob load --left --id 7263
      hashmob load --found --user --name 'audit-*' --hashmode 100-1000 -o ./downloads
      hashmob load --combined --official --hashmode 100,1000
    """
    filters = parse_filters(
        ids, names, modes, algorithms, found_count, left_count, total, progress, recovered,
        visibility, creators, notes, created, updated,
    )
    if not (found or left or combined):
        raise typer.BadParameter("Choose --found, --left, or --combined.")
    if combined:
        if found or user:
            raise typer.BadParameter("Combined left files are available for the public, official, and premium scopes.")
        if filters != ListFilters(names=filters.names, modes=filters.modes):
            raise typer.BadParameter("Use --name or --hashmode to filter combined files.")

    categories = selected_categories(official, user, premium)
    output = Output(debug)
    saved = skipped = failed = 0
    try:
        with http_client() as client:
            api = HashMobAPI(client)
            if combined:
                jobs = list(combined_downloads(api, categories, filters, output.status, output.warning))
            else:
                kinds = tuple(kind for kind, active in ((FileKind.FOUND, found), (FileKind.LEFT, left)) if active)
                items = search(api, categories or tuple(Category), filters, output.status, output.warning)
                output.status(f"Found {len(items)} matching lists.")
                jobs = []
                for item in items:
                    if item.modes:
                        jobs.extend(individual_downloads(item, kinds, filters))
                    else:
                        output.error(f"List {item.id} has no valid hash mode.")
                        failed += 1
            targets = list(download_destinations(jobs, output_dir))
            if not targets and not failed:
                output.warning("No files match the filters.")
                return
            output.status(f"Selected {len(targets)} files.")
            for job, destination in targets:
                output.status(f"Downloading {job.path} → {destination}")
                try:
                    size = job.save(api, destination)
                except FileExistsError:
                    output.warning(f"File already exists: {destination}")
                    skipped += 1
                except (ApiError, OSError) as error:
                    output.error(f"{destination}: {error}")
                    failed += 1
                else:
                    output.success(f"Saved {destination} ({size:,} bytes).")
                    saved += 1
    except ApiError as error:
        output.error(str(error))
        raise typer.Exit(1) from error

    summary = f"{saved} saved, {skipped} skipped, {failed} failed."
    if failed:
        output.error(summary)
        raise typer.Exit(1)
    output.success(summary)
