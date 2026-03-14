"""Tests for CortexBridge configuration."""

import os

from app.config import Settings


class TestSettings:
    def test_defaults(self):
        s = Settings()
        assert s.REDIS_URL == "redis://localhost:6379/3"
        assert s.MCP_PORT == 8070
        assert s.SESSION_TTL_DAYS == 7
        assert s.MAX_SESSIONS == 100
        assert s.DEFAULT_AGENT_ID == "default"
        assert s.PLAN_MAX_BYTES == 10240
        assert s.DECISIONS_MAX == 50
        assert s.FILES_MAX == 100

    def test_env_prefix(self):
        os.environ["CB_MCP_PORT"] = "9999"
        try:
            s = Settings()
            assert s.MCP_PORT == 9999
        finally:
            del os.environ["CB_MCP_PORT"]
