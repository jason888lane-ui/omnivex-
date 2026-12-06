import pytest
from fastapi import HTTPException

from omnivex.auth import verify_access_token


def test_missing_identity_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("OMNIVEX_OIDC_ISSUER", raising=False)
    monkeypatch.delenv("OMNIVEX_OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("OMNIVEX_OIDC_JWKS_URI", raising=False)

    with pytest.raises(HTTPException) as error:
        verify_access_token("not-a-real-token")

    assert error.value.status_code == 503
