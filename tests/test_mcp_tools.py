"""Tests for MCP tool wiring — verify tools call through to session manager."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest


class TestMCPTools:
    @pytest.mark.asyncio
    async def test_ctx_start_session(self):
        from app.mcp_server import ctx_start_session
        with patch("app.mcp_server._get_manager") as mock_get:
            mgr = AsyncMock()
            mgr.start_session = AsyncMock(return_value={"session_id": "abc", "created_at": "now"})
            mock_get.return_value = mgr
            result = await ctx_start_session("test goal")
            assert result["session_id"] == "abc"
            mgr.start_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_ctx_update(self):
        from app.mcp_server import ctx_update
        with patch("app.mcp_server._get_manager") as mock_get:
            mgr = AsyncMock()
            mgr.update = AsyncMock(return_value={"status": "ok", "component_count": 1})
            mock_get.return_value = mgr
            result = await ctx_update("plan", "- [ ] Step 1")
            assert result["status"] == "ok"

    @pytest.mark.asyncio
    async def test_ctx_get_shadow_no_session(self):
        from app.mcp_server import ctx_get_shadow
        with patch("app.mcp_server._get_manager") as mock_get:
            mgr = AsyncMock()
            mgr.get_active_session_id = AsyncMock(return_value=None)
            mock_get.return_value = mgr
            result = await ctx_get_shadow()
            assert "error" in result

    @pytest.mark.asyncio
    async def test_ctx_abandon(self):
        from app.mcp_server import ctx_abandon_session
        with patch("app.mcp_server._get_manager") as mock_get:
            mgr = AsyncMock()
            mgr.abandon_session = AsyncMock(return_value={"status": "abandoned"})
            mock_get.return_value = mgr
            result = await ctx_abandon_session()
            assert result["status"] == "abandoned"

    @pytest.mark.asyncio
    async def test_ctx_list_sessions(self):
        from app.mcp_server import ctx_list_sessions
        with patch("app.mcp_server._get_manager") as mock_get:
            mgr = AsyncMock()
            mgr.list_sessions = AsyncMock(return_value=[])
            mock_get.return_value = mgr
            result = await ctx_list_sessions()
            assert result["sessions"] == []
