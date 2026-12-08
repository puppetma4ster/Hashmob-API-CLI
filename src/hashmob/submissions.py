"""Prepare a single-mode HashMob submission from a local found file."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import BinaryIO

from hashmob.exceptions import SubmissionError


@dataclass(frozen=True, slots=True)
class Submission:
    """Prepared request body and the metadata needed to submit it."""

    body: BinaryIO  # UTF-8 JSON request body, positioned at the start.
    size: int  # Serialized byte count used for HTTP framing.
    count: int  # Number of submitted entries after omitting blank lines.


@contextmanager
def prepare_submission(path: Path, mode: int) -> Iterator[Submission]:
    """Read a local found file and prepare one request for the given mode."""
    # Spooling keeps memory bounded and supplies an exact HTTP Content-Length.
    with SpooledTemporaryFile(max_size=1024 * 1024) as body:
        body.write(f'{{"algorithm":{mode},"founds":['.encode("ascii"))
        count = 0  # Valid entries encoded so far.
        try:
            with path.open(encoding="utf-8-sig", newline="") as source:
                for number, line in enumerate(source, start=1):
                    entry = line.rstrip("\r\n")  # Keep all text except the line ending.
                    if not entry.strip():
                        continue
                    hash_value, separator, _ = entry.partition(":")  # Check the minimum entry structure.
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
        size = body.tell()  # Exact JSON size before rewinding for the API client.
        body.seek(0)
        yield Submission(body, size, count)
