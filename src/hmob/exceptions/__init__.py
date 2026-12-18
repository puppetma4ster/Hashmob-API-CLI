"""Application exceptions with messages suitable for the terminal."""


class HashMobError(Exception):
    """A HashMob operation failed with a user-facing error."""


class ApiError(HashMobError):
    """An API request or response error."""


class DownloadInterrupted(ApiError):
    """A download was interrupted and can be retried."""


class DownloadSizeMismatch(HashMobError):
    """A selected file falls outside the requested byte ranges."""

    def __init__(self, size: int, *, at_least: bool = False) -> None:
        qualifier = "at least " if at_least else ""
        super().__init__(f"File size is outside the requested range ({qualifier}{size:,} bytes).")


class DownloadSkipped(Exception):
    """The user skipped the current file."""


class DownloadQueueStopped(Exception):
    """The user requested that the batch stop."""


class CatalogError(HashMobError):
    """The local catalog could not be opened or updated."""


class ConfigError(HashMobError):
    """The local configuration cannot be read."""


class SubmissionError(HashMobError):
    """The input file cannot be submitted."""
