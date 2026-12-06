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

INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.I)


def safe_name(name: str) -> str:
    name = re.sub(r"\s", "-", name)
    name = INVALID_FILENAME.sub("_", name).strip(".") or "Hashlist"
    if WINDOWS_DEVICE.fullmatch(name.split(".", 1)[0].rstrip()):
        name = f"_{name}"
    return name.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip(".")


@dataclass(frozen=True, slots=True)
class Download:
    name: str
    mode: int
    kind: FileKind
    path: str
    list_id: int | None = None

    @property
    def filename(self) -> str:
        return f"{safe_name(self.name)}-{self.mode}.{self.kind}"

    def save(
        self, api: HashMobAPI, destination: Path, report: TransferProgress | None = None,
        *, settings: DownloadSettings = DOWNLOAD_DEFAULTS, warn: Callable[[str], None] | None = None,
    ) -> int:
        """Publish the file after the stream completes successfully."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        received = 0
        validator = None
        retries = 0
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
    for kind in kinds:
        if kind == FileKind.LEFT:
            mode = item.modes[0]
            yield Download(item.name, mode, kind, f"hashlist/{item.id}/left", item.id)
        else:
            for mode in filter(filters.mode_matches, item.modes):
                path = f"hashlist/{item.id}/found/{mode}"
                yield Download(item.name, mode, kind, path, item.id)


def download_destinations(
    jobs: Iterable[Download], directory: Path
) -> Iterator[tuple[Download, Path]]:
    """Keep unique filenames and use ID subdirectories for collisions."""
    unique: dict[str, Download] = {}
    for job in jobs:
        unique.setdefault(job.path, job)
    counts: dict[str, int] = {}
    for job in unique.values():
        key = job.filename.casefold()
        counts[key] = counts.get(key, 0) + 1
    for job in unique.values():
        folder = directory
        if counts[job.filename.casefold()] > 1 and job.list_id is not None:
            folder /= str(job.list_id)
        yield job, folder / job.filename
