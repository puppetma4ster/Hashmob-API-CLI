"""Entry point for the hmob CLI."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import httpx
import typer

from hmob import VERSION_BANNER
from hmob.api import BASE_URL, HashMobAPI
from hmob.catalog import combined_downloads, refresh_catalog, search
from hmob.config import add_database_path, catalog_path, config_path, initialize_config, read_download_settings
from hmob.downloads import download_destinations, individual_downloads
from hmob.exceptions import ApiError, DownloadQueueStopped, DownloadSizeMismatch, DownloadSkipped
from hmob.exceptions.cli import ErrorHandlingGroup
from hmob.filters import ListFilters, numbers
from hmob.models import Category, FileKind, api_int
from hmob.storage import initialize_catalog, last_refresh, open_catalog, read_lists
from hmob.submissions import prepare_submission
from hmob.cli.controls import download_controls
from hmob.cli.options import (
    Algorithms, ApiToken, Created, Creators, Debug, Found, Ids, Left, Modes, Names,
    Notes, Official, Premium, Progress, Recovered, Total, Updated, User,
    Visibility, parse_filters, prompt_api_token, resolve_api_token, selected_categories,
    validate_api_token,
)
from hmob.cli.output import COLUMNS, DEFAULT_COLUMNS, Output, parse_columns, show_profile, show_stats, show_table

# Root Typer application used by the console script and module entry point.
app = typer.Typer(
    cls=ErrorHandlingGroup,
    help="Browse and download HashMob lists, submit found entries, and view upload statistics.",
    context_settings={"help_option_names": ["-h", "--help"]},
    add_completion=True,
    no_args_is_help=True,
)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    initialize: Annotated[bool, typer.Option(
        "--init", "-I", help="Create the local catalog and config, with an optional API token.",
    )] = False,
    update: Annotated[bool, typer.Option(
        "--update", "-u", help="Refresh the local catalog before running an optional command.",
    )] = False,
    version: Annotated[bool, typer.Option(
        "--version", "-v", help="Show the installed program version and exit.",
    )] = False,
) -> None:
    if version:
        typer.echo(VERSION_BANNER)
        raise typer.Exit()
    # ctx identifies a chained command. The flags select setup or a catalog refresh.
    if initialize and (ctx.invoked_subcommand is not None or update):
        raise typer.BadParameter("Run --init on its own.", param_hint="--init")
    if initialize:
        initialize_workspace()
    if update:
        path = catalog_path()  # Resolve the snapshot target before making HTTP requests.
        output = Output(False)  # Refresh warnings are shown even without debug logging.
        with output.loading_lists("Refreshing the local catalog…"), http_client() as client:
            refresh_catalog(HashMobAPI(client), lambda message: output.warning(message, always=True), path)
        typer.echo(f"Updated {path}.", err=ctx.invoked_subcommand is not None)


def initialize_workspace() -> None:
    """Create or upgrade the YAML config and initialize the configured catalog."""
    path = config_path()  # Per-user YAML file, kept if it already exists.
    if not (path.exists() or path.is_symlink()):
        # The answer controls whether to prompt for a token before writing the config.
        save_token = typer.confirm("Store a HashMob API token in the config file?", default=False, err=True)
        token = validate_api_token(prompt_api_token()) if save_token else None  # Optional saved key.
        try:
            initialize_config(path, token)
        except FileExistsError:
            if not (path.exists() or path.is_symlink()):
                raise
            typer.echo(f"Configuration already exists at {path}.")
        else:
            typer.echo(f"Created {path}.")
    else:
        typer.echo(f"Configuration already exists at {path}.")
    if add_database_path(path):
        typer.echo(f"Added db-path to {path}.")
    database = catalog_path()  # Resolved DuckDB path from the completed config.
    initialize_catalog(database)
    typer.echo(f"Local catalog is ready at {database}.")


def warn_catalog_age(refreshed_at: datetime | None, output: Output) -> None:
    """Warn when the recorded successful refresh is absent or at least 24 hours old."""
    if refreshed_at is None:
        output.warning("The local catalog is empty. Run 'hmob --update' to populate it.", always=True)
    elif datetime.now(UTC) - refreshed_at >= timedelta(hours=24):
        output.warning(
            "The local catalog is at least 24 hours old. Run 'hmob --update' to refresh it.",
            always=True,
        )


def http_client() -> httpx.Client:
    """Create a client with the API base URL and shared HTTP time limits."""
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
    mine: Annotated[bool, typer.Option(
        "--mine", "-M", help="Fetch lists uploaded by the authenticated HashMob account.",
    )] = False,
    api_token: ApiToken = None,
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
    all match. Quote '*' to leave a range bound open, as in --hashmode '*-100'.
    Glob matching is case-insensitive. Use --mine to look up
    your account's lists directly, with an API token.

    \b
    Example
      hmob list --official --name 'audit-?*' --hashmode 100-1000 -l 5
    """
    # Options are defined in cli.options. Convert the raw filters to typed ranges and globs.
    filters = parse_filters(
        ids, names, modes, algorithms, found, left, total, progress, recovered,
        visibility, creators, notes, created, updated,
    )
    visible_columns = parse_columns(columns)  # Column definitions in display order.
    categories = selected_categories(official, user, premium) or tuple(Category)  # Sources to include.
    output = Output(debug)  # Console output and optional debug messages for this invocation.
    if mine:
        token = resolve_api_token(api_token)  # Key for the authenticated catalog request.
        with output.loading_lists(), http_client() as client:
            uploads = HashMobAPI(client).user_hashlists(token, output.warning)  # Account list records.
            items = search((item for item in uploads if item.category in categories), filters)
    else:
        with output.loading_lists(), open_catalog() as connection:
            warn_catalog_age(last_refresh(connection), output)
            items = search(read_lists(connection, categories), filters)  # Filtered and sorted local records.
    visible = items[:length]  # Apply the row limit after filtering and sorting all matches.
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
        "--combined", "-c", help="Download combined left files. Filter with --name, --hashmode, and --bytes.",
    )] = False,
    sizes: Annotated[list[str] | None, typer.Option(
        "--bytes", "-B", metavar="RANGE",
        help="Keep files in the specified byte ranges after catalog filtering. For example, '2000-*' or '*-20000'.",
    )] = None,
    output_dir: Annotated[Path, typer.Option(
        "--output-dir", "-o", file_okay=False, dir_okay=True,
        help="Destination directory, for example ./downloads. Defaults to the current working directory.",
    )] = Path("."),
    debug: Debug = False,
) -> None:
    """Download files by list ID or select multiple lists with filters.

    By default, search all three catalogs. Combined left downloads default
    to the public and premium aggregates. Quote glob patterns. Ranges
    include both endpoints. Use '*' for an open bound, as in --hashmode '100-*'.
    In an interactive batch, press p to pause, r to resume, s to skip, or q to stop.

    \b
    Examples
      hmob load --left --id 7263
      hmob load --found --user --name 'audit-*' --hashmode 100-1000 -o ./downloads
      hmob load --combined --official --hashmode 100,1000
    """
    # Use the same typed metadata filters as list to build the download selection.
    filters = parse_filters(
        ids, names, modes, algorithms, found_count, left_count, total, progress, recovered,
        visibility, creators, notes, created, updated,
    )
    try:
        byte_ranges = numbers(sizes or ())
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--bytes") from error
    if not (found or left or combined):
        raise typer.BadParameter("Choose --found, --left, or --combined.")
    if combined:
        if found or user:
            raise typer.BadParameter("Combined left files are available for the public, official, and premium scopes.")
        if filters != ListFilters(names=filters.names, modes=filters.modes):
            raise typer.BadParameter("Use --name, --hashmode, or --bytes to filter combined files.")

    categories = selected_categories(official, user, premium)  # Empty means the command defaults.
    output = Output(debug)  # Status and progress renderer for this batch.
    saved = skipped = failed = 0  # File outcome counts for the final summary.
    skipped_by_size = 0  # Files rejected by the byte filter during transfer.
    skipped_by_user = 0  # Transfers discarded with the keyboard shortcut.
    stopped = False  # The user ended the queue early.
    saved_lists: set[int | str] = set()  # Lists with at least one newly saved file.
    failed_lists: set[int | str] = set()  # Lists with a failed job or invalid metadata.
    planning_errors: list[str] = []  # Selection errors to report after the match count.
    selection_status: list[str] = []  # Debug messages collected before printing the match count.
    settings = read_download_settings()  # Wait and retry rules applied to each file.
    with open_catalog() as connection:
        refreshed_at = last_refresh(connection)
        if combined:
            jobs = list(combined_downloads(connection, categories, filters, selection_status.append))
            matched = len(jobs)  # Each combined file is a separate list.
        else:
            # Include each requested file type when expanding the matching lists.
            kinds = tuple(kind for kind, active in ((FileKind.FOUND, found), (FileKind.LEFT, left)) if active)
            items = search(read_lists(connection, categories or tuple(Category)), filters)  # Matching lists.
            matched = len({item.id for item in items})  # A list can appear in more than one category.
            jobs = []  # Individual files derived from the matching lists and requested kinds.
            for item in items:
                try:
                    jobs.extend(individual_downloads(item, kinds, filters))
                except ApiError as error:
                    planning_errors.append(str(error))
                    failed_lists.add(item.id)
    # Resolve filenames and release the database connection before transferring files.
    targets = list(download_destinations(jobs, output_dir))
    positions = {
        key: index for index, key in enumerate(dict.fromkeys(job.list_key for job, _ in targets), start=1)
    }
    selected = len(positions)  # Multiple files from the same list share one queue position.
    typer.echo(f"Matched lists: {matched}. Selected lists: {selected}. Selected files: {len(targets)}.")
    warn_catalog_age(refreshed_at, output)
    for message in selection_status:
        output.status(message)
    for message in planning_errors:
        output.error(message)
    if targets:
        batch = len(targets) > 1
        interactive = batch and output.stderr.is_terminal
        with (
            download_controls(interactive) as controls,
            output.download_progress(batch) as queue,
            http_client() as client,
        ):
            if controls.read_keys is not None:
                typer.echo("Download controls: p pause, r resume, s skip file, q quit queue.", err=True)
            api = HashMobAPI(client)  # Transport reused across the download batch.
            started_download = False  # Delay applies only after the first actual download starts.
            for job, destination in targets:
                if destination.exists() or destination.is_symlink():
                    output.warning(f"File already exists: {destination}")
                    skipped += 1
                    continue
                action = f"List {positions[job.list_key]}/{selected} Downloading" if batch else "Downloading"
                try:
                    with output.transfer(action, job.name, queue=queue, batch=batch, controls=controls) as report:
                        if started_download and settings.timeout:
                            output.status(f"Waiting {settings.timeout}s before the next download.")
                            controls.wait(settings.timeout)
                        controls.checkpoint()
                        started_download = True
                        output.status(f"Requesting {job.path} → {destination}")
                        size = job.save(
                            api, destination, report, settings=settings,
                            warn=output.warning, byte_ranges=byte_ranges,
                            checkpoint=controls.checkpoint if interactive else None, wait=controls.wait,
                        )
                except DownloadSkipped:
                    skipped_by_user += 1
                    output.status(f"Skipped {destination.name} at your request.")
                except DownloadQueueStopped:
                    stopped = True
                    break
                except DownloadSizeMismatch as error:
                    output.status(f"Skipped {destination.name}. {error}")
                    skipped_by_size += 1
                except FileExistsError:
                    output.warning(f"File already exists: {destination}")
                    skipped += 1
                except (ApiError, OSError) as error:
                    output.error(f"{destination}: {error}")
                    failed += 1
                    failed_lists.add(job.list_key)
                else:
                    output.success(f"Saved {destination} ({size:,} bytes).")
                    saved += 1
                    saved_lists.add(job.list_key)

    typer.echo(
        f"Download summary: {matched} matched lists, {len(saved_lists - failed_lists)} downloaded, "
        f"{len(failed_lists)} failed ({len(saved_lists & failed_lists)} partially downloaded)."
    )
    size_summary = f", {skipped_by_size} skipped by size" if byte_ranges else ""
    user_summary = f", {skipped_by_user} skipped by user" if skipped_by_user else ""
    typer.echo(f"Files: {saved} downloaded, {failed} failed, {skipped} already present{size_summary}{user_summary}.")
    if stopped:
        raise typer.Exit(130)
    if failed_lists:
        raise typer.Exit(1)


