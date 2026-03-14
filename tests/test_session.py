"""Tests for session management."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.session import SessionManager


@pytest.fixture
def settings():
    return Settings()


@pytest.fixture
def manager(mock_redis, settings):
    return SessionManager(mock_redis, settings)


class TestStartSession:
    @pytest.mark.asyncio
    async def test_creates_session(self, manager, mock_redis):
        result = await manager.start_session("implement feature X")
        assert "session_id" in result
        assert "created_at" in result
        # Pipeline was used for atomic operation
        mock_redis.pipeline.assert_called()

    @pytest.mark.asyncio
    async def test_pauses_existing_active_session(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="old-session-id")
        result = await manager.start_session("new task")
        assert "session_id" in result


class TestGetActiveSession:
    @pytest.mark.asyncio
    async def test_returns_none_when_no_active(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value=None)
        result = await manager.get_active_session_id()
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_session_id(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        result = await manager.get_active_session_id()
        assert result == "sess-123"


class TestUpdateComponent:
    @pytest.mark.asyncio
    async def test_update_plan(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        result = await manager.update("plan", "- [ ] Step 1\n- [ ] Step 2")
        assert result["status"] == "ok"

    @pytest.mark.asyncio
    async def test_update_plan_rejects_oversized(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        huge_plan = "x" * 20000
        with pytest.raises(ValueError, match="exceeds"):
            await manager.update("plan", huge_plan)

    @pytest.mark.asyncio
    async def test_update_decision_appends(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        mock_redis.llen = AsyncMock(return_value=5)
        result = await manager.update("decision", "chose approach A")
        assert result["status"] == "ok"
        assert result["component_count"] == 5

    @pytest.mark.asyncio
    async def test_update_file_upserts(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        mock_redis.hlen = AsyncMock(return_value=3)
        result = await manager.update("file", "added function X", key="app/main.py")
        assert result["status"] == "ok"

    @pytest.mark.asyncio
    async def test_update_requires_active_session(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value=None)
        with pytest.raises(ValueError, match="No active session"):
            await manager.update("plan", "test")

    @pytest.mark.asyncio
    async def test_update_file_requires_key(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        with pytest.raises(ValueError, match="key"):
            await manager.update("file", "summary")

    @pytest.mark.asyncio
    async def test_update_scratch_requires_key(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        with pytest.raises(ValueError, match="key"):
            await manager.update("scratch", "value")


class TestCompleteSession:
    @pytest.mark.asyncio
    async def test_marks_completed(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        mock_redis.hgetall = AsyncMock(return_value={"goal": "test", "status": "active", "agent_id": "default"})
        result = await manager.complete_session()
        assert result["status"] == "completed"
        mock_redis.pipeline.assert_called()

    @pytest.mark.asyncio
    async def test_requires_active_session(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value=None)
        with pytest.raises(ValueError, match="No active session"):
            await manager.complete_session()


class TestAbandonSession:
    @pytest.mark.asyncio
    async def test_marks_abandoned(self, manager, mock_redis):
        mock_redis.get = AsyncMock(return_value="sess-123")
        mock_redis.hgetall = AsyncMock(return_value={"goal": "test", "status": "active", "agent_id": "default"})
        result = await manager.abandon_session()
        assert result["status"] == "abandoned"


class TestResumeSession:
    @pytest.mark.asyncio
    async def test_resumes_paused_session(self, manager, mock_redis):
        mock_redis.hgetall = AsyncMock(return_value={
            "goal": "old task", "status": "paused", "agent_id": "default",
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
            "tags": "[]",
        })
        result = await manager.resume_session("sess-old")
        assert result["status"] == "active"

    @pytest.mark.asyncio
    async def test_resume_rejects_completed(self, manager, mock_redis):
        mock_redis.hgetall = AsyncMock(return_value={"status": "completed"})
        with pytest.raises(ValueError, match="Cannot resume"):
            await manager.resume_session("sess-done")


class TestListSessions:
    @pytest.mark.asyncio
    async def test_returns_sessions(self, manager, mock_redis):
        mock_redis.zrevrangebyscore = AsyncMock(return_value=["sess-1", "sess-2"])
        mock_redis.hgetall = AsyncMock(return_value={
            "goal": "task", "status": "active", "agent_id": "default",
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
            "tags": "[]",
        })
        result = await manager.list_sessions()
        assert len(result) == 2
