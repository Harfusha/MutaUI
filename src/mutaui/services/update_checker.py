"""Opt-in, read-only check for a published MutaUI release."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from http.client import IncompleteRead
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

API_URL = "https://api.github.com/repos/Harfusha/MutaUI/releases/latest"
RELEASES_URL = "https://github.com/Harfusha/MutaUI/releases"
MAX_RESPONSE_BYTES = 64 * 1024
TIMEOUT_SECONDS = 5
_VERSION_PATTERN = re.compile(r"^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class UpdateCheckError(ValueError):
    """Raised when the release response cannot be safely interpreted."""


def _is_release_api_url(url: object) -> bool:
    if (
        not isinstance(url, str)
        or any(ord(character) <= 0x20 or ord(character) == 0x7F for character in url)
        or "?" in url
        or "#" in url
    ):
        return False
    try:
        target = urlsplit(url)
    except ValueError:
        return False
    return (
        target.scheme == "https"
        and target.netloc.lower() in ("api.github.com", "api.github.com:443")
        and target.path == "/repos/Harfusha/MutaUI/releases/latest"
    )


class _GitHubRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Any,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Any:
        if not _is_release_api_url(newurl):
            raise UpdateCheckError("unexpected redirect host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass(frozen=True)
class UpdateCheckResult:
    latest_version: str | None
    available: bool
    release_url: str | None


def _parse_version(value: object) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise UpdateCheckError("release version is invalid")
    match = _VERSION_PATTERN.fullmatch(value)
    if match is None:
        raise UpdateCheckError("release version is invalid")
    try:
        return tuple(int(part) for part in match.groups())  # type: ignore[return-value]
    except ValueError as exc:
        # Keep a version outside this interpreter's integer limit in the
        # same typed invalid-receipt path as other unsupported versions.
        raise UpdateCheckError("release version is invalid") from exc


def _read_release_body(response: Any) -> bytes:
    if response.getcode() != 200:
        raise UpdateCheckError("unexpected release response status")
    content_lengths = response.headers.get_all("Content-Length", [])
    encodings = response.headers.get_all("Transfer-Encoding", [])
    if (
        len(content_lengths) > 1
        or len(encodings) > 1
        or (content_lengths and encodings)
        or (
            encodings
            and (
                encodings[0].strip(" \t").lower() != "chunked"
                or not getattr(response, "chunked", False)
            )
        )
    ):
        raise UpdateCheckError("release response framing is invalid")

    expected = None
    if content_lengths:
        value = content_lengths[0].strip(" \t")
        if re.fullmatch(r"[0-9]+", value) is None:
            raise UpdateCheckError("release response framing is invalid")
        # Strip leading zeros before conversion, avoiding an unbounded integer parse.
        normalized = value.lstrip("0") or "0"
        if len(normalized) > len(str(MAX_RESPONSE_BYTES)):
            raise UpdateCheckError("release response is too large")
        expected = int(normalized)
        if expected > MAX_RESPONSE_BYTES:
            raise UpdateCheckError("release response is too large")
        if getattr(response, "length", None) != expected:
            raise UpdateCheckError("release response framing is invalid")

    # urllib/http.client performs chunk decoding and close-delimited reads. A
    # bounded read of a fixed-length response, however, can silently return
    # fewer bytes on EOF. JSON parseability is not evidence of full framing.
    try:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    except IncompleteRead as exc:
        raise UpdateCheckError("release response is incomplete") from exc
    if not isinstance(body, bytes):
        raise UpdateCheckError("release response is invalid")
    if len(body) > MAX_RESPONSE_BYTES:
        raise UpdateCheckError("release response is too large")
    if expected is not None and len(body) != expected:
        raise UpdateCheckError("release response is incomplete")
    return body


def _unique_release_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise UpdateCheckError("release response is invalid")
        value[key] = item
    return value


def _reject_json_constant(_value: str) -> None:
    raise UpdateCheckError("release response is invalid")


def _finite_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise UpdateCheckError("release response is invalid")
    return number


def check_for_update(
    *,
    current_version: str,
    enabled: bool,
    opener: Callable[..., Any] | None = None,
) -> UpdateCheckResult:
    """Fetch public release metadata only when update checks are enabled."""
    if not enabled:
        return UpdateCheckResult(latest_version=None, available=False, release_url=None)

    current = _parse_version(current_version)
    request = Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MutaUI-update-checker/{current_version}",
        },
    )
    open_url = opener or build_opener(_GitHubRedirectHandler()).open
    try:
        with open_url(request, timeout=TIMEOUT_SECONDS) as response:
            if not _is_release_api_url(response.geturl()):
                raise UpdateCheckError("unexpected response host")
            body = _read_release_body(response)
    except UpdateCheckError:
        raise
    except Exception as exc:
        raise UpdateCheckError("release check failed") from exc

    try:
        payload = json.loads(
            body,
            object_pairs_hook=_unique_release_object,
            parse_constant=_reject_json_constant,
            parse_float=_finite_json_float,
        )
    except UpdateCheckError:
        raise
    except (ValueError, RecursionError) as exc:
        raise UpdateCheckError("release response is invalid") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("draft") is not False
        or payload.get("prerelease") is not False
    ):
        raise UpdateCheckError("release response is invalid")

    tag = payload.get("tag_name")
    if not isinstance(tag, str):
        raise UpdateCheckError("release version is invalid")
    latest = _parse_version(tag)
    latest_version = tag.removeprefix("v")
    available = latest > current
    release_url = f"{RELEASES_URL}/tag/{tag}" if available else None
    return UpdateCheckResult(
        latest_version=latest_version,
        available=available,
        release_url=release_url,
    )
