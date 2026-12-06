"""Application exceptions with messages suitable for the terminal."""


class HashMobError(Exception):
    """A HashMob operation failed with a user-facing error."""


class ApiError(HashMobError):
    """An API request or response error."""


class DownloadInterrupted(ApiError):
    """A download was interrupted and can be retried."""


class CatalogError(HashMobError):
    """The local catalog could not be opened or updated."""


class ConfigError(HashMobError):
    """The local configuration cannot be read."""


class SubmissionError(HashMobError):
    """The input file cannot be submitted."""
