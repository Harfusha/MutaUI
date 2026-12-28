from __future__ import annotations

import json
from email.message import Message
from http.client import HTTPResponse
from io import BytesIO
from typing import Any
from urllib.request import Request

import pytest

from mutaui.adapters.settings import validate_settings
from mutaui.services.update_checker import (
    MAX_RESPONSE_BYTES,
    UpdateCheckError,
    UpdateCheckResult,
    _GitHubRedirectHandler,
    _parse_version,
    check_for_update,
)


class _Response:
    def __init__(
        self,
        body: Any,
        *,
        url: str = "https://api.github.com/repos/Harfusha/MutaUI/releases/latest",
    ) -> None:
        self._body = json.dumps(body).encode("utf-8")
        self._url = url
        self.headers = Message()

    def getcode(self) -> int:
        return 200

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        return self._body if size < 0 else self._body[:size]

    def geturl(self) -> str:
        return self._url


def test_release_check_is_disabled_by_default_and_does_not_contact_network() -> None:
    settings = validate_settings({}).values
    calls: list[object] = []

    result = check_for_update(
        current_version="8.2.0",
        enabled=settings["check_updates_on_startup"],
        opener=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    assert result.available is False
    assert result.latest_version is None
    assert calls == []


def test_enabled_check_reports_new_stable_version_without_trusting_release_url() -> None:
    calls: list[tuple[object, dict[str, object]]] = []

    def opener(request: object, **kwargs: object) -> _Response:
        calls.append((request, kwargs))
        return _Response(
            {
                "tag_name": "v8.3.0",
                "html_url": "https://attacker.example/payload",
                "draft": False,
                "prerelease": False,
            }
        )

    result = check_for_update(current_version="8.2.0", enabled=True, opener=opener)

    assert result.available is True
    assert result.latest_version == "8.3.0"
    assert result.release_url == "https://github.com/Harfusha/MutaUI/releases/tag/v8.3.0"
    assert len(calls) == 1
    assert calls[0][1] == {"timeout": 5}
    request = calls[0][0]
    assert request.full_url == "https://api.github.com/repos/Harfusha/MutaUI/releases/latest"
    assert request.get_header("Authorization") is None
    assert request.get_header("Accept") == "application/vnd.github+json"


def test_same_version_is_not_reported_as_an_update() -> None:
    result = check_for_update(
        current_version="8.3.0",
        enabled=True,
        opener=lambda *_args, **_kwargs: _Response(
            {"tag_name": "8.3.0", "draft": False, "prerelease": False}
        ),
    )

    assert result.available is False
    assert result.latest_version == "8.3.0"


@pytest.mark.parametrize(
    "payload",
    [
        {"tag_name": "v8.3.0-rc.1", "draft": False, "prerelease": False},
        {"tag_name": "v8.3.0", "draft": True, "prerelease": False},
        {"tag_name": "v8.3.0", "draft": False, "prerelease": True},
        {"tag_name": "https://attacker.example/payload", "draft": False, "prerelease": False},
    ],
)
def test_invalid_or_non_stable_release_is_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(UpdateCheckError):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: _Response(payload),
        )


def test_redirect_outside_github_api_is_rejected() -> None:
    with pytest.raises(UpdateCheckError, match="unexpected response host"):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: _Response(
                {"tag_name": "v8.3.0", "draft": False, "prerelease": False},
                url="https://attacker.example/releases/latest",
            ),
        )


def test_redirect_handler_blocks_external_host_before_following_it() -> None:
    handler = _GitHubRedirectHandler()

    with pytest.raises(UpdateCheckError, match="unexpected redirect host"):
        handler.redirect_request(
            None,
            None,
            302,
            "Found",
            {},
            "https://attacker.example/releases/latest",
        )


def test_redirect_handler_allows_same_endpoint() -> None:
    handler = _GitHubRedirectHandler()

    redirected = handler.redirect_request(
        Request("https://api.github.com/repos/Harfusha/MutaUI/releases/latest"),
        BytesIO(b""),
        302,
        "Found",
        {},
        "https://api.github.com/repos/Harfusha/MutaUI/releases/latest",
    )

    assert redirected is not None


