"""Build download jobs and save complete files."""

import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep

from hashmob.api import HashMobAPI, TransferProgress
from hashmob.config import DOWNLOAD_DEFAULTS, DownloadSettings
from hashmob.exceptions import ApiError, DownloadInterrupted
from hashmob.filters import ListFilters
from hashmob.models import FileKind, HashList

INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')  # Path separators and invalid characters.
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.I)  # Reserved stems.


def safe_name(name: str) -> str:
    """Turn a list title into a portable single filename component."""
    name = re.sub(r"\s", "-", name)
    name = INVALID_FILENAME.sub("_", name).strip(".") or "Hashlist"
    if WINDOWS_DEVICE.fullmatch(name.split(".", 1)[0].rstrip()):
        name = f"_{name}"
    # Leave space for the mode and extension while preserving complete UTF-8 characters.
    return name.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip(".")


@dataclass(frozen=True, slots=True)
class Download:
    """An individual or combined file selected for download."""

    name: str  # Display name and filename stem before sanitization.
    mode: int  # Hash mode written into the filename.
    kind: FileKind  # File type and extension.
    path: str  # Relative API path for the file.
    list_id: int | None = None  # Individual list ID used to group file outcomes in the summary.

    @property
    def filename(self) -> str:
        """Return the sanitized filename with its hash mode and extension."""
        return f"{safe_name(self.name)}-{self.mode}.{self.kind}"

    @property
    def list_key(self) -> int | str:
        """Group individual files by list ID and count each combined file separately."""
        return self.list_id if self.list_id is not None else self.path

    def save(
        self, api: HashMobAPI, destination: Path, report: TransferProgress | None = None,
        *, settings: DownloadSettings = DOWNLOAD_DEFAULTS, warn: Callable[[str], None] | None = None,
    ) -> int:
        """Write the API file to destination using the configured retry policy.

        The report callback receives byte counts. The warn callback reports retries.
        """
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None  # Partial file to publish or remove at the end.
        received = 0  # Bytes currently in the partial file and the next retry offset.
        validator = None  # Version identifier corresponding to those bytes.
        retries = 0  # Retry attempts scheduled so far, excluding the initial request.
        try:
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(destination)
            with NamedTemporaryFile(
                dir=destination.parent, prefix=".hashmob-", suffix=".part", delete=False
            ) as output:
                temporary = Path(output.name)
                while True:
                    try:
                        with api.stream(self.path, received, validator) as stream:
                            # A full response invalidates the previously saved prefix.
                            if stream.offset == 0:
                                output.seek(0)
                                output.truncate()
                                received = 0
                            validator = stream.validator
                            if report is not None:
                                report(stream.size, received)
                            for chunk in stream.chunks:
                                received += output.write(chunk)
                                if report is not None:
                                    report(stream.size, received)
                            if stream.size is not None:
                                if received < stream.size:
                                    raise DownloadInterrupted("The download ended before all bytes arrived.")
                                if received > stream.size:
                                    raise ApiError("The download exceeded its declared size.")
                        break
                    except DownloadInterrupted as error:
                        if settings.max_trys and retries >= settings.max_trys:
                            raise ApiError(f"Download failed after {retries} retries. {error}") from error
                        retries += 1
                        if warn is not None:
                            warn(f"Retrying {self.name!r} in {settings.retry}s (retry {retries}) after {error}")
                        sleep(settings.retry)
            # The hard link atomically fails if another process creates the destination.
            os.link(temporary, destination)
            return received
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def individual_downloads(
    item: HashList, kinds: Iterable[FileKind], filters: ListFilters
) -> Iterator[Download]:
    """Build file jobs for item and skip files with a known zero hash count."""
    counts = {FileKind.FOUND: item.found, FileKind.LEFT: item.left}
    for kind in kinds:
        if counts[kind] == 0:
            continue
        if not item.modes:
            raise ApiError(f"List {item.id} has no valid hash mode.")
        if kind == FileKind.LEFT:
            mode = item.modes[0]  # The left file covers the full list and uses its primary mode.
            yield Download(item.name, mode, kind, f"hashlist/{item.id}/left", item.id)
        else:
            for mode in filter(filters.mode_matches, item.modes):
                path = f"hashlist/{item.id}/found/{mode}"  # One found file per matching mode.
                yield Download(item.name, mode, kind, path, item.id)


def download_destinations(
    jobs: Iterable[Download], directory: Path
) -> Iterator[tuple[Download, Path]]:
    """Keep all files in directory and number filenames that would collide."""
    unique: dict[str, Download] = {}  # Download jobs keyed by unique API path.
    for job in jobs:
        unique.setdefault(job.path, job)
    reserved = {job.filename.casefold() for job in unique.values()}  # Protect unsuffixed names.
    next_number: dict[str, int] = {}  # Next available suffix to check for each original name.
    for job in unique.values():
        filename = job.filename
        key = filename.casefold()  # Treat case-only differences as collisions.
        if key in next_number:
            stem, extension = os.path.splitext(filename)
            number = next_number[key]
            filename = f"{stem}-{number}{extension}"
            while filename.casefold() in reserved:
                number += 1
                filename = f"{stem}-{number}{extension}"
            reserved.add(filename.casefold())
            next_number[key] = number + 1
        else:
            next_number[key] = 2
        yield job, directory / filename
