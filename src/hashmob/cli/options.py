"""Typer options and validation shared by both commands."""

from typing import Annotated

import typer

from hashmob.config import read_token
from hashmob.filters import ListFilters, dates, numbers
from hashmob.models import Category

CATEGORY_PANEL = "Categories"  # Help group for catalog source flags.
FILTER_PANEL = "Filters (repeatable)"  # Help group for the shared list and load filters.

# Each alias binds a value type, short and long flags, and help text to a CLI parameter.
Ids = Annotated[list[str] | None, typer.Option(
    "--id", "-i", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="List ID, for example 7263, 283-17923, or 50,80-120.",
)]
Names = Annotated[list[str] | None, typer.Option(
    "--name", "-n", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="List name glob, for example 'audit-202[45]-?*'.",
)]
Modes = Annotated[list[str] | None, typer.Option(
    "--hashmode", "-m", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Hash mode or inclusive range, for example 0,100-1000, '*-100', or '100-*'.",
)]
Algorithms = Annotated[list[str] | None, typer.Option(
    "--algorithm", "-a", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="Algorithm name glob, for example 'sha?*'.",
)]
Found = Annotated[list[str] | None, typer.Option(
    "--found-count", "-F", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Number of recovered hashes, for example 500-5000.",
)]
Left = Annotated[list[str] | None, typer.Option(
    "--left-count", "-R", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Number of remaining hashes, for example 1-10000.",
)]
Total = Annotated[list[str] | None, typer.Option(
    "--total", "-t", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Total number of hashes, for example 10000-50000.",
)]
Progress = Annotated[list[str] | None, typer.Option(
    "--progress", "-g", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="API processing progress as a percentage, for example 90-100.",
)]
Recovered = Annotated[list[str] | None, typer.Option(
    "--recovered", "-r", metavar="PERCENT[-PERCENT]", rich_help_panel=FILTER_PANEL,
    help="Percentage of recovered hashes, for example 12.5-75.",
)]
Visibility = Annotated[list[str] | None, typer.Option(
    "--visibility", "-v", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="API visibility code, for example 2 for public or 1 for hidden.",
)]
Creators = Annotated[list[str] | None, typer.Option(
    "--creator", "-A", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="Creator name glob, for example 'team-?'.",
)]
Notes = Annotated[list[str] | None, typer.Option(
    "--notes", "-N", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="List notes glob, for example '*test*'.",
)]
Created = Annotated[list[str] | None, typer.Option(
    "--created", "-C", metavar="DATE[..DATE]", rich_help_panel=FILTER_PANEL,
    help="Creation date in UTC, for example 2025-01-01..2025-12-31.",
)]
Updated = Annotated[list[str] | None, typer.Option(
    "--updated", "-D", metavar="DATE[..DATE]", rich_help_panel=FILTER_PANEL,
    help="Last updated date in UTC, for example 2025-06-01.",
)]
Official = Annotated[bool, typer.Option(
    "--official", "-O", rich_help_panel=CATEGORY_PANEL,
    help="Include official lists. Can be combined with other categories.",
)]
User = Annotated[bool, typer.Option(
    "--user", "-U", rich_help_panel=CATEGORY_PANEL,
    help="Include lists published by users.",
)]
Premium = Annotated[bool, typer.Option(
    "--premium", "-P", rich_help_panel=CATEGORY_PANEL,
    help="Include premium lists. HashMob controls access to the files.",
)]
Debug = Annotated[bool, typer.Option(
    "--debug", "-d", help="Print status messages with color-coded labels to stderr.",
)]
ApiToken = Annotated[str | None, typer.Option(
    "--api-token", "-k",
    help="HashMob API token. Defaults to ~/.hmob/config.yaml or a hidden prompt.",
)]


def prompt_api_token() -> str:
    """Read a token from the console without echoing the typed value."""
    return typer.prompt("HashMob API token", hide_input=True, err=True)


def validate_api_token(token: str) -> str:
    """Trim surrounding whitespace and validate the value for an HTTP header."""
    token = token.strip()
    if not token or any(not 33 <= ord(character) <= 126 for character in token):
        raise typer.BadParameter("Enter a nonempty API token without spaces.", param_hint="--api-token")
    return token


def resolve_api_token(option: str | None) -> str:
    """Use the explicit option first, then the config, then a hidden prompt."""
    token = option if option is not None else read_token()  # Token before interactive fallback.
    return validate_api_token(token if token is not None else prompt_api_token())


def selected_categories(official: bool, user: bool, premium: bool) -> tuple[Category, ...]:
    """Map the three category switches to the corresponding catalog sources."""
    return tuple(
        category for category, selected in zip(Category, (official, user, premium), strict=True)
        if selected
    )


def parse_filters(
    ids, names, modes, algorithms, found, left, total, progress, recovered,
    visibility, creators, notes, created, updated,
) -> ListFilters:
    """Convert the raw API metadata flags defined above into model filters."""
    def parse(option, values, parser=numbers, **kwargs):
        """Parse the values using parser and label validation errors with the option name."""
        try:
            return parser(values or (), **kwargs)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint=option) from error

    return ListFilters(
        ids=parse("--id", ids),
        names=tuple(names or ()),
        modes=parse("--hashmode", modes),
        algorithms=tuple(algorithms or ()),
        found=parse("--found-count", found),
        left=parse("--left-count", left),
        total=parse("--total", total),
        progress=parse("--progress", progress),
        recovered=parse("--recovered", recovered, decimal=True),
        visibility=parse("--visibility", visibility),
        creators=tuple(creators or ()),
        notes=tuple(notes or ()),
        created=parse("--created", created, dates),
        updated=parse("--updated", updated, dates),
    )
