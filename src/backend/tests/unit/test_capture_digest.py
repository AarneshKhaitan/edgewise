"""The request digest is taken over the REDACTED description (SEC-07)."""

import pytest

from app.ingest.capture import digest_request, redact_url

pytestmark = pytest.mark.req("SEC-07", level="foundation")


# --- the URL carries secrets too (SEC-07) ---------------------------------------------------


SECRET_IN_URL = [
    "https://v.test/odds?api_key=REALSECRET",
    "https://v.test/odds?apiKey=REALSECRET",
    "https://v.test/odds?token=REALSECRET",
    "https://v.test/odds?access_token=REALSECRET&market=h2h",
    "https://v.test/odds?sig=REALSECRET",
    "https://v.test/odds?password=REALSECRET",
]


@pytest.mark.parametrize("url", SECRET_IN_URL)
def test_a_secret_in_the_query_string_does_not_reach_the_digest(url):
    """Headers and params were redacted while the URL went in raw, so a provider taking its key
    in the query string put the secret into the persisted digest -- and made two requests
    differing only in a credential produce different digests, which breaks recomputation."""
    assert "REALSECRET" not in redact_url(url)
    rotated = url.replace("REALSECRET", "ROTATEDSECRET")
    assert digest_request("GET", url) == digest_request("GET", rotated)


def test_everything_that_is_not_a_secret_still_distinguishes_requests():
    """Redaction must not flatten the digest: a different market is a different request."""
    a = digest_request("GET", "https://v.test/odds?api_key=S&market=h2h")
    b = digest_request("GET", "https://v.test/odds?api_key=S&market=spreads")
    assert a != b


def test_a_url_without_a_query_is_untouched():
    url = "https://v.test/odds"
    assert redact_url(url) == url
