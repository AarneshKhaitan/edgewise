"""The fail-closed authentication boundary (A-10), at the unit level.

SEC-07 and PROC-04 stay at foundation: the boundary is real, but the claim needs Clerk
(Phase 10), per docs/testing/WAVE-01-ACCEPTANCE.md section 8.
"""

import pytest
from pydantic import ValidationError

from app.api.auth import (
    DEV_IDENTITIES,
    AuthError,
    Principal,
    bearer_token,
    require_privileged,
    require_provisioned,
    resolve_principal,
)
from app.api.errors import ApiError
from app.core.config import Settings

pytestmark = pytest.mark.req("SEC-07", "PROC-04", level="foundation")

ANALYST = Principal("u1", "Ann Analyst", provisioned=True)
ADMIN = Principal("u2", "Ada Admin", provisioned=True, privileged=True)
PENDING = Principal(None, None, provisioned=False)


class FakeVerifier:
    def __init__(self, table):
        self.table = table

    def verify(self, token):
        try:
            return self.table[token]
        except KeyError:
            raise AuthError("bad token") from None


def settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def code_of(call):
    with pytest.raises(ApiError) as err:
        call()
    return err.value.code, err.value.status


# --- the default is deny -----------------------------------------------------------------------------


def test_auth_mode_defaults_to_required():
    assert settings().auth_mode == "required"


def test_required_with_no_verifier_answers_501_never_a_principal():
    assert code_of(lambda: resolve_principal(settings(), None, "Bearer anything")) == (
        "not_implemented",
        501,
    )
    assert code_of(lambda: resolve_principal(settings(), None, None)) == ("not_implemented", 501)


# --- disabled is explicit and development-only ----------------------------------------------------------


def test_disabled_serves_a_fixed_development_identity():
    s = settings(auth_mode="disabled")
    assert resolve_principal(s, None, None) == DEV_IDENTITIES["analyst"]
    assert resolve_principal(s, None, "Bearer ignored") == DEV_IDENTITIES["analyst"]


@pytest.mark.parametrize("identity", ["analyst", "privileged", "pending"])
def test_the_development_identity_is_selected_by_configuration(identity):
    s = settings(auth_mode="disabled", dev_identity=identity)
    assert resolve_principal(s, None, None) == DEV_IDENTITIES[identity]


@pytest.mark.parametrize("environment", ["staging", "production", "test", "Development"])
def test_startup_refuses_disabled_outside_development(environment):
    with pytest.raises(ValidationError, match="development only"):
        Settings(
            _env_file=None,
            environment=environment,
            auth_mode="disabled",
            database_url="postgresql://u:p@db/x",
            redis_url="redis://r:6379/0",
        )


def test_disabled_is_accepted_in_development():
    assert settings(environment="development", auth_mode="disabled").auth_mode == "disabled"


def test_required_is_accepted_outside_development():
    s = Settings(
        _env_file=None,
        environment="production",
        database_url="postgresql://u:p@db/x",
        redis_url="redis://r:6379/0",
    )
    assert s.auth_mode == "required"


def test_an_unknown_auth_mode_is_not_silently_treated_as_disabled():
    with pytest.raises(ValidationError):
        settings(auth_mode="off")


# --- required with a verifier ----------------------------------------------------------------------------


@pytest.fixture
def verifier():
    return FakeVerifier({"good": ANALYST, "admin": ADMIN, "pending": PENDING})


def test_a_missing_or_malformed_token_is_unauthenticated(verifier):
    for header in (None, "", "Bearer", "Bearer ", "Basic good", "good", "Token good"):
        assert code_of(lambda h=header: resolve_principal(settings(), verifier, h)) == (
            "unauthenticated",
            401,
        )


def test_a_token_that_does_not_verify_is_unauthenticated_without_saying_why(verifier):
    code, status = code_of(lambda: resolve_principal(settings(), verifier, "Bearer forged"))
    assert (code, status) == ("unauthenticated", 401)
    with pytest.raises(ApiError) as err:
        resolve_principal(settings(), verifier, "Bearer forged")
    assert "bad token" not in err.value.message and err.value.__cause__ is None


def test_a_valid_token_resolves_the_principal_the_verifier_returned(verifier):
    assert resolve_principal(settings(), verifier, "Bearer good") == ANALYST
    assert (
        resolve_principal(settings(), verifier, "bearer good") == ANALYST
    )  # scheme is case-insensitive


def test_bearer_token_parsing():
    assert bearer_token("Bearer abc") == "abc"
    assert bearer_token("Bearer  abc  ") == "abc"
    assert bearer_token("Bearer") is None and bearer_token(None) is None


# --- provisioning and privilege ---------------------------------------------------------------------------


def test_a_pending_principal_is_denied_protected_data():
    assert require_provisioned(ANALYST) == ANALYST
    assert code_of(lambda: require_provisioned(PENDING)) == ("forbidden", 403)


def test_privilege_is_the_servers_view_and_a_pending_admin_flag_is_not_enough():
    assert require_privileged(ADMIN) == ADMIN
    assert code_of(lambda: require_privileged(ANALYST)) == ("forbidden", 403)
    sneaky = Principal(None, None, provisioned=False, privileged=True)
    assert code_of(lambda: require_privileged(sneaky)) == ("forbidden", 403)