def test_release_check_rejects_network_failure_and_invalid_json() -> None:
    def fail(*_args, **_kwargs):
        raise OSError("offline")

    with pytest.raises(UpdateCheckError, match="release check failed"):
        check_for_update(current_version="8.2.0", enabled=True, opener=fail)

    class InvalidJsonResponse(_Response):
        def read(self, size: int = -1) -> bytes:
            return b"not-json"

    with pytest.raises(UpdateCheckError, match="release response is invalid"):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: InvalidJsonResponse({}),
        )


def test_release_check_rejects_oversized_and_non_object_payloads() -> None:
    class LargeResponse(_Response):
        def read(self, size: int = -1) -> bytes:
            return b"x" * size

    with pytest.raises(UpdateCheckError, match="response is too large"):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: LargeResponse({}),
        )

    with pytest.raises(UpdateCheckError, match="response is invalid"):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: _Response(["not", "an", "object"]),
        )


def test_release_check_rejects_non_string_tag_and_invalid_current_version() -> None:
    with pytest.raises(UpdateCheckError, match="release version is invalid"):
        check_for_update(
            current_version="not-a-version",
            enabled=True,
            opener=lambda *_args, **_kwargs: pytest.fail("network must not be opened"),
        )

    with pytest.raises(UpdateCheckError, match="release version is invalid"):
        check_for_update(
            current_version="8.2.0",
            enabled=True,
            opener=lambda *_args, **_kwargs: _Response(
                {"tag_name": 8.3, "draft": False, "prerelease": False}
            ),
        )


def test_invalid_opt_in_setting_fails_closed() -> None:
    loaded = validate_settings({"check_updates_on_startup": "yes"})

    assert loaded.values["check_updates_on_startup"] is False
    assert any("check_updates_on_startup" in warning for warning in loaded.warnings)


def test_version_parser_rejects_non_string_input() -> None:
    with pytest.raises(UpdateCheckError, match="release version is invalid"):
        _parse_version(None)



class _MemorySocket:
    """Supply HTTP bytes to the actual standard-library framing parser."""

    def __init__(self, wire: bytes) -> None:
        self._wire = wire

    def makefile(self, *_args: object, **_kwargs: object) -> BytesIO:
        return BytesIO(self._wire)


class _WireResponse(HTTPResponse):
    def __init__(
        self,
        body: bytes,
        header_lines: list[str],
        *,
        status_line: str = "200 OK",
        url: str = "https://api.github.com/repos/Harfusha/MutaUI/releases/latest",
    ) -> None:
        headers = "\r\n".join([f"HTTP/1.1 {status_line}", *header_lines, "", ""])
        super().__init__(_MemorySocket(headers.encode("ascii") + body))  # type: ignore[arg-type]
        self.read_calls: list[int | None] = []
        self.url = url
        self.begin()

    def read(self, amt: int | None = None) -> bytes:
        self.read_calls.append(amt)
        return super().read(amt)


def _stable_release_wire() -> bytes:
    return b'{"tag_name":"v8.3.0","draft":false,"prerelease":false}'


def _check_wire(response: _WireResponse) -> UpdateCheckResult:
    return check_for_update(current_version="8.2.0", enabled=True, opener=lambda *_args, **_kwargs: response)


@pytest.mark.parametrize("framing", ["fixed", "fixed-leading-zeros", "chunked", "close"])
def test_real_http_response_complete_release_framing_has_one_bounded_read(framing: str) -> None:
    body = _stable_release_wire()
    if framing == "chunked":
        headers = ["Transfer-Encoding: Chunked"]
        wire = f"{len(body):X}\r\n".encode("ascii") + body + b"\r\n0\r\n\r\n"
    elif framing == "close":
        headers = ["Connection: close"]
        wire = body
    else:
        length = str(len(body))
        if framing == "fixed-leading-zeros":
            length = "000" + length
        headers = [f"Content-Length: {length}"]
        wire = body
    response = _WireResponse(wire, headers, url="https://api.github.com:443/repos/Harfusha/MutaUI/releases/latest")

    result = _check_wire(response)

    assert result.available is True
    assert result.latest_version == "8.3.0"
    assert result.release_url == "https://github.com/Harfusha/MutaUI/releases/tag/v8.3.0"
    assert response.read_calls == [65537]


