"""Read and initialize the local HashMob configuration."""

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from hashmob.exceptions import ConfigError


@dataclass(frozen=True, slots=True)
class DownloadSettings:
    timeout: int = 10
    retry: int = 10
    max_trys: int = 0


DOWNLOAD_DEFAULTS = DownloadSettings()
DEFAULT_DATABASE_PATH = "~/.hmob/catalog.duckdb"


def config_path() -> Path:
    return Path.home() / ".hmob" / "config.yaml"


def _read_config(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as file:
            data = yaml.safe_load(file)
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
    path = config_path()
    token = _read_config(path).get("api-token")
    if token is not None and not isinstance(token, str):
        raise ConfigError(f"The api-token value in {path} must be a quoted string.")
    return (token or "").strip() or None


def catalog_path() -> Path:
    config = config_path()
    data = _read_config(config)
    if "db-path" not in data:
        raise ConfigError(f"Set db-path in {config} or run 'hashmob --init' to add the default path.")
    value = data["db-path"]
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConfigError(f"The db-path value in {config} must be a nonempty path string.")
    try:
        path = Path(value).expanduser()
    except RuntimeError as error:
        raise ConfigError(f"Could not expand the home directory in db-path in {config}.") from error
    return config.parent / path


def read_download_settings() -> DownloadSettings:
    path = config_path()
    data = _read_config(path)

    def setting(key: str, default: int) -> int:
        value = data.get(key, default)
        if type(value) is not int or value < 0:
            raise ConfigError(f"The {key} value in {path} must be a nonnegative integer.")
        return value

    return DownloadSettings(
        timeout=setting("timeout", DOWNLOAD_DEFAULTS.timeout),
        retry=setting("retry", DOWNLOAD_DEFAULTS.retry),
        max_trys=setting("max-trys", DOWNLOAD_DEFAULTS.max_trys),
    )


def initialize_config(path: Path, token: str | None) -> None:
    contents = yaml.safe_dump({
        "api-token": token,
        "db-path": DEFAULT_DATABASE_PATH,
        "timeout": DOWNLOAD_DEFAULTS.timeout,
        "retry": DOWNLOAD_DEFAULTS.retry,
        "max-trys": DOWNLOAD_DEFAULTS.max_trys,
    }, sort_keys=False)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(contents)


def add_database_path(path: Path) -> bool:
    """Add the default path to an older config that lacks the field."""
    data = _read_config(path)
    if "db-path" in data:
        return False

    data["db-path"] = DEFAULT_DATABASE_PATH
    target = path.resolve(strict=True)
    temporary = None
    try:
        # Publish updates atomically and keep the replacement file private.
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, prefix=".config-", delete=False
        ) as file:
            temporary = Path(file.name)
            yaml.safe_dump(data, file, sort_keys=False)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True
