# Changelog

## 0.2.5

- Renamed the command, Python package, wheel, and standalone executable to `hmob`.
- Added `hmob --version` (`-v`) to display the version and author.

## 0.2.0 (Unreleased)

Changes recorded on 2026-12-06.

### Added

- `hashmob --update` (`-u`) refreshes a local DuckDB snapshot of the Official,
  User, and Premium catalogs and the combined left indexes. A failure in a
  main catalog request preserves the previous snapshot.
- `hashmob --init` now initializes the catalog database and adds a missing
  `db-path` to older configurations. The default is `~/.hmob/catalog.duckdb`.
  The setting accepts absolute paths, home-relative paths, and paths relative
  to the configuration directory.
- `list --mine` (`-M`) fetches lists uploaded by the authenticated account and
  supports the existing list filters, sorting, and column selection.
- `stats --id LIST_ID` (`-i` or `-id`) shows statistics for a specific list.
  `stats --profile` (`-p`) displays selected account details while keeping API
  and account-linking keys out of the output.
- `timeout` and `retry` configure the delays between downloads and before
  retrying interrupted transfers. Both default to 10 seconds. `max-trys`
  limits retries per file and defaults to `0` for unlimited retries.

### Changed

- Standard `list` queries and file selection for `load` use the DuckDB catalog.
  Both commands warn on stderr when the last successful refresh is at least
  24 hours old.
- Interrupted downloads resume when HashMob supports byte ranges and the
  file version can be verified. Otherwise the file restarts from the beginning.
  After the retry limit is reached, the CLI reports the failure and continues
  with the next file.
- Centralized CLI errors in the `exceptions` package. Invalid arguments,
  startup failures, cancellations, and runtime failures use the `[ERROR]`
  format on stderr. Unexpected exceptions are reported without a traceback.
- Added DuckDB to the Poetry dependencies and updated the CLI entry point to
  cover startup errors for both `hashmob` and `python -m hashmob`.

### Fixed

- Read Combined Left indexes with a `combined_left_files` array and `mode`
  fields, as well as arrays and indexes keyed by hash mode. If an index refresh fails,
  `--update` still refreshes the list catalogs and retains any cached modes
  for that index.

### Upgrade

Run `hashmob --init` to add the catalog setting and initialize the database.
Then run `hashmob --update` to populate it before using `list` or `load`.

## 0.1.0 — 2026-12-06

Earlier changes from the same day, already included in the `v0.1.0` tag
or its release packaging.

- Added `add` for submitting found files by hash mode, with an upload progress
  display, and `stats` for viewing the account's upload statistics.
- Added `hashmob --init` for creating `~/.hmob/config.yaml`. Authenticated
  commands accept an explicit token, use a configured token, or prompt with
  hidden input.
- Added short aliases to list and download options, and enabled shell completion.
- Added an interactive list spinner and download progress with transferred
  size, percentage when available, and average speed.
- Standardized console labels as `[STATUS]`, `[WARNING]`, `[ERROR]`, and
  `[SUCCESS]`, with color applied to the labels.
- Replaced whitespace in download filenames with hyphens.
- Updated the PyInstaller configuration for shell completion and added the
  standalone executable to the release artifacts.