def test_real_http_response_truncated_fixed_length_cannot_claim_valid_looking_json() -> None:
    body = _stable_release_wire()
    response = _WireResponse(body, [f"Content-Length: {len(body) + 10}"])

    with pytest.raises(UpdateCheckError, match="release response is incomplete"):
        _check_wire(response)

    assert response.read_calls == [65537]


def test_real_http_response_truncated_chunked_cannot_claim_valid_looking_json() -> None:
    body = _stable_release_wire()
    unfinished = f"{len(body):X}\r\n".encode("ascii") + body + b"\r\n"
    response = _WireResponse(unfinished, ["Transfer-Encoding: chunked"])

    with pytest.raises(UpdateCheckError, match="release response is incomplete"):
        _check_wire(response)

    assert response.read_calls == [65537]


@pytest.mark.parametrize(
    "header_lines",
    [
        ["Content-Length: 55", "Content-Length: 55"],
        ["Content-Length: 55", "Content-Length: 65"],
        ["Content-Length: 55, 55"],
        ["Content-Length: not-a-number"],
        ["Content-Length: -1"],
        ["Content-Length: 55", "Transfer-Encoding: chunked"],
        ["Transfer-Encoding: gzip"],
        ["Transfer-Encoding: chunked", "Transfer-Encoding: chunked"],
        ["Transfer-Encoding: gzip, chunked"],
        ["Transfer-Encoding: chunked "],  # http.client did not activate chunk decoding.
    ],
)
def test_real_http_response_rejects_ambiguous_framing_before_body_read(header_lines: list[str]) -> None:
    response = _WireResponse(_stable_release_wire(), header_lines)

    with pytest.raises(UpdateCheckError, match="release response framing is invalid"):
        _check_wire(response)

    assert response.read_calls == []


def test_real_http_response_rejects_oversized_declared_body_without_reading_it() -> None:
    response = _WireResponse(_stable_release_wire(), ["Content-Length: 65537"])

    with pytest.raises(UpdateCheckError, match="release response is too large"):
        _check_wire(response)

    assert response.read_calls == []


@pytest.mark.parametrize("status", ["206 Partial Content", "404 Not Found", "304 Not Modified"])
def test_real_http_response_rejects_non_200_receipt_before_body_read(status: str) -> None:
    body = _stable_release_wire()
    response = _WireResponse(body, [f"Content-Length: {len(body)}"], status_line=status)

    with pytest.raises(UpdateCheckError, match="unexpected release response status"):
        _check_wire(response)

    assert response.read_calls == []


_WRONG_RELEASE_ENDPOINTS = [
    "https://api.github.com:4443/repos/Harfusha/MutaUI/releases/latest",
    "https://api.github.com:/repos/Harfusha/MutaUI/releases/latest",
    "https://user@api.github.com/repos/Harfusha/MutaUI/releases/latest",
    "https://api.github.com/repos/Harfusha/MutaUI/releases/latest?unexpected=1",
    "https://api.github.com/repos/Harfusha/MutaUI/releases/latest?",
    "https://api.github.com/repos/Harfusha/MutaUI/releases/latest#fragment",
    "https://api.github.com/repos/Harfusha/MutaUI/releases/latest#",
    "https://api.github.com/repos/Harfusha/MutaUI/releases/latest\n",
    "https://api.github.com./repos/Harfusha/MutaUI/releases/latest",
    "http://api.github.com/repos/Harfusha/MutaUI/releases/latest",
]


