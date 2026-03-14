"""Tests for NexusCortex distillation."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch, MagicMock

import httpx
import pytest

from app.config import Settings
from app.distiller import Distiller


@pytest.fixture
def distiller():
    return Distiller(Settings())


class TestBuildPayload:
    def test_builds_action_from_goal_and_plan(self, distiller):
        data = {
            "goal": "fix auth bug",
            "plan": "- [x] Step 1: find bug\n- [x] Step 2: fix it\n- [ ] Step 3: test",
            "decisions": [{"timestamp": "t", "content": "used approach A"}],
            "progress": [{"timestamp": "t", "content": "done"}],
            "tags": ["auth", "bugfix"],
        }
        payload = distiller.build_payload(data, outcome="bug fixed")
        assert "fix auth bug" in payload["action"]
        assert payload["outcome"] == "bug fixed"
        assert "approach A" in payload["resolution"]
        assert "cortexbridge" in payload["tags"]

    def test_uses_last_progress_when_no_outcome(self, distiller):
        data = {
            "goal": "task",
            "plan": "",
            "decisions": [],
            "progress": [{"timestamp": "t", "content": "last thing done"}],
            "tags": [],
        }
        payload = distiller.build_payload(data)
        assert payload["outcome"] == "last thing done"

    def test_fallback_outcome(self, distiller):
        data = {"goal": "task", "plan": "", "decisions": [], "progress": [], "tags": []}
        payload = distiller.build_payload(data)
        assert payload["outcome"] == "Session completed"


class TestDistill:
    @pytest.mark.asyncio
    async def test_successful_distillation(self, distiller):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "stored", "vector_id": "v-123"}
        mock_response.raise_for_status = MagicMock()

        with patch("app.distiller.httpx.AsyncClient") as MockClient:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.post = AsyncMock(return_value=mock_response)
            MockClient.return_value = mock_client

            result = await distiller.distill(
                {"goal": "t", "plan": "", "decisions": [], "progress": [], "tags": []},
            )
            assert result["status"] == "success"
            assert result["nexus_memory_id"] == "v-123"

    @pytest.mark.asyncio
    async def test_failed_distillation(self, distiller):
        with patch("app.distiller.httpx.AsyncClient") as MockClient:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client.post = AsyncMock(side_effect=httpx.RequestError("down"))
            MockClient.return_value = mock_client

            result = await distiller.distill(
                {"goal": "t", "plan": "", "decisions": [], "progress": [], "tags": []},
            )
            assert result["status"] == "failed"
