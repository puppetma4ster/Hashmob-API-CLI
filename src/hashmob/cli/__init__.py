"""Entry point for the HashMob CLI."""

from pathlib import Path
from typing import Annotated

import httpx
import typer

from ..api import BASE_URL, ApiError, HashMobAPI
from ..catalog import combined_downloads, search
from ..config import ConfigError, config_path, initialize_config
from ..downloads import download_destinations, individual_downloads
from ..filters import ListFilters
from ..models import Category, FileKind
from ..submissions import SubmissionError, prepare_submission
from .options import (
    Algorithms, ApiToken, Created, Creators, Debug, Found, Ids, Left, Modes, Names,
    Notes, Official, Premium, Progress, Recovered, Total, Updated, User,
    Visibility, parse_filters, prompt_api_token, resolve_api_token, selected_categories,
    validate_api_token,
)
from .output import COLUMNS, DEFAULT_COLUMNS, Output, parse_columns, show_stats, show_table

app = typer.Typer(
    help="Browse and download HashMob lists, submit found entries, and view upload statistics.",
    context_settings={"help_option_names": ["-h", "--help"]},
    add_completion=False,
    no_args_is_help=True,
)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    initialize: Annotated[bool, typer.Option(
        "--init", "-I", help="Create ~/.hmob/config.yaml and optionally store an API token.",
    )] = False,
) -> None:
    if not initialize:
        return
    if ctx.invoked_subcommand is not None:
        raise typer.BadParameter("Run --init on its own.", param_hint="--init")
    path = config_path()
    try:
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
        save_token = typer.confirm("Store a HashMob API token in the config file?", default=False, err=True)
        token = validate_api_token(prompt_api_token()) if save_token else None
        initialize_config(path, token)
    except OSError as error:
        if isinstance(error, FileExistsError) and (path.exists() or path.is_symlink()):
            typer.echo(f"Configuration already exists at {path}.")
            return
        Output(False).error(str(error))
        raise typer.Exit(1) from error
    typer.echo(f"Created {path}.")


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
        "--columns", "-c",
        help=f"Select columns, for example id,name,hashmode or all. Available columns are {', '.join(COLUMNS)}.",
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
        with output.loading_lists(), http_client() as client:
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
    found: Annotated[bool, typer.Option("--found", "-f", help="Download found files by hash mode.")] = False,
    left: Annotated[bool, typer.Option("--left", "-L", help="Download left files.")] = False,
    combined: Annotated[bool, typer.Option(
        "--combined", "-c", help="Download combined left files. Filter with --name and --hashmode.",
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
                output.status(f"Requesting {job.path} → {destination}")
                try:
                    with output.transfer("Downloading", job.name) as report:
                        size = job.save(api, destination, report)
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


@app.command("add", no_args_is_help=True)
def add_command(
    file: Annotated[Path, typer.Option(
        "--file", "-f", exists=True, dir_okay=False, readable=True,
        help="UTF-8 file containing found entries, for example ./results.found.",
    )],
    hashmode: Annotated[int, typer.Option(
        "--hashmode", "-m", min=0, help="Hash mode for all entries, for example 1000.",
    )],
    api_token: ApiToken = None,
    debug: Debug = False,
) -> None:
    """Upload a file of recovered entries to the HashMob submission queue.

    \b
    Example
      hashmob add -f ./results.found -m 1000
    """
    output = Output(debug)
    try:
        token = resolve_api_token(api_token)
        output.status(f"Preparing {file.name} for hash mode {hashmode}.")
        with prepare_submission(file, hashmode) as submission, http_client() as client:
            output.status(f"Submitting {submission.count:,} entries.")
            with output.transfer("Uploading", file.name) as report:
                HashMobAPI(client).submit_founds(submission.body, submission.size, token, report)
    except (ApiError, ConfigError, OSError, SubmissionError) as error:
        output.error(str(error))
        raise typer.Exit(1) from error

    typer.echo(f"Submitted {submission.count:,} entries to the HashMob queue.")


@app.command("stats")
def stats_command(api_token: ApiToken = None, debug: Debug = False) -> None:
    """Show upload statistics for the authenticated HashMob account."""
    output = Output(debug)
    try:
        token = resolve_api_token(api_token)
        output.status("Requesting account upload statistics.")
        with http_client() as client:
            stats = HashMobAPI(client).user_stats(token)
    except (ApiError, ConfigError, OSError) as error:
        output.error(str(error))
        raise typer.Exit(1) from error
    show_stats(stats)
    output.success("Loaded account upload statistics.")
