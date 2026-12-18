"""Rich tables on stdout and status messages and progress on stderr."""

import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from time import monotonic

import typer
from rich import filesize
from rich.console import Console
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn
from rich.table import Column as RichColumn, Table
from rich.text import Text

from hmob.api import TransferProgress
from hmob.cli.controls import DownloadControls
from hmob.exceptions.cli import report_error
from hmob.models import HashList


class Output:
    """Render diagnostics and progress separately from command results."""

    def __init__(self, debug: bool):
        self.debug = debug  # Opt-in switch for detailed diagnostics.
        self.stderr = Console(stderr=True)  # Keep stdout available for tables and results.

    def _message(self, label: str, message: str, style: str) -> None:
        """Write a diagnostic with the selected style applied to the bracketed label."""
        text = Text()  # Rich text keeps the message body in the terminal default style.
        text.append(f"[{label}]", style=f"bold {style}")
        text.append(f" {message}")
        self.stderr.print(text)

    def loading_lists(self, message: str = "Loading lists…"):
        """Return a spinner context for interactive terminals."""
        if self.stderr.is_terminal:
            return self.stderr.status(message, spinner="line")
        return nullcontext()

    def _progress(self) -> Progress:
        """Create the shared layout for transfer progress."""
        return Progress(
            TextColumn(
                "{task.description}", markup=False,
                table_column=RichColumn(ratio=1, no_wrap=True, overflow="ellipsis"),
            ),
            BarColumn(bar_width=20),
            TextColumn("{task.fields[percent]:>4}"),
            DownloadColumn(),
            TextColumn("{task.fields[speed]}"),
            console=self.stderr,
            expand=True,
            transient=True,
        )

    def download_progress(self, batch: bool):
        """Use one live progress bar for an interactive download queue."""
        if batch and self.stderr.is_terminal:
            return self._progress()
        return nullcontext()

    @contextmanager
    def transfer(
        self, action: str, name: str, *, queue: Progress | None = None,
        batch: bool = False, controls: DownloadControls | None = None,
    ) -> Iterator[TransferProgress | None]:
        """Display a file transfer, optionally reusing the queue's live bar."""
        description = f"{action} [{name}]"  # Label shown next to the progress bar.
        if not self.stderr.is_terminal:
            if not batch:
                self.stderr.print(Text(description))
            yield None
            return

        progress = queue if queue is not None else self._progress()
        task = progress.add_task(description, total=None, percent="--%", speed="—")  # Rich task ID.
        started = monotonic()  # Monotonic start time for the average speed.
        transferred = 0  # Latest byte count, used to finalize the display.

        def report(total: int | None, completed: int) -> None:
            """Update the transfer display with the latest known sizes."""
            nonlocal transferred
            transferred = completed
            percent = "--%" if total is None else f"{min(100, 100 * completed // (total or 1))}%"
            elapsed = monotonic() - started  # Seconds since the transfer began.
            speed = f"{filesize.decimal(int(completed / elapsed))}/s" if elapsed > 0 else "—"
            progress.update(task, total=total, completed=completed, percent=percent, speed=speed)

        def show_pause(paused: bool) -> None:
            label = f"[PAUSED] {description}" if paused else description
            progress.update(task, description=label, refresh=True)

        if controls is not None:
            controls.show_pause = show_pause
        try:
            with nullcontext() if queue is not None else progress:
                yield report
            # A completed transfer gives the exact size even without Content-Length.
            progress.update(task, total=transferred, percent="100%")
            if queue is None:
                self.stderr.print(progress.get_renderable())
        finally:
            if controls is not None:
                controls.show_pause = None
            progress.remove_task(task)

    def status(self, message: str) -> None:
        """Emit an informational message in debug mode."""
        if self.debug:
            self._message("STATUS", message, "cyan")

    def warning(self, message: str, *, always: bool = False) -> None:
        """Emit a warning in debug mode or when explicitly requested."""
        if self.debug or always:
            self._message("WARNING", message, "yellow")

    def success(self, message: str) -> None:
        """Emit a success message in debug mode."""
        if self.debug:
            self._message("SUCCESS", message, "green")

    def error(self, message: str) -> None:
        """Emit an error through the central CLI formatter."""
        report_error(message, self.stderr)


def timestamp(value: datetime | None) -> str | None:
    """Format an optional UTC timestamp for the catalog table."""
    return value.isoformat(sep=" ", timespec="seconds").replace("+00:00", "Z") if value else None


