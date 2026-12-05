"""Read and initialize the local HashMob configuration."""

import os
from pathlib import Path

import yaml


class ConfigError(Exception):
    """The local configuration cannot be read."""


def config_path() -> Path:
    return Path.home() / ".hmob" / "config.yaml"


def read_token() -> str | None:
    path = config_path()
    try:
        with path.open(encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except FileNotFoundError:
        return None
    except (UnicodeError, yaml.YAMLError) as error:
        raise ConfigError(f"Invalid YAML in {path}.") from error

    if data is None:
        return None
    if not isinstance(data, dict):
        raise ConfigError(f"Expected a YAML mapping in {path}.")
    token = data.get("api-token")
    if token is not None and not isinstance(token, str):
        raise ConfigError(f"The api-token value in {path} must be a quoted string.")
    return (token or "").strip() or None


def initialize_config(path: Path, token: str | None) -> None:
    contents = yaml.safe_dump({"api-token": token})
    path.parent.mkdir(mode=0o700, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(contents)