@app.command("add", no_args_is_help=True)
def add_command(
    file: Annotated[Path, typer.Option(
        "--file", "-f", exists=True, dir_okay=False, readable=True,
        help="UTF-8 file containing found entries, for example ./results.found.",
    )],
    hashmode: Annotated[int, typer.Option(
        "--hashmode", "-m", min=0, help="One nonnegative integer hash mode for all entries, for example 1000.",
    )],
    api_token: ApiToken = None,
    debug: Debug = False,
) -> None:
    """Upload a file of recovered entries to the HashMob submission queue.

    \b
    Example
      hmob add -f ./results.found -m 1000
    """
    output = Output(debug)  # Status and upload progress for this submission.
    token = resolve_api_token(api_token)  # Key used for the submission request.
    output.status(f"Preparing {file.name} for hash mode {hashmode}.")
    with prepare_submission(file, hashmode) as submission, http_client() as client:
        output.status(f"Submitting {submission.count:,} entries.")
        with output.transfer("Uploading", file.name) as report:
            HashMobAPI(client).submit_founds(submission.body, submission.size, token, report)

    typer.echo(f"Submitted {submission.count:,} entries to the HashMob queue.")


@app.command("stats")
def stats_command(
    list_id: Annotated[int | None, typer.Option(
        "--id", "-i", "-id", min=1, help="Show statistics for a list ID, for example 7263.",
    )] = None,
    profile: Annotated[bool, typer.Option(
        "--profile", "-p", help="Show the authenticated account's profile.",
    )] = False,
    balance: Annotated[bool, typer.Option(
        "--balance", "-b", help="Show the authenticated account's API balance.",
    )] = False,
    api_token: ApiToken = None,
    debug: Debug = False,
) -> None:
    """Show upload statistics, list statistics, your profile, or your API balance."""
    if sum((list_id is not None, profile, balance)) > 1:
        raise typer.BadParameter("Choose one of --id, --profile, or --balance.")
    output = Output(debug)  # Status messages for the selected stats view.
    token = resolve_api_token(api_token)  # Key shared by all authenticated stats requests.
    with http_client() as client:
        api = HashMobAPI(client)  # Account or list endpoint client.
        if balance:
            output.status("Requesting account API balance.")
            value = api_int(api.user_profile(token).get("api_balance"))  # Validated API balance to display.
            if value is None or value < 0:
                raise ApiError("HashMob did not return a valid API balance.")
            show_stats({"API balance": value}, title="HashMob API balance")
        elif profile:
            output.status("Requesting account profile.")
            show_profile(api.user_profile(token))
        elif list_id is not None:
            output.status(f"Requesting statistics for list {list_id}.")
            show_stats(
                api.hashlist_stats(list_id, token),
                title=f"HashMob statistics for list {list_id}",
                empty_message="No statistics available for this list.",
            )
        else:
            output.status("Requesting account upload statistics.")
            show_stats(api.user_stats(token))
    output.success("Loaded the requested data.")
