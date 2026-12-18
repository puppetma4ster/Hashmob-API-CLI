# hmob

Command-line client for the [HashMob v2 API](https://hashmob.net/api/v2/documentation).
Browse the catalog, download files, submit found entries, and inspect account data.

| Command | Operation |
| --- | --- |
| `hmob --version` | Show the program version and author. |
| `hmob --init` | Create the per-user configuration and initialize DuckDB. |
| `hmob --update` | Refresh the public catalog and combined indexes in DuckDB. |
| `hmob list` | Browse the local catalog. Use `--mine` to fetch your account's lists directly. |
| `hmob load` | Select files from the local catalog and download them from HashMob. |
| `hmob add` | Submit a local found file to the HashMob queue. |
| `hmob stats` | Show account or list statistics, your profile, or API balance. |

## Installation

Requires Python 3.11 or later and Poetry 2.

```bash
poetry install
poetry run hmob -v
poetry run hmob --init
poetry run hmob --update
poetry run hmob list -l 5
```

Command help and shell completion are available through Typer.

```bash
poetry run hmob -h
poetry run hmob list -h
poetry run hmob load -h
poetry run hmob add -h
poetry run hmob stats -h
poetry run hmob --show-completion
poetry run hmob --install-completion
```

## Configuration

Run `poetry run hmob --init` or `poetry run hmob -I` to create
`~/.hmob/config.yaml` and initialize the DuckDB catalog. Answer `y` to enter a
token with hidden input or `n` to leave the token unset. For an older config,
initialization adds a missing `db-path` field and retains existing values.

With the token left unset, `--init` writes the following configuration.

```yaml
# HashMob API token for authenticated commands. Leave null to prompt.
api-token: null
# DuckDB catalog path. Relative paths start at this config's directory.
db-path: ~/.hmob/catalog.duckdb
# Seconds between file downloads. Set to 0 to skip the delay.
timeout: 10
# Seconds to wait before retrying an interrupted download.
retry: 10
# Retries per file after the initial attempt. Set to 0 for unlimited retries.
max-trys: 0
```

For `add`, `stats`, and `list --mine`, authentication uses an explicit
`--api-token` (`-k`) first, then the quoted `api-token` value from this file,
then a hidden prompt. Set `db-path` to an absolute path, a path starting with
`~`, or a path relative to the configuration directory. To reuse an existing
catalog at a new location, move the database file before invoking HashMob.
Existing configurations use the defaults above for absent download settings.

## Refreshing the local catalog

```bash
poetry run hmob --update
poetry run hmob -u list --official -l 5
```

`--update` (`-u`) refreshes the configured database with the official, user,
and premium catalogs and the public and premium combined left indexes. The first update populates
the database. Subsequent updates replace the previous snapshot, including
removing lists that no longer appear in the API. If an Official, User, or
Premium catalog request fails, the previous snapshot stays available. If a
combined index cannot be refreshed, the CLI warns and reuses any cached entries
for that index.

`list` can run offline against the local catalog. `load` uses that database to
select files, then requests the files from HashMob. Both commands warn if the
last successful refresh was at least 24 hours ago. Put `-u` before the command
to refresh first. Use `-O`, `-U`, or `-P` after `list` or `load` to select Official,
User, or Premium lists. The short form of `--updated` is `-D`.

## Building a wheel

Run `poetry build --format wheel` from the project root to write a wheel to
`dist/`. The local `./build-wheel.sh` helper runs the same build.

With PyInstaller available in the Poetry environment, run
`poetry run pyinstaller hmob.spec` after `poetry install` to build the standalone
`hmob` executable in `dist/`.

## Listing hash lists

```bash
poetry run hmob list
poetry run hmob list --official --user --length 5
poetry run hmob list --premium --name 'audit-202[45]-*' --hashmode 100-1000 -l 100
poetry run hmob list --id 283-17923 --created 2025-01-01..2025-12-31 --recovered 12.5-80
poetry run hmob list --creator 'team-?' --notes '*test*' --columns all --debug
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

Command help lists the short aliases for filter and download options. For example, use
`hmob list -O -n 'audit-*' -m 100-1000 -l 5` or
`hmob load -L -i 7263 -o ./downloads`. The `list` command shows a spinner
while it loads and filters the catalog in an interactive terminal.

| Syntax | Example | Meaning |
| --- | --- | --- |
| Glob | `--name 'audit-202[45]-?*'` | Case-insensitive. `*` matches any number of characters, `?` matches one, `[45]` matches either character, and `[!45]` excludes both. |
| Number or range | `--hashmode 0,100-1000` | Matches a single value or an inclusive range. Use commas to list alternatives. |
| Open numeric range | `-m '*-100'` or `-m '100-*'` | Matches modes up to 100 or from 100 onward, including 100. |
| Percentage | `--recovered 12.5-80` | Matches an inclusive range with decimal points. The recovery percentage is `Found / Total × 100`, rounded to two decimal places. |
| Date | `--updated 2025-01-01..2025-06-30` | Matches a UTC calendar date or an inclusive date range. Use `'2025-01-01..*'` for an open end. |

Repeat a flag to match any of its values. When you filter on multiple fields,
each field must match. A standalone `'*'` leaves a numeric or date field
unrestricted. Quote any expression containing `*` so the shell passes it as written.
The `--hashmode` and `--algorithm` filters also check the algorithm variants
reported by HashMob.

Use `poetry run hmob list --mine` to fetch the authenticated account's own
lists directly from HashMob. The same filters, sorting, and display options apply.

## Downloading files

```bash
poetry run hmob load --left --id 7263
poetry run hmob load --found --left --id 7263 --output-dir ./downloads
poetry run hmob load --left --official --name 'audit-*' --hashmode 100-1000 --debug
poetry run hmob load --left --user --id 283-17923 --output-dir ./downloads
poetry run hmob load --left -n '*.de' --bytes '2000-*'
poetry run hmob load --combined --hashmode 100-1000 --output-dir ./downloads
poetry run hmob load --combined --official --premium --hashmode 100,1000
```

The `load` command downloads files for all matching lists. Use `--found` to
download found files by hash mode, and add `--hashmode` to restrict the
download to specific modes. Use `--left` to download the left file for the
entire list. The filename uses the list's primary hash mode.

For individual lists, `load` skips a requested file when its found or remaining
hash count is known to be zero. Before transferring files, it reports how many
lists matched and how many lists and files were selected. The final summary
shows downloaded and failed lists, including partial downloads, followed by
separate file counts. A list is counted as failed if any requested file fails.

Use `--bytes` (`-B`) to filter the files selected by the catalog query by size
in bytes. Bounds are inclusive, so `'2000-*'` keeps files of at least 2,000
bytes and `'20001-*'` keeps files larger than 20,000 bytes. You can also use
`'2000-20000'` for a closed range or `'*-20000'` for an upper bound.

The CLI checks the size reported by the download response for the selected
files. If the total size is unknown, it counts bytes as they arrive. A file
outside the requested ranges is discarded and counted as skipped by size.

The `--combined` flag downloads server-generated combined left files by hash mode.
It defaults to the public and premium aggregates. Use `--official` or `--premium`
to select those aggregates explicitly. These are the combined left scopes
described in the [HashMob OpenAPI specification](https://hashmob.net/docs/api-v2-docs.json).
Filter combined files with `--hashmode`, `--name`, and `--bytes`, for example
`--name 'combined-premium'`.

Filenames follow the format `<list-name>-<hash-mode>.found` or
`<list-name>-<hash-mode>.left`. The output directory defaults to the current
working directory. The CLI replaces whitespace with hyphens and other invalid
filename characters with underscores.
If multiple lists in a single run would produce the same filename, the CLI
adds numbered suffixes before the extension. For example, the first file is
`Example-List-1000.left`, and the next is `Example-List-1000-2.left`. Both files
go directly into the output directory. The CLI skips existing files, writes
incoming data to a temporary file, and creates a hard link on the same filesystem
once the download is complete.

In an interactive terminal, downloads show a progress bar, the received bytes,
and the average transfer speed. The bar shows a percentage when the file size
is available from the server and animates while the size is unknown. A batch
reuses one live line with a `List N/total` counter. Files from the same list
share a counter position.

In an interactive batch, press `p` to pause, `r` to resume, `s` to discard the
current partial file and continue, or `q` to stop the queue. Completed files
are kept. Key presses take effect at transfer checkpoints, so an outstanding
network read can delay the response.

After a connection interruption, `load` waits `retry` seconds and resumes from
the saved byte offset when HashMob supports byte ranges and confirms the file
version. Otherwise it restarts the file. When the `max-trys` limit is reached,
the CLI reports the failure and continues with the next file.

## Diagnostics and exit codes

Use `--debug` or `-d` to print extra messages to stderr. Only the bracketed
labels `[STATUS]`, `[WARNING]`, `[ERROR]`, and `[SUCCESS]` are color-coded.
Errors use the `[ERROR]` format on stderr, including invalid options, interrupted
commands, and failures during startup. Exit code `1` indicates an operation
failure, including a failed file in a batch. Invalid options return `2`, and
interrupted commands return `130`. A run with zero matches exits successfully.

## Submitting found entries

```bash
poetry run hmob add --file ./results.found --hashmode 1000
poetry run hmob add -f ./results.found -m 1000 -k "$HASHMOB_API_TOKEN" -d
```

The `add` command sends recovered entries to the HashMob submission queue in
one request per file. Use a UTF-8 file with one `hash:plain` or
`hash:salt:plain` entry per line and a single hash mode throughout. Pass that
mode to `--hashmode` as one nonnegative integer. Blank lines are skipped.

In an interactive terminal, the progress bar shows how much of the request
body has been sent. The CLI prints a confirmation after the API accepts
the submission. HashMob processes the queued entries separately.

## Viewing statistics and your profile

```bash
poetry run hmob stats
poetry run hmob stats --id 7263
poetry run hmob stats --profile
poetry run hmob stats --balance
poetry run hmob stats -k "$HASHMOB_API_TOKEN" -d
```

The `stats` command displays the authenticated account's upload statistics by
default. Use `--id` (`-i` or `-id`) for statistics about a specific list,
or `--profile` (`-p`) for selected account details such as display name, account
status, and score. Use `--balance` (`-b`) to show the account's API balance from
the profile's `api_balance` field. Select at most one of these three options.

## Project structure

| Path | Responsibility |
| --- | --- |
| `src/hmob/cli/` | Typer commands, option help, and Rich output |
| `src/hmob/api.py` | HTTP requests and response validation |
| `src/hmob/config.py` | Local YAML configuration and token storage |
| `src/hmob/models.py` | Typed catalog records |
| `src/hmob/filters.py` | Filter parsing and matching |
| `src/hmob/catalog.py` | Catalog search and combined file selection |
| `src/hmob/storage.py` | DuckDB schema, snapshot updates, and catalog queries |
| `src/hmob/downloads.py` | Download jobs and local file storage |
| `src/hmob/exceptions/` | Application error types and CLI error formatting |
| `src/hmob/submissions.py` | Input validation and preparation of submissions |
