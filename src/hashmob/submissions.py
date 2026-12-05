"""Prepare a single-mode HashMob submission from a local found file."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import BinaryIO


class SubmissionError(Exception):
    """The input file cannot be submitted."""


@dataclass(frozen=True, slots=True)
class Submission:
    body: BinaryIO
    size: int
    count: int


@contextmanager
def prepare_submission(path: Path, mode: int) -> Iterator[Submission]:
    # Spooling keeps memory bounded and supplies an exact HTTP Content-Length.
    with SpooledTemporaryFile(max_size=1024 * 1024) as body:
        body.write(f'{{"algorithm":{mode},"founds":['.encode("ascii"))
        count = 0
        try:
            with path.open(encoding="utf-8-sig", newline="") as source:
                for number, line in enumerate(source, start=1):
                    entry = line.rstrip("\r\n")
                    if not entry.strip():
                        continue
                    hash_value, separator, _ = entry.partition(":")
                    if not hash_value.strip() or not separator:
                        raise SubmissionError(
                            f"Line {number} must contain a hash followed by a colon."
                        )
                    if count:
                        body.write(b",")
                    body.write(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
                    count += 1
        except UnicodeDecodeError as error:
            raise SubmissionError("The input file must use UTF-8 encoding.") from error
        if not count:
            raise SubmissionError("The input file has no found entries.")
        body.write(b"]}")
        size = body.tell()
        body.seek(0)
        yield Submission(body, size, count)