@dataclass(frozen=True)
class Column:
    """Definition of one optional list table column."""

    label: str  # Table heading.
    value: Callable[[HashList], object]  # Getter for a cell from a list record.
    numeric: bool = False  # Right-align columns containing numbers.


COLUMNS = {  # Available column keys exposed by --columns.
    "id": Column("ID", lambda row: row.id, numeric=True),
    "category": Column("Category", lambda row: row.category),
    "name": Column("Name", lambda row: row.name),
    "hashmode": Column("Hash Mode", lambda row: ", ".join(map(str, row.modes)), numeric=True),
    "algorithm": Column("Algorithm", lambda row: ", ".join(row.algorithm_names)),
    "found": Column("Found", lambda row: row.found, numeric=True),
    "left": Column("Left", lambda row: row.left, numeric=True),
    "total": Column("Total", lambda row: row.total, numeric=True),
    "recovered": Column("Found %", lambda row: row.recovered, numeric=True),
    "progress": Column("Progress %", lambda row: row.progress, numeric=True),
    "visibility": Column("Visibility", lambda row: row.visibility, numeric=True),
    "creator": Column("Creator", lambda row: row.creator),
    "created": Column("Created", lambda row: timestamp(row.created)),
    "updated": Column("Updated", lambda row: timestamp(row.updated)),
    "notes": Column("Notes", lambda row: row.notes),
}
DEFAULT_COLUMNS = "id,category,name,hashmode,found,total,recovered,created"  # Default column order.


def parse_columns(value: str) -> list[Column]:
    """Resolve the column option, preserving the requested order."""
    if value.strip().casefold() == "all":
        return list(COLUMNS.values())
    names = dict.fromkeys(part.strip().casefold() for part in value.split(","))  # Unique normalized keys.
    try:
        return [COLUMNS[name] for name in names]
    except KeyError as error:
        raise typer.BadParameter(f"Unknown column {error.args[0]!r}", param_hint="--columns") from error


def show_table(items: Iterable[HashList], columns: list[Column], count: int, total: int) -> None:
    """Render list items with the chosen columns and visible and total match counts."""
    table = Table(header_style="bold cyan", caption=f"{count} of {total} matches")
    for column in columns:
        table.add_column(
            column.label, justify="right" if column.numeric else "left", overflow="fold"
        )
    for row in items:
        values = (column.value(row) for column in columns)  # Cell values in display order.
        table.add_row(*(Text("–" if value is None or value == "" else str(value)) for value in values))
    Console().print(table)


def statistic_rows(data: dict[str, object], parent: str = "") -> Iterator[tuple[str, str]]:
    """Flatten nested statistics into rows labeled with their parent field path."""
    for key, value in data.items():
        label = f"{parent} / {key}" if parent else key  # Field name with its full nesting path.
        if isinstance(value, dict) and value:
            yield from statistic_rows(value, label)
        else:
            display = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            yield label, display


def show_stats(
    stats: dict[str, object], *, title: str = "HashMob upload statistics",
    empty_message: str = "No upload statistics available.", label: str = "Statistic",
) -> None:
    """Print stats on stdout using the requested title, field heading, and empty message."""
    console = Console()  # Result output, separate from stderr diagnostics.
    if not stats:
        console.print(empty_message)
        return
    table = Table(label, "Value", title=title, header_style="bold cyan", min_width=len(title))
    for label, value in statistic_rows(stats):
        table.add_row(Text(label), Text(value))
    console.print(table)


def show_profile(profile: dict[str, object]) -> None:
    """Render selected scalar account fields without exposing tokens or linking keys."""
    fields = {  # Allowed profile keys and their display labels.
        "id": "User ID",
        "display_name": "Display name",
        "email": "Email",
        "status": "Account status",
        "score": "Score",
        "patreon_rank": "Patreon rank",
        "api_balance": "API balance",
        "anonymous": "Anonymous submissions",
        "locale": "Language",
        "created_at": "Created",
        "updated_at": "Updated",
    }
    # Render only the documented profile fields selected for display.
    visible = {
        label: profile[key] for key, label in fields.items()
        if isinstance(profile.get(key), (str, int, float, bool))
    }
    show_stats(visible, title="HashMob account profile", empty_message="No profile details available.", label="Field")
