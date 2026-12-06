"""OIDC JWT authentication and tenant context extraction.

Tenant claims are accepted only from a cryptographically verified issuer token.
Never accept a tenant identifier from request data as an authorization decision.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str
    issuer: str


@lru_cache(maxsize=4)
def _jwks_client(uri: str) -> PyJWKClient:
    return PyJWKClient(uri, cache_jwk_set=True, lifespan=300, timeout=5)


def verify_access_token(token: str) -> Principal:
    """Verify signature, issuer, audience and required identity/tenant claims."""
    issuer = os.getenv("OMNIVEX_OIDC_ISSUER", "").strip()
    audience = os.getenv("OMNIVEX_OIDC_AUDIENCE", "").strip()
    jwks_uri = os.getenv("OMNIVEX_OIDC_JWKS_URI", "").strip()
    if not issuer or not audience or not jwks_uri:
        raise HTTPException(status_code=503, detail="Identity provider is not configured")

    try:
        signing_key = _jwks_client(jwks_uri).get_signing_key_from_jwt(token)
        claims: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Unable to validate access token") from exc

    subject = claims.get("sub")
    tenant_id = claims.get("omnivex_tenant_id")
    if (not isinstance(subject, str) or not subject.strip() or len(subject) > 256\n            or not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128):
        raise HTTPException(status_code=403, detail="Token lacks required OMNIVEX identity claims")

    return Principal(subject=subject, tenant_id=tenant_id, issuer=issuer)


def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Bearer access token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_access_token(credentials.credentials)
