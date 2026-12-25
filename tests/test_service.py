import asyncio
import sqlite3
import time

from app.iid import parse_iid
from app.providers.base import ActivationProvider, ProviderErrorCode, ProviderStatus
from app.providers.mock import MockProvider
from app.providers.unavailable import UnavailableProvider
from app.rate_limit import RateLimiter
from app.service import OutcomeKind, RequestService
from tests.conftest import FAIL_IID, REJECT_IID, USER_ID, VALID_IID


class SlowProvider(ActivationProvider):
    name = "slow"

    def __init__(self, delay):
        self.delay = delay

    async def get_confirmation_id(self, iid_digits):
        await asyncio.sleep(self.delay)
        raise AssertionError("should have timed out")


class BrokenProvider(ActivationProvider):
    name = "broken"

    async def get_confirmation_id(self, iid_digits):
        raise RuntimeError("bug")


async def _register(db, user_id=USER_ID):
    await db.upsert_user(user_id, "u", "U")


async def test_success_persists_only_masked_data(settings, db):
    await _register(db)
    service = RequestService(settings, db, MockProvider(0))
    outcome = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    assert outcome.kind is OutcomeKind.COMPLETED
    assert outcome.result.status is ProviderStatus.SUCCESS

    row = await db.get_request(outcome.request_id)
    assert row["status"] == "success" and row["simulated"] == 1 and row["environment"] == "demo"
    assert row["duration_ms"] is not None
    assert VALID_IID not in str(row)

    # The raw IID and the simulated CID must not be anywhere in the database file.
    conn = sqlite3.connect(settings.database_path)
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert VALID_IID not in dump
    assert outcome.result.confirmation_id not in dump


async def test_rejection_and_failure(settings, db):
    await _register(db)
    service = RequestService(settings, db, MockProvider(0))
    r1 = await service.submit(USER_ID, parse_iid(REJECT_IID), "text")
    assert r1.result.status is ProviderStatus.REJECTED
    r2 = await service.submit(USER_ID, parse_iid(FAIL_IID), "text")
    assert r2.result.status is ProviderStatus.FAILED
    assert r2.result.error_code is ProviderErrorCode.UPSTREAM_ERROR
    assert (await db.get_request(r2.request_id))["status"] == "failed"
    assert await db.count_errors() == 1


async def test_timeout(settings, db):
    from dataclasses import replace
    await _register(db)
    service = RequestService(replace(settings, provider_timeout_seconds=0.05), db, SlowProvider(1))
    outcome = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    assert outcome.result.status is ProviderStatus.FAILED
    assert outcome.result.error_code is ProviderErrorCode.TIMEOUT
    assert (await db.get_request(outcome.request_id))["error_code"] == "timeout"


async def test_unexpected_provider_exception_is_contained(settings, db):
    await _register(db)
    service = RequestService(settings, db, BrokenProvider())
    outcome = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    assert outcome.result.status is ProviderStatus.FAILED
    assert outcome.result.error_code is ProviderErrorCode.UNKNOWN
    assert not service.is_user_busy(USER_ID)


async def test_missing_api_configuration_returns_unavailable(settings, db):
    await _register(db)
    service = RequestService(settings, db, UnavailableProvider())
    outcome = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    assert outcome.result.status is ProviderStatus.UNAVAILABLE
    assert (await db.get_request(outcome.request_id))["status"] == "unavailable"


async def test_rate_limit(settings, db):
    await _register(db)
    service = RequestService(settings, db, MockProvider(0), rate_limiter=RateLimiter(2, 60))
    iid = parse_iid(VALID_IID)
    assert (await service.submit(USER_ID, iid, "text")).kind is OutcomeKind.COMPLETED
    assert (await service.submit(USER_ID, iid, "text")).kind is OutcomeKind.COMPLETED
    limited = await service.submit(USER_ID, iid, "text")
    assert limited.kind is OutcomeKind.RATE_LIMITED and limited.retry_after > 0
    # another user is not affected
    await _register(db, USER_ID + 1)
    assert (await service.submit(USER_ID + 1, iid, "text")).kind is OutcomeKind.COMPLETED


async def test_duplicate_and_busy_prevention(settings, db):
    await _register(db)
    await _register(db, USER_ID + 1)
    service = RequestService(settings, db, MockProvider(0.2))
    iid = parse_iid(VALID_IID)
    first = asyncio.create_task(service.submit(USER_ID, iid, "text"))
    await asyncio.sleep(0.02)
    assert service.is_user_busy(USER_ID)
    same_user = await service.submit(USER_ID, parse_iid(REJECT_IID), "text")
    other_user_same_iid = await service.submit(USER_ID + 1, iid, "text")
    assert same_user.kind is OutcomeKind.USER_BUSY
    assert other_user_same_iid.kind is OutcomeKind.DUPLICATE
    assert (await first).kind is OutcomeKind.COMPLETED
    assert not service.is_user_busy(USER_ID)
    stats = await db.stats()
    assert stats["total_requests"] == 1  # duplicates were not processed


async def test_concurrent_users_are_processed_in_parallel(settings, db):
    users = list(range(5000, 5025))
    for uid in users:
        await _register(db, uid)
    provider = MockProvider(0.2)
    service = RequestService(settings, db, provider, max_concurrent=50)
    iids = []
    for i, _ in enumerate(users):
        digits = f"{i:07d}" + VALID_IID[7:]
        iids.append(parse_iid(digits))
    start = time.monotonic()
    outcomes = await asyncio.gather(*(service.submit(u, iid, "text") for u, iid in zip(users, iids)))
    elapsed = time.monotonic() - start
    assert all(o.kind is OutcomeKind.COMPLETED for o in outcomes)
    assert provider.calls == len(users)
    assert elapsed < 2.0, f"requests were serialized ({elapsed:.2f}s)"
    assert len({o.request_id for o in outcomes}) == len(users)
    assert service.active_requests == 0


async def test_graceful_shutdown_waits_for_inflight(settings, db):
    await _register(db)
    service = RequestService(settings, db, MockProvider(0.15))
    task = asyncio.create_task(service.submit(USER_ID, parse_iid(VALID_IID), "text"))
    await asyncio.sleep(0.02)
    await service.shutdown(timeout=2)
    assert task.done() and (task.result()).kind is OutcomeKind.COMPLETED
    after = await service.submit(USER_ID, parse_iid(VALID_IID), "text")
    assert after.kind is OutcomeKind.SHUTTING_DOWN
