"""The content-addressed payload store and the request digest (B-13, B-14). No database."""

import gzip
import hashlib
import os
import stat

import pytest

from app.ingest.capture import digest_request
from app.ingest.payload_store import (
    InvalidPayloadRef,
    PayloadCorrupt,
    PayloadError,
    PayloadMissing,
    PayloadStore,
    ref_for,
)

pytestmark = [
    pytest.mark.req("BR-03", "BR-04", level="foundation"),
    pytest.mark.req("SEC-07", level="foundation"),
]


@pytest.fixture
def store(tmp_path) -> PayloadStore:
    return PayloadStore(tmp_path / "blobs")


def test_put_returns_the_digest_and_a_ref_derived_from_it(store):
    stored = store.put(b'{"odds": 1.91}')
    assert stored.digest == hashlib.sha256(b'{"odds": 1.91}').digest()
    assert stored.ref == "sha256:" + stored.digest.hex() == ref_for(stored.digest)
    assert stored.size == len(b'{"odds": 1.91}')
    assert store.read(stored.ref) == b'{"odds": 1.91}'


def test_the_blob_lives_at_a_sharded_content_address(store):
    stored = store.put(b"hello")
    hex_digest = stored.ref.removeprefix("sha256:")
    assert store.path_for(stored.ref) == store.root / hex_digest[:2] / hex_digest
    assert store.path_for(stored.ref).is_file()


def test_writing_the_same_bytes_again_is_a_no_op(store):
    first = store.put(b"same")
    path = store.path_for(first.ref)
    inode = path.stat().st_ino
    second = store.put(b"same")
    assert second == first
    assert path.stat().st_ino == inode  # the original file, not a rewrite
    assert len(list(store.iter_blobs())) == 1


def test_a_blob_is_never_overwritten_even_if_the_bytes_under_a_ref_are_wrong(store):
    """Write-once is not 'last write wins': a corrupt occupant is reported, not replaced."""
    stored = store.put(b"original")
    path = store.path_for(stored.ref)
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.write_bytes(b"tampered")
    with pytest.raises(PayloadCorrupt):
        store.put(b"original")
    assert path.read_bytes() == b"tampered"  # untouched by put


def test_a_stored_blob_is_read_only(store):
    path = store.path_for(store.put(b"x").ref)
    assert (
        not os.access(path, os.W_OK)
        or os.name == "nt"
        and not (path.stat().st_mode & stat.S_IWRITE)
    )


def test_no_temp_files_are_left_behind(store):
    store.put(b"a")
    store.put(b"a")
    leftovers = [p for p in store.root.rglob("*") if p.is_file() and ".tmp-" in p.name]
    assert leftovers == []


# --- reject on read ----------------------------------------------------------------------------


def test_a_missing_blob_is_rejected_on_read(store):
    ref = ref_for(hashlib.sha256(b"never written").digest())
    with pytest.raises(PayloadMissing, match="referenced but not in the store"):
        store.read(ref)


def test_a_mismatched_blob_is_rejected_on_read(store):
    stored = store.put(b"genuine")
    path = store.path_for(stored.ref)
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.write_bytes(b"substituted")
    with pytest.raises(PayloadCorrupt, match="do not hash"):
        store.read(stored.ref)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "sha256:",
        "sha256:ABC",
        "md5:" + "a" * 32,
        "sha256:" + "A" * 64,
        "sha256:../../etc/passwd",
        "../x",
    ],
)
def test_malformed_references_are_rejected_before_touching_the_filesystem(store, bad):
    with pytest.raises(InvalidPayloadRef):
        store.read(bad)
    with pytest.raises(InvalidPayloadRef):
        store.path_for(bad)


# --- B-14: the content-encoding fallback path -----------------------------------------------------


def test_gzip_round_trip_stores_the_bytes_as_received(store):
    """Adapters ask for identity, so this path may not run for weeks; exercise it now.

    The compressed bytes are what the provider sent, so they are what is hashed and stored.
    """
    original = b'{"markets": [' + b'{"price": 0.62},' * 200 + b"]}"
    on_the_wire = gzip.compress(original)
    stored = store.put(on_the_wire)

    assert stored.digest == hashlib.sha256(on_the_wire).digest()  # over the stored form
    assert stored.digest != hashlib.sha256(original).digest()
    assert store.read(stored.ref) == on_the_wire
    assert store.read_decoded(stored.ref, "gzip") == original


@pytest.mark.parametrize("encoding", [None, "", "identity"])
def test_identity_returns_the_stored_bytes(store, encoding):
    stored = store.put(b"plain body")
    assert store.read_decoded(stored.ref, encoding) == b"plain body"


def test_an_unsupported_content_encoding_is_an_error_not_a_guess(store):
    stored = store.put(b"x")
    with pytest.raises(PayloadError, match="unsupported content-encoding"):
        store.read_decoded(stored.ref, "br")


def test_corrupt_gzip_is_not_silently_returned(store):
    stored = store.put(b"this is not gzip")
    with pytest.raises(OSError):
        store.read_decoded(stored.ref, "gzip")


# --- locating the store -------------------------------------------------------------------------------


def test_from_uri_accepts_a_plain_path_and_a_file_uri(tmp_path):
    plain = PayloadStore.from_uri(str(tmp_path / "a"))
    assert plain.root == tmp_path / "a"
    assert PayloadStore.from_uri(tmp_path.joinpath("b").as_uri()).root == tmp_path / "b"


def test_from_uri_rejects_other_schemes():
    with pytest.raises(PayloadError, match="unsupported blob store scheme"):
        PayloadStore.from_uri("s3://bucket/prefix")


# --- the request digest (SEC-07: redacted before persistence) ---------------------------------------------


def test_the_request_digest_is_independent_of_credential_values():
    base = digest_request(
        "GET",
        "https://api.example.invalid/odds",
        headers={"Authorization": "Bearer AAA"},
        params={"api_key": "key-1", "event": "e1"},
    )
    other = digest_request(
        "get",
        "https://api.example.invalid/odds",
        headers={"authorization": "Bearer BBB"},
        params={"api_key": "key-2", "event": "e1"},
    )
    assert base == other
    assert len(base) == 32


def test_the_request_digest_still_distinguishes_real_differences():
    a = digest_request("GET", "https://api.example.invalid/odds", params={"event": "e1"})
    assert a != digest_request("GET", "https://api.example.invalid/odds", params={"event": "e2"})
    assert a != digest_request("POST", "https://api.example.invalid/odds", params={"event": "e1"})
    assert a != digest_request("GET", "https://api.example.invalid/other", params={"event": "e1"})


def test_the_request_digest_is_over_the_redacted_form_so_it_is_recomputable_without_the_secret():
    stored_form = digest_request("GET", "https://x.invalid/", headers={"token": "[redacted]"})
    live_form = digest_request("GET", "https://x.invalid/", headers={"token": "s3cret-value"})
    assert stored_form == live_form
