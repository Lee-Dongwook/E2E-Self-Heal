"""GitHub Actions OIDC verification for result uploads."""

from dataclasses import dataclass
from functools import lru_cache
from time import monotonic
from typing import Annotated, Any, cast

import httpx
import jwt
import structlog
from fastapi import Depends, HTTPException, Request, status
from jwt.algorithms import RSAAlgorithm

from product_api.config import Settings, get_settings

GITHUB_ISSUER = "https://token.actions.githubusercontent.com"
GITHUB_JWKS_URL = f"{GITHUB_ISSUER}/.well-known/jwks"
# A token whose key ID is not cached forces a JWKS refetch (GitHub rotated its signing key)
# at most this often, so tokens with made-up key IDs cannot make every request fetch.
FORCED_JWKS_REFRESH_INTERVAL_SECONDS = 30.0
logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UploadIdentity:
    repository_id: int
    full_name: str
    run_id: int
    run_attempt: int
    sha: str
    ref: str


class GithubOidcVerifier:
    """Verifies GitHub JWTs using a short-lived, process-local JWKS cache."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks: dict[str, Any] | None = None
        self._jwks_fetched_at = 0.0
        self._jwks_expires_at = 0.0

    def _fetch_jwks(self) -> dict[str, Any]:
        response = httpx.get(GITHUB_JWKS_URL, timeout=5.0)
        response.raise_for_status()
        jwks: dict[str, Any] = response.json()
        self._jwks = jwks
        self._jwks_fetched_at = monotonic()
        self._jwks_expires_at = self._jwks_fetched_at + self._settings.oidc_jwks_ttl_seconds
        return jwks

    def _signing_key(self, kid: str) -> dict[str, Any] | None:
        """Return the JWK for ``kid``, refetching once (rate-limited) if it isn't cached."""
        jwks = self._jwks
        if jwks is None or monotonic() >= self._jwks_expires_at:
            jwks = self._fetch_jwks()
        jwk = _find_jwk(jwks, kid)
        if (
            jwk is None
            and monotonic() - self._jwks_fetched_at >= FORCED_JWKS_REFRESH_INTERVAL_SECONDS
        ):
            logger.info("oidc_jwks_refreshed", reason="unknown_kid")
            jwk = _find_jwk(self._fetch_jwks(), kid)
        return jwk

    def verify(self, token: str) -> UploadIdentity:
        try:
            kid = jwt.get_unverified_header(token)["kid"]
            jwk = self._signing_key(kid)
            if jwk is None:
                raise jwt.InvalidKeyError("no GitHub signing key matches the token's kid")
            claims = jwt.decode(
                token,
                cast(Any, RSAAlgorithm.from_jwk(jwk)),
                algorithms=["RS256"],
                issuer=GITHUB_ISSUER,
                audience=self._settings.oidc_audience,
                options={
                    "require": [
                        "exp",
                        "nbf",
                        "repository_id",
                        "run_id",
                        "run_attempt",
                        "sha",
                        "ref",
                    ]
                },
            )
            identity = UploadIdentity(
                repository_id=int(claims["repository_id"]),
                full_name=str(claims["repository"]),
                run_id=int(claims["run_id"]),
                run_attempt=int(claims["run_attempt"]),
                sha=str(claims["sha"]),
                ref=str(claims["ref"]),
            )
        except (KeyError, TypeError, ValueError, jwt.PyJWTError, httpx.HTTPError):
            logger.warning("oidc_authentication_failed", reason="invalid_token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid OIDC token"
            ) from None

        owner = identity.full_name.partition("/")[0]
        if (
            self._settings.allowed_repository_owners
            and owner not in self._settings.allowed_repository_owners
        ):
            logger.warning("oidc_authorization_denied", repository_id=identity.repository_id)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="repository owner is not allowed"
            )
        return identity


def _find_jwk(jwks: dict[str, Any], kid: str) -> dict[str, Any] | None:
    return next((key for key in jwks["keys"] if key["kid"] == kid), None)


@lru_cache
def get_oidc_verifier() -> GithubOidcVerifier:
    """One verifier per process, so uploads share its JWKS cache until the TTL expires."""
    return GithubOidcVerifier(get_settings())


def require_upload_auth(
    request: Request, verifier: Annotated[GithubOidcVerifier, Depends(get_oidc_verifier)]
) -> UploadIdentity:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        logger.warning("oidc_authentication_failed", reason="missing_bearer_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token required"
        )
    return verifier.verify(token)