@pytest.mark.parametrize("url", _WRONG_RELEASE_ENDPOINTS)
def test_release_endpoint_rejects_wrong_authority_or_route_before_following(url: str) -> None:
    handler = _GitHubRedirectHandler()
    with pytest.raises(UpdateCheckError, match="unexpected redirect host"):
        handler.redirect_request(
            Request("https://api.github.com/repos/Harfusha/MutaUI/releases/latest"),
            BytesIO(b""),
            302,
            "Found",
            {},
            url,
        )


@pytest.mark.parametrize("url", _WRONG_RELEASE_ENDPOINTS)
def test_release_endpoint_rejects_wrong_authority_or_route_before_reading(url: str) -> None:
    response = _WireResponse(_stable_release_wire(), ["Connection: close"], url=url)
    with pytest.raises(UpdateCheckError, match="unexpected response host"):
        _check_wire(response)

    assert response.read_calls == []


@pytest.mark.parametrize("body", [
    b'{"tag_name":"v8.1.0","tag_name":"v8.3.0","draft":false,"prerelease":false}',
    b'{"tag_name":"v8.3.0","draft":true,"draft":false,"prerelease":false}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":true,"prerelease":false}',
    b'{"tag_name":"v8.3.0","tag_name":"v8.3.0","draft":false,"prerelease":false}',
    b'{"tag_name":"v8.1.0","tag\\u005fname":"v8.3.0","draft":false,"prerelease":false}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":{"id":1,"id":2}}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":NaN}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":Infinity}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":-Infinity}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":1e309}',
    b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":-1e309}',
])
def test_complete_but_ambiguous_or_nonfinite_release_json_is_not_an_update_receipt(body: bytes) -> None:
    response = _WireResponse(body, [f"Content-Length: {len(body)}"])
    with pytest.raises(UpdateCheckError, match="release response is invalid"):
        _check_wire(response)
    assert response.read_calls == [65537]


def test_strict_release_json_preserves_valid_optional_fields_and_semver() -> None:
    body = ('{"tag_name":"v8.3.0","draft":false,"prerelease":false,'
            '"optional":{"numbers":[0.25,-2.5e2,17],"name":"Příloha"},'
            '"html_url":"https://irrelevant.example/ignored"}').encode("utf-8")
    response = _WireResponse(body, [f"Content-Length: {len(body)}"])
    result = _check_wire(response)
    assert result.available is True
    assert result.latest_version == "8.3.0"
    assert result.release_url == "https://github.com/Harfusha/MutaUI/releases/tag/v8.3.0"
    assert response.read_calls == [65537]


def test_release_json_decoder_limits_report_typed_unavailable_receipt() -> None:
    # CPython versions differ in their JSON recursion guard. Exercise only
    # a real decoder refusal within the existing bounded response cap.
    depth = min(20000, (MAX_RESPONSE_BYTES - 128) // 2)
    body = b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":' + b"[" * depth + b"0" + b"]" * depth + b"}"
    try:
        json.loads(body)
    except RecursionError:
        pass
    else:
        pytest.skip("interpreter accepts the bounded nested fixture")
    response = _WireResponse(body, [f"Content-Length: {len(body)}"])
    with pytest.raises(UpdateCheckError, match="release response is invalid"):
        _check_wire(response)
    assert response.read_calls == [65537]


@pytest.mark.parametrize("location", ["json-number", "version-component"])
def test_release_integer_conversion_limits_remain_typed_invalid_receipts(location: str) -> None:
    import sys

    integer_limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
    if not 0 < integer_limit < MAX_RESPONSE_BYTES // 2:
        pytest.skip("interpreter has no practical integer conversion limit")
    digits = b"9" * (integer_limit + 1)
    if location == "json-number":
        body = b'{"tag_name":"v8.3.0","draft":false,"prerelease":false,"optional":' + digits + b"}"
        message = "release response is invalid"
    else:
        body = b'{"tag_name":"v' + digits + b'.0.0","draft":false,"prerelease":false}'
        message = "release version is invalid"
    response = _WireResponse(body, [f"Content-Length: {len(body)}"])
    with pytest.raises(UpdateCheckError, match=message):
        _check_wire(response)
    assert response.read_calls == [65537]
