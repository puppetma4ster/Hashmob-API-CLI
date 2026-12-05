"""HTTP transport and catalog decoding for the HashMob v2 API."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import BinaryIO

import httpx

from .models import Category, HashList, api_int

BASE_URL = "https://hashmob.net/api/v2/"
TransferProgress = Callable[[int | None, int], None]


class ApiError(Exception):
    """An API request or response error."""


@dataclass(frozen=True, slots=True)
class DownloadStream:
    chunks: Iterator[bytes]
    size: int | None


def _http_error(path: str, error: httpx.HTTPError) -> ApiError:
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        hint = ""
        if response.status_code in (401, 403):
            hint = " (HashMob denied access)"
        elif response.status_code == 429:
            hint = " (HashMob rate limit reached)"
        return ApiError(f"{path}: HTTP {response.status_code}{hint}")
    return ApiError(f"{path}: {error or type(error).__name__}")


class HashMobAPI:
    """Read catalogs and transfer files through the HashMob API."""

    def __init__(self, client: httpx.Client):
        self.client = client

    def _json_array(self, path: str) -> list:
        try:
            response = self.client.get(path, headers={"Accept": "application/json"})
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
        try:
            data = response.json()
        except ValueError as error:
            raise ApiError(f"{path}: API response contains invalid JSON") from error
        if not isinstance(data, list):
            raise ApiError(f"{path}: Expected a JSON array in the API response")
        return data

    def catalog(self, category: Category, warn: Callable[[str], None]) -> Iterator[HashList]:
        path = f"hashlist/{category}"
        invalid = 0
        for row in self._json_array(path):
            if isinstance(row, dict):
                try:
                    yield HashList.from_api(row, category)
                    continue
                except ValueError:
                    pass
            invalid += 1
        if invalid:
            warn(f"{category}: {invalid} catalog entries skipped due to an invalid ID or name.")

    def combined_modes(self, endpoint: str) -> set[int]:
        modes = set()
        for row in self._json_array(f"downloads/{endpoint}"):
            value = row.get("hash_type") if isinstance(row, dict) else row
            mode = api_int(value)
            if mode is None:
                raise ApiError(f"{endpoint}: Invalid hash mode in the catalog")
            modes.add(mode)
        return modes

    def user_stats(self, token: str) -> dict[str, object]:
        path = "user/stats"
        try:
            response = self.client.get(
                path, headers={"Accept": "application/json", "api-key": token},
                follow_redirects=False,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
        try:
            data = response.json()
        except ValueError as error:
            raise ApiError(f"{path}: API response contains invalid JSON") from error
        if not isinstance(data, dict):
            raise ApiError(f"{path}: Expected a JSON object in the API response")
        return data

    def submit_founds(
        self, body: BinaryIO, size: int, token: str, report: TransferProgress | None = None
    ) -> None:
        def chunks() -> Iterator[bytes]:
            sent = 0
            if report is not None:
                report(size, sent)
            while chunk := body.read(256 * 1024):
                yield chunk
                sent += len(chunk)
                if report is not None:
                    report(size, sent)

        headers = {
            "api-key": token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Content-Length": str(size),
        }
        try:
            response = self.client.post("submit", headers=headers, content=chunks(), follow_redirects=False)
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise _http_error("submit", error) from error

    @contextmanager
    def stream(self, path: str) -> Iterator[DownloadStream]:
        try:
            headers = {"Accept": "application/octet-stream, text/plain, */*;q=0.1"}
            with self.client.stream("GET", path, headers=headers) as response:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ApiError(f"{path}: Unexpected download status HTTP {response.status_code}")
                media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if media_type in ("text/html", "application/json") or media_type.endswith("+json"):
                    raise ApiError(f"{path}: Expected a download file, but HashMob returned {media_type}")
                # Content-Length measures encoded bytes. The iterator yields decoded bytes.
                encoding = response.headers.get("content-encoding", "identity").strip().lower()
                length = response.headers.get("content-length", "").strip()
                size = api_int(length) if encoding == "identity" else None
                yield DownloadStream(response.iter_bytes(chunk_size=256 * 1024), size)
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
