"""Only unambiguous bounded native JSON can produce a session snapshot."""

import hashlib
import json
import random

import pytest

from mutaui.adapters.mutagen_client import MutagenError, parse_sessions, parse_sessions_checked


@pytest.mark.parametrize(
    "ambiguous",
    [
        '{"identifier":"first","identifier":"second"}',
        '{"identifier":"same","identifier":"same"}',
        '{"identifi\\u0065r":"first","identifier":"second"}',
        '{"identifier":"row","status":0,"status":6}',
        '{"identifier":"row","paused":true,"paused":false}',
        '{"identifier":"row","alpha":{"connected":false,"connected":true}}',
        '{"identifier":"row","future":{"key":1,"key":2}}',
        '{"identifier":"row","future":[{"x":0,"x":1}]}',
        '{"identifier":"row","future":NaN}',
        '{"identifier":"row","future":Infinity}',
        '{"identifier":"row","future":-Infinity}',
        '{"identifier":"row","future":1e309}',
        '{"identifier":"row","future":-1e309}',
    ],
)
def test_structurally_ambiguous_json_fails_closed_even_with_a_valid_row(ambiguous):
    payload = '[{"identifier":"valid"},' + ambiguous + ']'
    with pytest.raises(MutagenError, match="ambiguous or non-finite.*incomplete"):
        parse_sessions_checked(payload)
    with pytest.raises(MutagenError, match="ambiguous or non-finite"):
        parse_sessions(payload)


def test_finite_unknown_values_and_unicode_keep_exact_admitted_bytes():
    randomizer = random.Random(12345)
    rows = []
    for index in range(200):
        rows.append({
            "identifier": f"synthetic-{index}", "name": "Příliš žluťoučký",
            "paused": bool(index % 2), "status": index % 14, "totalFileSize": 2**64 - 1,
            "future": {"finite": [randomizer.uniform(-1e100, 1e100), -0.0, 5e-324, 1e308],
                       "integer": 2**128, "string": "NaN", "flags": [None, True, False]},
        })
    payload = json.dumps(rows, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    result = parse_sessions_checked(payload)
    admitted = json.dumps(result.sessions, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    assert admitted == payload
    assert hashlib.sha256(admitted.encode()).digest() == hashlib.sha256(payload.encode()).digest()
    assert result.rejected_count == 0 and not result.incomplete


def test_distinct_valid_rows_survive_known_invalid_and_duplicate_row_ids():
    result = parse_sessions_checked(json.dumps([
        {"identifier": "good", "future": {"finite": 2.5}},
        {"identifier": "broken", "paused": "yes"},
        {"identifier": "duplicate", "status": 0},
        {"identifier": "duplicate", "status": 6},
    ]))
    assert result.sessions == [{"identifier": "good", "future": {"finite": 2.5}}]
    assert result.rejected_count == 3
    assert result.rejected_reasons == ("invalid_paused", "duplicate_identifier")
    assert result.incomplete


def test_verified_empty_and_existing_malformed_list_errors_remain_distinct():
    empty = parse_sessions_checked("[]")
    assert empty.sessions == [] and not empty.incomplete
    with pytest.raises(MutagenError, match="malformed session entries"):
        parse_sessions_checked('[{"name":"missing"}]')
    with pytest.raises(MutagenError, match="valid JSON"):
        parse_sessions_checked("[")
    with pytest.raises(MutagenError, match="Unexpected data structure"):
        parse_sessions_checked("{}")
