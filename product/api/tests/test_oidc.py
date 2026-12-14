"""Unit tests for GitHub Actions OIDC verification without network access."""

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any, cast

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from jwt.algorithms import RSAAlgorithm

from product_api.config import Settings, get_settings
from product_api.oidc import (
    FORCED_JWKS_REFRESH_INTERVAL_SECONDS,
    GITHUB_ISSUER,
    GithubOidcVerifier,
    get_oidc_verifier,
)

JWKS_TTL_SECONDS = Settings.model_fields["oidc_jwks_ttl_seconds"].default


@pytest.fixture
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _public_jwk(key: rsa.RSAPrivateKey, kid: str) -> dict[str, Any]:
    jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk["kid"] = kid
    return jwk


@dataclass
class FakeGithubJwks:
    """GitHub's JWKS endpoint: serves ``keys`` as they are at fetch time and counts fetches.

    ``unavailable`` makes fetches fail; a set ``hold`` keeps each fetch open until released,
    and ``fetching`` is set once a fetch is under way.
    """

    keys: list[dict[str, Any]]
    fetches: int = 0
    unavailable: bool = False
    hold: threading.Event | None = None
    fetching: threading.Event = field(default_factory=threading.Event)


@dataclass
class Clock:
    now: float = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def github_jwks(monkeypatch: pytest.MonkeyPatch, key: rsa.RSAPrivateKey) -> FakeGithubJwks:
    jwks = FakeGithubJwks(keys=[_public_jwk(key, "test-key")])

    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, list[dict[str, Any]]]:
            return {"keys": list(jwks.keys)}

    def fake_get(url: str, **kwargs: Any) -> Response:
        jwks.fetches += 1
        jwks.fetching.set()
        if jwks.hold is not None:
            jwks.hold.wait()  # until released; the helper always releases it in ``finally``
        if jwks.unavailable:
            raise httpx.ConnectError("GitHub unavailable")
        return Response()

    monkeypatch.setattr("product_api.oidc.httpx.get", fake_get)
    return jwks


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr("product_api.oidc.monotonic", fake)
    return fake


@pytest.fixture
def verifier(github_jwks: FakeGithubJwks) -> GithubOidcVerifier:
    """A verifier whose JWKS fetches are served by ``github_jwks``."""
    return GithubOidcVerifier(
        Settings(database_url="postgresql+psycopg://unused", oidc_audience="test")
    )


def _token(key: rsa.RSAPrivateKey, kid: str = "test-key", **overrides: Any) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "iss": GITHUB_ISSUER,
        "aud": "test",
        "exp": now + timedelta(minutes=5),
        "nbf": now - timedelta(seconds=1),
        "repository_id": "123456",
        "repository": "acme/storefront",
        "run_id": "98765",
        "run_attempt": "1",
        "sha": "a" * 40,
        "ref": "refs/heads/main",
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def test_valid_github_token_exposes_signed_identity(
    verifier: GithubOidcVerifier, key: rsa.RSAPrivateKey
) -> None:
    identity = verifier.verify(_token(key))

    assert identity.repository_id == 123456
    assert identity.full_name == "acme/storefront"
    assert identity.run_id == 98765


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": datetime.now(UTC) - timedelta(seconds=1)},
        {"aud": "wrong"},
        {"iss": "https://issuer.example"},
    ],
)
def test_invalid_claims_are_rejected(
    verifier: GithubOidcVerifier, key: rsa.RSAPrivateKey, overrides: dict[str, Any]
) -> None:
    with pytest.raises(HTTPException) as error:
        verifier.verify(_token(key, **overrides))
    assert error.value.detail == "invalid OIDC token"


def test_uploads_reuse_the_cached_signing_keys(
    monkeypatch: pytest.MonkeyPatch, key: rsa.RSAPrivateKey, github_jwks: FakeGithubJwks
) -> None:
    monkeypatch.setenv("PRODUCT_API_DATABASE_URL", "postgresql+psycopg://unused")
    monkeypatch.setenv("PRODUCT_API_OIDC_AUDIENCE", "test")
    get_settings.cache_clear()
    get_oidc_verifier.cache_clear()
    try:
        for _ in range(2):
            get_oidc_verifier().verify(_token(key))
    finally:
        get_settings.cache_clear()
        get_oidc_verifier.cache_clear()

    assert github_jwks.fetches == 1


