"""HTTP transport and catalog decoding for the HashMob v2 API."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import BinaryIO

import httpx

from hashmob.exceptions import ApiError, DownloadInterrupted
from hashmob.models import Category, HashList, api_int

BASE_URL = "https://hashmob.net/api/v2/"  # Prefix for all relative API paths.
TransferProgress = Callable[[int | None, int], None]  # Total size and bytes transferred.


@dataclass(frozen=True, slots=True)
class DownloadStream:
    """Response stream and metadata used to write or resume a file."""

    chunks: Iterator[bytes]  # Decoded body chunks read during the response context.
    size: int | None  # Complete file size when known, including any saved prefix.
    offset: int = 0  # Offset at which the current response starts.
    validator: str | None = None  # Server identifier used to verify a retry.


def _resume_size(value: str, offset: int) -> int | None:
    """Validate a Content-Range header against the requested starting offset."""
    match = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", value)  # Byte range and full size.
    if match:
        # Content-Range uses inclusive start and end positions.
        start, end, size = map(int, match.groups())
        if start == offset and start <= end == size - 1:
            return size
    return None


def _http_error(path: str, error: httpx.HTTPError) -> ApiError:
    """Describe the failing endpoint without including the response body."""
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response  # Response whose status caused the failure.
        hint = ""  # Optional context for authorization and rate-limit errors.
        if response.status_code in (401, 403):
            hint = " (HashMob denied access)"
        elif response.status_code == 429:
            hint = " (HashMob rate limit reached)"
        return ApiError(f"{path}: HTTP {response.status_code}{hint}")
    return ApiError(f"{path}: {error or type(error).__name__}")


class HashMobAPI:
    """Read catalogs and transfer files through the HashMob API."""

    def __init__(self, client: httpx.Client):
        self.client = client  # Caller-managed transport shared by related requests.

    def _request_json(self, path: str, *, method: str = "GET", token: str | None = None) -> object:
        """Request JSON at path using the supplied method and optional API token."""
        headers = {"Accept": "application/json"}  # Authenticated requests add the key header.
        if token is not None:
            headers["api-key"] = token
        try:
            # Keep authenticated headers on the original origin.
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
        """Read a public catalog and send decoding warnings to warn."""
        path = f"hashlist/{category}"  # API route that identifies the source category.
        return self._hashlists(self._request_json(path), path, warn, category)

    def user_hashlists(self, token: str, warn: Callable[[str], None]) -> Iterator[HashList]:
        """Read lists for the account identified by token."""
        path = "user/hashlists"  # Authenticated catalog route.
        data = self._request_json(path, method="POST", token=token)  # Raw list records.
        return self._hashlists(data, path, warn)

    @staticmethod
    def _hashlists(
        data: object, path: str, warn: Callable[[str], None], category: Category | None = None,
    ) -> Iterator[HashList]:
        """Decode raw data using the source category when it is already known."""
        if not isinstance(data, list):
            raise ApiError(f"{path}: Expected a JSON array in the API response")
        invalid = 0  # Number of unusable records reported to the warning callback.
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
        """Return the available hash modes for a Combined Left index."""
        path = f"downloads/{endpoint}"  # Route for the requested index.
        data = self._request_json(path)  # Raw response or inner collection after unwrapping.
        # Known envelope keys in order of precedence.
        envelope_keys = (
            f"{endpoint}_files", "combined_left_files_premium", "combined_left_files",
            endpoint, "data", "hash_types", "hashtypes", "hashTypes", "hash_modes", "files",
        )
        while isinstance(data, dict):
            envelope = next((key for key in envelope_keys if key in data), None)  # Present wrapper key.
            if envelope is None:
                break
            data = data[envelope]  # Unwrap one level before identifying the rows.

        if isinstance(data, list):
            # List entries carry either a mode directly or a mode field.
            values = (row.get("mode", row.get("hash_type")) if isinstance(row, dict) else row for row in data)
        elif isinstance(data, dict):
            # Some indexes use a JSON object keyed by hash mode.
            values = (
                row.get("mode", row.get("hash_type", key)) if isinstance(row, dict) else key
                for key, row in data.items()
            )
        else:
            raise ApiError(f"{path}: Expected an array or object containing hash modes")

        modes = set()  # Unique mode IDs that can be stored in DuckDB.
        for value in values:
            mode = api_int(value)  # Normalize string mode IDs to integers.
            if mode is None or not 0 <= mode < 2**63:
                raise ApiError(f"{path}: Invalid hash mode in the combined index")
            modes.add(mode)
        return modes

    def user_stats(self, token: str) -> dict[str, object]:
        """Read upload statistics for the account identified by token."""
        return self._account_object("user/stats", token)

    def hashlist_stats(self, list_id: int, token: str) -> dict[str, object]:
        """Read statistics for list_id using the account's API token."""
        return self._account_object(f"hashlist/{list_id}/stats", token)

    def user_profile(self, token: str) -> dict[str, object]:
        """Read the account profile and return its fields for selective display."""
        return self._account_object("user", token, method="POST")

    def _account_object(self, path: str, token: str, *, method: str = "GET") -> dict[str, object]:
        """Validate that an authenticated endpoint returns a JSON object."""
        data = self._request_json(path, method=method, token=token)  # Decoded account response.
        if not isinstance(data, dict):
            raise ApiError(f"{path}: Expected a JSON object in the API response")
        return data

    def submit_founds(
        self, body: BinaryIO, size: int, token: str, report: TransferProgress | None = None
    ) -> None:
        """Send a prepared request body of known size and report transfer progress."""
        def chunks() -> Iterator[bytes]:
            """Read the request body in blocks and count the bytes sent."""
            sent = 0  # Bytes emitted so far for the progress callback.
            if report is not None:
                report(size, sent)
            while chunk := body.read(256 * 1024):  # Next block of serialized JSON.
                yield chunk
                sent += len(chunk)
                if report is not None:
                    report(size, sent)

        headers = {  # Authentication and framing for the prepared JSON body.
            "api-key": token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Content-Length": str(size),
        }
        try:
            # Use only the status from the submission acknowledgement.
            response = self.client.post("submit", headers=headers, content=chunks(), follow_redirects=False)
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise _http_error("submit", error) from error

    @contextmanager
    def stream(
        self, path: str, offset: int = 0, validator: str | None = None
    ) -> Iterator[DownloadStream]:
        """Open a file response and resume at offset when the server verifies its version."""
        resume = offset > 0 and validator is not None  # Eligibility for a conditional range request.
        headers = {  # Prefer raw file responses so byte offsets refer to the stored file.
            "Accept": "application/octet-stream, text/plain, */*;q=0.1",
            "Accept-Encoding": "identity",
        }
        try:
            # Try the saved offset first when possible, then fall back to a complete response.
            for use_range in (True, False) if resume else (False,):
                request_headers = headers.copy()  # Conditional headers apply to this attempt only.
                if use_range:
                    request_headers.update({"Range": f"bytes={offset}-", "If-Range": validator})
                with self.client.stream("GET", path, headers=request_headers) as response:
                    if use_range and response.status_code == 416:
                        continue
                    response.raise_for_status()
                    encoding = response.headers.get("content-encoding", "identity").strip().lower()
                    etag = response.headers.get("etag", "")  # Strong entity tag takes precedence.
                    identity = response.headers.get("last-modified")  # Fallback file version identifier.
                    if etag.startswith('"') and etag.endswith('"'):
                        identity = etag
                    if response.status_code == 206 and use_range:
                        size = _resume_size(response.headers.get("content-range", ""), offset)  # Full file size.
                        if size is None or encoding != "identity" or (identity and identity != validator):
                            continue
                        start = offset  # Validated position at which to append the response.
                        identity = validator
                    elif response.status_code == 200:
                        # The iterator returns decoded bytes.
                        size = api_int(response.headers.get("content-length", "").strip())
                        if encoding != "identity":
                            size = identity = None
                        start = 0  # A complete response replaces any existing partial content.
                    else:
                        raise ApiError(f"{path}: Unexpected download status HTTP {response.status_code}")
                    # Check that the body is a file before handing it to the writer.
                    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if media_type in ("text/html", "application/json") or media_type.endswith("+json"):
                        raise ApiError(f"{path}: Expected a download file, but HashMob returned {media_type}")
                    chunks = response.iter_bytes()  # Body iterator remains valid until the context closes.
                    yield DownloadStream(chunks, size, start, identity)
                    return
        except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ProxyError) as error:
            raise DownloadInterrupted(str(_http_error(path, error))) from error
        except httpx.HTTPError as error:
            raise _http_error(path, error) from error
