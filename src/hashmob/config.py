"""Read and initialize the local HashMob configuration."""

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from hashmob.exceptions import ConfigError


@dataclass(frozen=True, slots=True)
class DownloadSettings:
    """Delays and retry limits read from YAML."""

    # Seconds between successive file downloads.
    timeout: int = 10
    # Seconds between an interrupted transfer and its next attempt.
    retry: int = 10
    # Retry limit after the initial attempt. Zero allows unlimited retries.
    max_trys: int = 0


# Defaults shared by the config template and existing configs with missing settings.
DOWNLOAD_DEFAULTS = DownloadSettings()
# Catalog file location inserted into new and migrated configs.
DEFAULT_DATABASE_PATH = "~/.hmob/catalog.duckdb"
# The English help text written immediately above each managed YAML field.
FIELD_COMMENTS = {
    "api-token": "HashMob API token for authenticated commands. Leave null to prompt.",
    "db-path": "DuckDB catalog path. Relative paths start at this config's directory.",
    "timeout": "Seconds between file downloads. Set to 0 to skip the delay.",
    "retry": "Seconds to wait before retrying an interrupted download.",
    "max-trys": "Retries per file after the initial attempt. Set to 0 for unlimited retries.",
}


def config_path() -> Path:
    """Locate the per-user configuration file."""
    return Path.home() / ".hmob" / "config.yaml"


def _read_config(path: Path) -> dict:
    """Read the YAML mapping at path and treat a missing or empty file as unset."""
    try:
        # Keep the loader restricted to safe YAML types.
        with path.open(encoding="utf-8") as file:
            data = yaml.safe_load(file)  # Raw YAML value before checking the root type.
    except FileNotFoundError:
        return {}
    except (UnicodeError, yaml.YAMLError) as error:
        raise ConfigError(f"Invalid YAML in {path}.") from error

    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"Expected a YAML mapping in {path}.")
    return data


def read_token() -> str | None:
    """Return the configured API token when it contains a value."""
    # Keep the path for diagnostics and validate the raw YAML token type.
    path = config_path()
    token = _read_config(path).get("api-token")  # Optional configured credential.
    if token is not None and not isinstance(token, str):
        raise ConfigError(f"The api-token value in {path} must be a quoted string.")
    return (token or "").strip() or None


def catalog_path() -> Path:
    """Resolve db-path against the config directory after expanding a leading tilde."""
    # Read the setting once and use its source path in error messages.
    config = config_path()
    data = _read_config(config)  # Configuration mapping that supplies the database path.
    if "db-path" not in data:
        raise ConfigError(f"Set db-path in {config} or run 'hashmob --init' to add the default path.")
    value = data["db-path"]  # Path string as written in YAML.
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConfigError(f"The db-path value in {config} must be a nonempty path string.")
    try:
        path = Path(value).expanduser()  # May still be relative to the config directory.
    except RuntimeError as error:
        raise ConfigError(f"Could not expand the home directory in db-path in {config}.") from error
    return config.parent / path


def read_download_settings() -> DownloadSettings:
    """Resolve delivery settings using defaults for absent keys."""
    # Reuse a single config read for all three settings.
    path = config_path()
    data = _read_config(path)  # Raw settings used for integer validation.

    def setting(key: str, default: int) -> int:
        """Validate a YAML setting by key and return its integer value."""
        value = data.get(key, default)  # Effective value before type and range checks.
        if type(value) is not int or value < 0:
            raise ConfigError(f"The {key} value in {path} must be a nonnegative integer.")
        return value

    return DownloadSettings(
        timeout=setting("timeout", DOWNLOAD_DEFAULTS.timeout),
        retry=setting("retry", DOWNLOAD_DEFAULTS.retry),
        max_trys=setting("max-trys", DOWNLOAD_DEFAULTS.max_trys),
    )


def _format_config(settings: dict) -> str:
    """Serialize a settings mapping and annotate known top-level keys."""
    # Serialize the complete mapping first so YAML handles quoting and aliases.
    serialized = yaml.safe_dump(settings, sort_keys=False)
    lines = []  # Output lines with help comments interleaved.
    for line in serialized.splitlines(keepends=True):
        comment = FIELD_COMMENTS.get(line.partition(":")[0])  # Indented keys do not match.
        if comment is not None:
            lines.append(f"# {comment}\n")
        lines.append(line)
    return "".join(lines)


def initialize_config(path: Path, token: str | None) -> None:
    """Create the config at path with an optional token and documented defaults."""
    contents = _format_config({  # Annotated YAML for the newly created file.
        "api-token": token,
        "db-path": DEFAULT_DATABASE_PATH,
        "timeout": DOWNLOAD_DEFAULTS.timeout,
        "retry": DOWNLOAD_DEFAULTS.retry,
        "max-trys": DOWNLOAD_DEFAULTS.max_trys,
    })
    path.parent.mkdir(mode=0o700, exist_ok=True)
    # Exclusive creation protects an existing config and sets private permissions.
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(contents)


def add_database_path(path: Path) -> bool:
    """Add the default path to an older config and report whether it was updated."""
    data = _read_config(path)  # Existing settings to carry over.
    if "db-path" in data:
        return False

    data["db-path"] = DEFAULT_DATABASE_PATH
    target = path.resolve(strict=True)  # Resolve symlinks before the atomic replacement.
    temporary = None  # Track the replacement file for cleanup on failure.
    try:
        # Publish updates atomically and keep the replacement file private.
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, prefix=".config-", delete=False
        ) as file:
            temporary = Path(file.name)
            file.write(_format_config(data))
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True