def test_token_signed_with_a_rotated_key_is_accepted_before_the_cache_expires(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    github_jwks.keys.append(_public_jwk(rotated, "rotated-key"))
    clock.now += FORCED_JWKS_REFRESH_INTERVAL_SECONDS  # still well inside the 300 s TTL

    identity = verifier.verify(_token(rotated, kid="rotated-key"))

    assert identity.full_name == "acme/storefront"
    assert github_jwks.fetches == 2


def test_unknown_key_ids_cannot_force_a_fetch_on_every_request(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    clock.now += FORCED_JWKS_REFRESH_INTERVAL_SECONDS

    for _ in range(5):
        with pytest.raises(HTTPException) as error:
            verifier.verify(_token(key, kid="made-up"))
        assert error.value.detail == "invalid OIDC token"
        clock.now += 1

    assert github_jwks.fetches == 2


def test_failed_refetches_are_rate_limited_too(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    clock.now += FORCED_JWKS_REFRESH_INTERVAL_SECONDS
    github_jwks.unavailable = True

    for _ in range(5):
        with pytest.raises(HTTPException) as error:
            verifier.verify(_token(key, kid="made-up"))
        assert error.value.detail == "invalid OIDC token"
        clock.now += 1

    assert github_jwks.fetches == 2


class ArrivalSignallingLock:
    """Wraps the verifier's fetch lock and signals each request that reaches it."""

    def __init__(self, lock: threading.Lock, arrived: threading.Semaphore) -> None:
        self._lock = lock
        self._arrived = arrived

    def __enter__(self) -> None:
        self._arrived.release()
        self._lock.acquire()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._lock.release()


def _verify_while_a_fetch_is_in_flight(
    verifier: GithubOidcVerifier, github_jwks: FakeGithubJwks, token: str, requests: int = 8
) -> tuple[int, list[Future[Any]]]:
    """Verify ``token`` on ``requests`` threads while the first one's JWKS fetch is held.

    The fetch is released only after every request has reached the verifier's fetch lock.
    Returns the fetch count just before the release, and every request's future.
    """
    arrived = threading.Semaphore(0)
    state = cast(Any, verifier)
    state._fetch_lock = ArrivalSignallingLock(state._fetch_lock, arrived)
    hold = github_jwks.hold = threading.Event()
    github_jwks.fetching.clear()
    with ThreadPoolExecutor(max_workers=requests) as pool:
        try:
            first = pool.submit(verifier.verify, token)
            assert github_jwks.fetching.wait(timeout=5), "the first request never started a fetch"
            others = [pool.submit(verifier.verify, token) for _ in range(requests - 1)]
            all_arrived = all(arrived.acquire(timeout=5) for _ in range(requests))
            fetches_while_held = github_jwks.fetches
        finally:
            hold.set()
    assert all_arrived, "not every request reached the fetch lock while the fetch was held"
    return fetches_while_held, [first, *others]


def test_overlapping_unknown_key_ids_share_one_forced_refetch(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    clock.now += FORCED_JWKS_REFRESH_INTERVAL_SECONDS

    fetches_while_held, futures = _verify_while_a_fetch_is_in_flight(
        verifier, github_jwks, _token(key, kid="made-up")
    )

    assert fetches_while_held == 2
    assert github_jwks.fetches == 2
    assert all(_rejected(future) for future in futures)


def test_overlapping_uploads_signed_with_a_rotated_key_all_wait_for_the_refetch(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    github_jwks.keys.append(_public_jwk(rotated, "rotated-key"))
    clock.now += FORCED_JWKS_REFRESH_INTERVAL_SECONDS

    _, futures = _verify_while_a_fetch_is_in_flight(
        verifier, github_jwks, _token(rotated, kid="rotated-key")
    )

    assert [future.exception() for future in futures] == [None] * len(futures)
    assert github_jwks.fetches == 2


def test_requests_on_an_expired_cache_share_one_fetch(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    clock.now += JWKS_TTL_SECONDS

    fetches_while_held, futures = _verify_while_a_fetch_is_in_flight(
        verifier, github_jwks, _token(key)
    )

    # No second fetch overlaps the first, so no older key set can publish over a newer one.
    assert fetches_while_held == 2
    assert [future.exception() for future in futures] == [None] * len(futures)
    assert github_jwks.fetches == 2


def test_waiting_requests_share_a_fetch_when_caching_is_disabled(
    github_jwks: FakeGithubJwks, key: rsa.RSAPrivateKey
) -> None:
    verifier = GithubOidcVerifier(
        Settings(
            database_url="postgresql+psycopg://unused",
            oidc_audience="test",
            oidc_jwks_ttl_seconds=0,
        )
    )

    _, futures = _verify_while_a_fetch_is_in_flight(verifier, github_jwks, _token(key))

    assert [future.exception() for future in futures] == [None] * len(futures)
    assert github_jwks.fetches == 1


def test_requests_waiting_on_a_failed_fetch_do_not_fetch_again(
    verifier: GithubOidcVerifier,
    key: rsa.RSAPrivateKey,
    github_jwks: FakeGithubJwks,
    clock: Clock,
) -> None:
    verifier.verify(_token(key))
    clock.now += JWKS_TTL_SECONDS
    github_jwks.unavailable = True

    _, futures = _verify_while_a_fetch_is_in_flight(verifier, github_jwks, _token(key))

    assert all(_rejected(future) for future in futures)
    assert github_jwks.fetches == 2


def _rejected(future: Future[Any]) -> bool:
    error = future.exception()
    return isinstance(error, HTTPException) and error.detail == "invalid OIDC token"


def test_bad_signature_is_rejected(verifier: GithubOidcVerifier, key: rsa.RSAPrivateKey) -> None:
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    with pytest.raises(HTTPException) as error:
        verifier.verify(_token(other_key))
    assert error.value.detail == "invalid OIDC token"
