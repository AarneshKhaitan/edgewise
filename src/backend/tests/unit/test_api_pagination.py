"""Pagination primitives (Record 2.1): limit, the cursor and its binding."""

import base64
import json

import pytest
from starlette.datastructures import QueryParams

from app.api.errors import ApiError
from app.api.pagination import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    decode_cursor,
    encode_cursor,
    normalise_timestamp,
    parse_limit,
    parse_query,
    scope_of,
)

pytestmark = pytest.mark.req("OPS-01", level="foundation")


def code_of(call):
    with pytest.raises(ApiError) as err:
        call()
    return err.value.code, err.value.status


# --- limit ------------------------------------------------------------------------------------------------


def test_limit_defaults_to_fifty_and_accepts_up_to_two_hundred():
    assert (DEFAULT_LIMIT, MAX_LIMIT) == (50, 200)
    assert parse_limit(None) == 50
    assert parse_limit("1") == 1 and parse_limit("200") == 200


def test_a_limit_above_the_maximum_is_422_not_clamped():
    assert code_of(lambda: parse_limit("201")) == ("limit_too_large", 422)
    assert code_of(lambda: parse_limit("100000")) == ("limit_too_large", 422)


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "", "1.5", "1e2"])
def test_a_nonsensical_limit_is_a_validation_failure(bad):
    assert code_of(lambda: parse_limit(bad)) == ("validation_failed", 422)


# --- unknown and repeated parameters -------------------------------------------------------------------------


def test_unknown_parameters_are_a_client_error_not_ignored():
    params = QueryParams("event=e1&sport=football")
    assert code_of(lambda: parse_query(params, {"event", "limit"})) == ("unknown_filter", 422)


def test_a_repeated_parameter_is_rejected():
    assert code_of(lambda: parse_query(QueryParams("limit=1&limit=2"), {"limit"})) == (
        "validation_failed",
        422,
    )


def test_declared_parameters_pass():
    assert parse_query(QueryParams("event=e1&limit=5"), {"event", "limit"}) == {
        "event": "e1",
        "limit": "5",
    }


# --- the cursor ---------------------------------------------------------------------------------------------------

SCOPE = scope_of("detected_at desc, id desc", {"event": "e1"})
KEY = ("2026-10-08T14:20:58.000000Z", "d-1006")


def test_a_cursor_round_trips_its_key():
    token = encode_cursor(SCOPE, "epoch-1", KEY)
    assert decode_cursor(token, SCOPE, "epoch-1") == KEY


def test_the_cursor_is_opaque_base64_not_a_readable_ordering():
    token = encode_cursor(SCOPE, "epoch-1", KEY)
    assert "d-1006" not in token and "2026" not in token
    assert token == token.strip() and "=" not in token and "/" not in token


def test_a_cursor_presented_with_different_filters_is_invalid():
    token = encode_cursor(SCOPE, "epoch-1", KEY)
    other = scope_of("detected_at desc, id desc", {"event": "e2"})
    assert code_of(lambda: decode_cursor(token, other, "epoch-1")) == ("invalid_cursor", 422)


def test_a_cursor_presented_under_a_different_ordering_is_invalid():
    token = encode_cursor(SCOPE, "epoch-1", KEY)
    other = scope_of("planned_start desc, id desc", {"event": "e1"})
    assert code_of(lambda: decode_cursor(token, other, "epoch-1")) == ("invalid_cursor", 422)


def test_a_stale_cursor_from_replaced_data_is_invalid():
    token = encode_cursor(SCOPE, "epoch-1", KEY)
    assert code_of(lambda: decode_cursor(token, SCOPE, "epoch-2")) == ("invalid_cursor", 422)


def _forged(body):
    return base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "!!!not-base64!!!",
        "bm90LWpzb24",  # "not-json"
        _forged({"v": 1}),
        _forged({"v": 2, "s": SCOPE, "e": "epoch-1", "k": ["a", "b"]}),
        _forged({"v": 1, "s": SCOPE, "e": "epoch-1", "k": ["a"]}),
        _forged({"v": 1, "s": SCOPE, "e": "epoch-1", "k": [1, 2]}),
        _forged({"v": 1, "s": SCOPE, "e": "epoch-1", "k": "ab"}),
        _forged([1, 2, 3]),
    ],
)
def test_malformed_cursors_are_invalid_never_an_empty_page(bad):
    assert code_of(lambda: decode_cursor(bad, SCOPE, "epoch-1")) == ("invalid_cursor", 422)


# --- timestamps ------------------------------------------------------------------------------------------------------


def test_timestamps_normalise_to_fixed_width_utc_so_string_order_is_time_order():
    a = normalise_timestamp("2026-10-08T14:20:58Z")
    b = normalise_timestamp("2026-10-08T22:20:58.5+08:00")  # 14:20:58.5 UTC
    assert a == "2026-10-08T14:20:58.000000Z" and b == "2026-10-08T14:20:58.500000Z"
    assert a < b


@pytest.mark.parametrize("bad", ["yesterday", "2026-10-08", "2026-10-08T14:20:58", "", "1"])
def test_bad_timestamps_are_validation_failures(bad):
    assert code_of(lambda: normalise_timestamp(bad)) == ("validation_failed", 422)
