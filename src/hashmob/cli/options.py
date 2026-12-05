"""Typer options and validation shared by both commands."""

from typing import Annotated

import typer

from ..filters import ListFilters, dates, numbers
from ..models import Category

CATEGORY_PANEL = "Categories"
FILTER_PANEL = "Filters (repeatable)"
Ids = Annotated[list[str] | None, typer.Option(
    "--id", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="List ID, for example 7263, 283-17923, or 50,80-120.",
)]
Names = Annotated[list[str] | None, typer.Option(
    "--name", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="List name glob, for example 'audit-202[45]-?*'.",
)]
Modes = Annotated[list[str] | None, typer.Option(
    "--hashmode", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Hash mode or inclusive range, for example 0,100-1000.",
)]
Algorithms = Annotated[list[str] | None, typer.Option(
    "--algorithm", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="Algorithm name glob, for example 'sha?*'.",
)]
Found = Annotated[list[str] | None, typer.Option(
    "--found-count", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Number of recovered hashes, for example 500-5000.",
)]
Left = Annotated[list[str] | None, typer.Option(
    "--left-count", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Number of remaining hashes, for example 1-10000.",
)]
Total = Annotated[list[str] | None, typer.Option(
    "--total", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="Total number of hashes, for example 10000-50000.",
)]
Progress = Annotated[list[str] | None, typer.Option(
    "--progress", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="API processing progress as a percentage, for example 90-100.",
)]
Recovered = Annotated[list[str] | None, typer.Option(
    "--recovered", metavar="PERCENT[-PERCENT]", rich_help_panel=FILTER_PANEL,
    help="Percentage of recovered hashes, for example 12.5-75.",
)]
Visibility = Annotated[list[str] | None, typer.Option(
    "--visibility", metavar="NUMBER[-NUMBER]", rich_help_panel=FILTER_PANEL,
    help="API visibility code, for example 2 for public or 1 for hidden.",
)]
Creators = Annotated[list[str] | None, typer.Option(
    "--creator", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="Creator name glob, for example 'team-?'.",
)]
Notes = Annotated[list[str] | None, typer.Option(
    "--notes", metavar="GLOB", rich_help_panel=FILTER_PANEL,
    help="List notes glob, for example '*test*'.",
)]
Created = Annotated[list[str] | None, typer.Option(
    "--created", metavar="DATE[..DATE]", rich_help_panel=FILTER_PANEL,
    help="Creation date in UTC, for example 2025-01-01..2025-12-31.",
)]
Updated = Annotated[list[str] | None, typer.Option(
    "--updated", metavar="DATE[..DATE]", rich_help_panel=FILTER_PANEL,
    help="Last updated date in UTC, for example 2025-06-01.",
)]
Official = Annotated[bool, typer.Option(
    "--official", rich_help_panel=CATEGORY_PANEL,
    help="Include official lists. Can be combined with other categories.",
)]
User = Annotated[bool, typer.Option(
    "--user", rich_help_panel=CATEGORY_PANEL,
    help="Include lists published by users.",
)]
Premium = Annotated[bool, typer.Option(
    "--premium", rich_help_panel=CATEGORY_PANEL,
    help="Include premium lists. HashMob controls access to the files.",
)]
Debug = Annotated[bool, typer.Option("--debug", help="Print color-coded status messages to stderr.")]


def selected_categories(official: bool, user: bool, premium: bool) -> tuple[Category, ...]:
    return tuple(
        category for category, selected in zip(Category, (official, user, premium), strict=True)
        if selected
    )


def parse_filters(
    ids, names, modes, algorithms, found, left, total, progress, recovered,
    visibility, creators, notes, created, updated,
) -> ListFilters:
    def parse(option, values, parser=numbers, **kwargs):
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
