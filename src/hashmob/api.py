"""HTTP transport and catalog decoding for the HashMob v2 API."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import BinaryIO

import httpx

from hashmob.exceptions import ApiError, DownloadInterrupted
from hashmob.models import Category, HashList, api_int

BASE_URL = "https://hashmob.net/api/v2/"
TransferProgress = Callable[[int | None, int], None]


@dataclass(frozen=True, slots=True)
class DownloadStream:
    chunks: Iterator[bytes]
    size: int | None
    offset: int = 0
    validator: str | None = None


def _resume_size(value: str, offset: int) -> int | None:
    match = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", value)
    if match:
        start, end, size = map(int, match.groups())
        if start == offset and start <= end == size - 1:
            return size
    return None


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

    def _request_json(self, path: str, *, method: str = "GET", token: str | None = None) -> object:
        headers = {"Accept": "application/json"}
        if token is not None:
            headers["api-key"] = token
        try:
            response = self.client.request(
                method, path, headers=headers,
                follow_redirects=self.client.follow_redirects if token is None else False,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
        try:
            return response.json()
        except ValueError as error:
            raise ApiError(f"{path}: API response contains invalid JSON") from error

    def catalog(self, category: Category, warn: Callable[[str], None]) -> Iterator[HashList]:
        path = f"hashlist/{category}"
        return self._hashlists(self._request_json(path), path, warn, category)

    def user_hashlists(self, token: str, warn: Callable[[str], None]) -> Iterator[HashList]:
        path = "user/hashlists"
        data = self._request_json(path, method="POST", token=token)
        return self._hashlists(data, path, warn)

    @staticmethod
    def _hashlists(
        data: object, path: str, warn: Callable[[str], None], category: Category | None = None,
    ) -> Iterator[HashList]:
        if not isinstance(data, list):
            raise ApiError(f"{path}: Expected a JSON array in the API response")
        invalid = 0
        for row in data:
            if isinstance(row, dict):
                try:
                    yield HashList.from_api(row, category or Category.from_list_flags(row))
                    continue
                except ValueError:
                    pass
            invalid += 1
        if invalid:
            warn(f"{category or path}: {invalid} catalog entries skipped due to an invalid ID or name.")

    def combined_modes(self, endpoint: str) -> set[int]:
        path = f"downloads/{endpoint}"
        data = self._request_json(path)
        envelope_keys = (
            f"{endpoint}_files", "combined_left_files_premium", "combined_left_files",
            endpoint, "data", "hash_types", "hashtypes", "hashTypes", "hash_modes", "files",
        )
        while isinstance(data, dict):
            envelope = next((key for key in envelope_keys if key in data), None)
            if envelope is None:
                break
            data = data[envelope]

        if isinstance(data, list):
            values = (row.get("mode", row.get("hash_type")) if isinstance(row, dict) else row for row in data)
        elif isinstance(data, dict):
            # Some indexes use a JSON object keyed by hash mode.
            values = (
                row.get("mode", row.get("hash_type", key)) if isinstance(row, dict) else key
                for key, row in data.items()
            )
        else:
            raise ApiError(f"{path}: Expected an array or object containing hash modes")

        modes = set()
        for value in values:
            mode = api_int(value)
            if mode is None or not 0 <= mode < 2**63:
                raise ApiError(f"{path}: Invalid hash mode in the combined index")
            modes.add(mode)
        return modes

    def user_stats(self, token: str) -> dict[str, object]:
        return self._account_object("user/stats", token)

    def hashlist_stats(self, list_id: int, token: str) -> dict[str, object]:
        return self._account_object(f"hashlist/{list_id}/stats", token)

    def user_profile(self, token: str) -> dict[str, object]:
        return self._account_object("user", token, method="POST")

    def _account_object(self, path: str, token: str, *, method: str = "GET") -> dict[str, object]:
        data = self._request_json(path, method=method, token=token)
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
    def stream(
        self, path: str, offset: int = 0, validator: str | None = None
    ) -> Iterator[DownloadStream]:
        resume = offset > 0 and validator is not None
        headers = {
            "Accept": "application/octet-stream, text/plain, */*;q=0.1",
            "Accept-Encoding": "identity",
        }
        try:
            for use_range in (True, False) if resume else (False,):
                request_headers = headers.copy()
                if use_range:
                    request_headers.update({"Range": f"bytes={offset}-", "If-Range": validator})
                with self.client.stream("GET", path, headers=request_headers) as response:
                    if use_range and response.status_code == 416:
                        continue
                    response.raise_for_status()
                    encoding = response.headers.get("content-encoding", "identity").strip().lower()
                    etag = response.headers.get("etag", "")
                    identity = response.headers.get("last-modified")
                    if etag.startswith('"') and etag.endswith('"'):
                        identity = etag
                    if response.status_code == 206 and use_range:
                        size = _resume_size(response.headers.get("content-range", ""), offset)
                        if size is None or encoding != "identity" or (identity and identity != validator):
                            continue
                        start = offset
                        identity = validator
                    elif response.status_code == 200:
                        # The iterator returns decoded bytes.
                        size = api_int(response.headers.get("content-length", "").strip())
                        if encoding != "identity":
                            size = identity = None
                        start = 0
                    else:
                        raise ApiError(f"{path}: Unexpected download status HTTP {response.status_code}")
                    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if media_type in ("text/html", "application/json") or media_type.endswith("+json"):
                        raise ApiError(f"{path}: Expected a download file, but HashMob returned {media_type}")
                    chunks = response.iter_bytes()
                    yield DownloadStream(chunks, size, start, identity)
                    return
        except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ProxyError) as error:
            raise DownloadInterrupted(str(_http_error(path, error))) from error
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
