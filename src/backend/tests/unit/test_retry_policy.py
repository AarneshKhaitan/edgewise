import pytest

from app.ingest.retry_policy import should_retry


@pytest.mark.parametrize(
    ("outcome", "error_class", "expected"),
    [
        ("network_error", "timeout", True),
        ("rate_limited", "http_429", True),
        ("http_error", "http_5xx", True),
        ("http_error", "http_4xx", False),
        ("ok", None, False),
        ("parse_error", "invalid_json", False),
    ],
)
def test_only_bounded_transient_transport_failures_retry(outcome, error_class, expected):
    assert (
        should_retry(
            outcome=outcome,
            error_class=error_class,
            retry_number=0,
            max_retries=1,
        )
        is expected
    )


def test_retry_limit_is_respected():
    assert not should_retry(
        outcome="network_error", error_class="timeout", retry_number=1, max_retries=1
    )


def test_negative_retry_counters_are_refused():
    with pytest.raises(ValueError, match="cannot be negative"):
        should_retry(outcome="network_error", error_class="timeout", retry_number=-1, max_retries=1)
