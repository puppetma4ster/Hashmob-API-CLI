# HashMob CLI

Python CLI for browsing the catalog and downloading files through the [HashMob v2 API](https://hashmob.net/api/v2/documentation).
Typer provides the commands, Rich renders tables and status messages, and HTTPX handles API requests and file downloads.

## Installation

Requires Python 3.11 or later and Poetry 2.

```bash
poetry install
poetry run hashmob -h
poetry run hashmob list -h
poetry run hashmob load -h
```

## Building a wheel

Run `./build-wheel.sh` from the project root. The script uses Poetry to build
the wheel and writes it to `dist/`.

## Listing hash lists

```bash
poetry run hashmob list
poetry run hashmob list --official --user --length 5
poetry run hashmob list --premium --name 'audit-202[45]-*' --hashmode 100-1000 -l 100
poetry run hashmob list --id 283-17923 --created 2025-01-01..2025-12-31 --recovered 12.5-80
poetry run hashmob list --creator 'team-?' --notes '*test*' --columns all --debug
```

The CLI searches official, user, and premium lists by default. You can combine
category flags to search those categories together. The `list` command sorts by
creation time, newest first, and puts records with missing dates last. It breaks
ties by descending ID. Use `--length`, `--lengh`, or `-l` to change the default
limit of 50 matches.

## Filter syntax

Every table column can be filtered. Run `list -h` or `load -h` for the full list
of options. Use `--columns all` to show every column, or select specific columns
with a flag such as `--columns id,name,hashmode`.

| Syntax | Example | Meaning |
| --- | --- | --- |
| Glob | `--name 'audit-202[45]-?*'` | Case-insensitive. `*` matches any number of characters, `?` matches one, `[45]` matches either character, and `[!45]` excludes both. |
| Number or range | `--hashmode 0,100-1000` | Matches a single value or an inclusive range. Use commas to list alternatives. |
| Percentage | `--recovered 12.5-80` | Matches an inclusive range with decimal points. The recovery percentage is `Found / Total × 100`, rounded to two decimal places. |
| Date | `--updated 2025-01-01..2025-06-30` | Matches a UTC calendar date or an inclusive date range. |

Repeat a flag to match any of its values. When you filter on multiple fields,
each field must match. Quote globs so your shell passes them to the CLI.
The `--hashmode` and `--algorithm` filters also check the algorithm variants
reported by HashMob.

## Downloading files

```bash
poetry run hashmob load --left --id 7263
poetry run hashmob load --found --left --id 7263 --output-dir ./downloads
poetry run hashmob load --left --official --name 'audit-*' --hashmode 100-1000 --debug
poetry run hashmob load --left --user --id 283-17923 --output-dir ./downloads
poetry run hashmob load --combined --hashmode 100-1000 --output-dir ./downloads
poetry run hashmob load --combined --official --premium --hashmode 100,1000
```

The `load` command downloads files for all matching lists. Use `--found` to
download found files by hash mode, and add `--hashmode` to restrict the
download to specific modes. Use `--left` to download the left file for the
entire list. The filename uses the list's primary hash mode.

The `--combined` flag downloads server-generated combined left files by hash mode.
It defaults to the public and premium aggregates. Use `--official` or `--premium`
to select those aggregates explicitly. These are the combined left scopes
described in the [HashMob OpenAPI specification](https://hashmob.net/docs/api-v2-docs.json).
Filter combined files with `--hashmode` and `--name`, for example
`--name 'combined-premium'`.

Filenames follow the format `<list-name>-<hash-mode>.found` or
`<list-name>-<hash-mode>.left`. The output directory defaults to the current
working directory. The CLI replaces invalid filename characters with underscores.
If multiple lists in a single run would produce the same filename, the CLI
saves those files in subdirectories named after their list IDs. It skips existing
files, writes incoming data to a temporary file, and creates a hard link on
the same filesystem once the download is complete.

Use `--debug` to print color-coded status, warning, and success messages to stderr.
Errors are always printed. The CLI continues processing files after an individual
download fails and exits with code 1 if any download failed. A run with zero matches
exits successfully.

## Project structure

| Path | Responsibility |
| --- | --- |
| `src/hashmob/cli/` | Typer commands, option help, and Rich output |
| `src/hashmob/api.py` | HTTP requests and response validation |
| `src/hashmob/models.py` | Typed catalog records |
| `src/hashmob/filters.py` | Filter parsing and matching |
| `src/hashmob/catalog.py` | Catalog search and combined file selection |
| `src/hashmob/downloads.py` | Download jobs and local file storage |
