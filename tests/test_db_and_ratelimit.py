from app.db import Database
from app.rate_limit import RateLimiter
from tests.conftest import USER_ID


async def test_user_registration_and_update(db):
    u = await db.upsert_user(USER_ID, "maria", "Maria", "pt-br", False)
    assert u["telegram_id"] == USER_ID and u["is_admin"] == 0 and u["is_blocked"] == 0
    u2 = await db.upsert_user(USER_ID, "maria2", "Maria S", "pt-br", True)
    assert u2["username"] == "maria2" and u2["is_admin"] == 1 and u2["created_at"] == u["created_at"]
    assert await db.count_users() == 1
    assert (await db.find_user_by_username("@MARIA2"))["telegram_id"] == USER_ID


async def test_block_unblock_including_unknown_user(db):
    assert await db.set_blocked(999, True, "spam")
    assert await db.is_blocked(999)
    assert (await db.get_user(999))["blocked_reason"] == "spam"
    await db.set_blocked(999, False)
    assert not await db.is_blocked(999)
    # Blocked flag survives a profile update
    await db.set_blocked(USER_ID, True)
    await db.upsert_user(USER_ID, "x", "X")
    assert await db.is_blocked(USER_ID)


async def test_maintenance_setting_persists(settings, db):
    assert not await db.is_maintenance()
    await db.set_maintenance(True)
    db.close()
    reopened = Database(settings.database_path)
    assert await reopened.is_maintenance()
    reopened.close()


async def test_requests_history_errors_and_stats(db):
    await db.upsert_user(USER_ID, "m", "M")
    r1 = await db.create_request(USER_ID, "h1", "012******234 (63 díg.)", "text", "mock", "demo", True)
    r2 = await db.create_request(USER_ID, "h2", "012******234 (63 díg.)", "image", "mock", "demo", True)
    await db.finish_request(r1, "success", None, 10)
    await db.finish_request(r2, "failed", "timeout", 20)
    await db.log_error("timeout", "x", USER_ID, r2)

    history = await db.user_history(USER_ID)
    assert [h["id"] for h in history] == [r2, r1]
    assert history[0]["created_at"]
    assert await db.user_counts(USER_ID) == {"success": 1, "failed": 1}

    stats = await db.stats()
    assert stats["users"] == 1 and stats["total_requests"] == 2 and stats["requests_today"] == 2
    assert stats["by_status"] == {"success": 1, "failed": 1}
    assert stats["demo"] == {"success": 1, "failed": 1}
    assert stats["by_source"] == {"text": 1, "image": 1}
    assert stats["errors"] == 1

    users = await db.list_users()
    assert users[0]["request_count"] == 2


async def test_finish_request_rejects_unknown_status(db):
    import pytest
    await db.upsert_user(USER_ID)
    rid = await db.create_request(USER_ID, "h", "m", "text", "mock", "demo", True)
    with pytest.raises(ValueError):
        await db.finish_request(rid, "weird")


async def test_interrupted_requests_are_recovered_on_startup(settings, db):
    await db.upsert_user(USER_ID)
    rid = await db.create_request(USER_ID, "h", "m", "text", "mock", "demo", True)
    db.close()
    reopened = Database(settings.database_path)
    row = await reopened.get_request(rid)
    assert row["status"] == "failed" and row["error_code"] == "interrupted"
    reopened.close()


async def test_admin_audit_log(db):
    await db.log_admin_action(1, "block", "2")
    rows = db._fetchall("SELECT * FROM admin_actions")
    assert rows[0]["action"] == "block" and rows[0]["target"] == "2"


class TestRateLimiter:
    def test_sliding_window(self):
        now = [0.0]
        rl = RateLimiter(3, 10, clock=lambda: now[0])
        assert [rl.check(1) for _ in range(3)] == [0, 0, 0]
        assert rl.check(1) == 10
        now[0] = 4
        assert rl.check(1) == 6
        now[0] = 10.0
        assert rl.check(1) == 0  # oldest hit expired
        assert rl.check(2) == 0  # independent users

    def test_reset(self):
        rl = RateLimiter(1, 60)
        rl.check(1)
        assert rl.check(1) > 0
        rl.reset(1)
        assert rl.check(1) == 0
