"""Session management — CRUD, state transitions, Redis transactions."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import redis.asyncio as aioredis

from app.config import Settings


class SessionManager:
    """Manages session lifecycle in Redis with atomic state transitions."""

    def __init__(self, redis: aioredis.Redis, settings: Settings) -> None:
        self._r = redis
        self._s = settings

    # ------------------------------------------------------------------
    # Key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _session_key(sid: str) -> str:
        return f"cb:session:{sid}"

    @staticmethod
    def _active_key(agent_id: str) -> str:
        return f"cb:active:{agent_id}"

    @staticmethod
    def _plan_key(sid: str) -> str:
        return f"cb:session:{sid}:plan"

    @staticmethod
    def _decisions_key(sid: str) -> str:
        return f"cb:session:{sid}:decisions"

    @staticmethod
    def _files_key(sid: str) -> str:
        return f"cb:session:{sid}:files"

    @staticmethod
    def _progress_key(sid: str) -> str:
        return f"cb:session:{sid}:progress"

    @staticmethod
    def _scratch_key(sid: str) -> str:
        return f"cb:session:{sid}:scratch"

    INDEX_KEY = "cb:sessions"

    def _all_session_keys(self, sid: str) -> list[str]:
        return [
            self._session_key(sid),
            self._plan_key(sid),
            self._decisions_key(sid),
            self._files_key(sid),
            self._progress_key(sid),
            self._scratch_key(sid),
        ]

    # ------------------------------------------------------------------
    # Start
    # ------------------------------------------------------------------

    async def start_session(
        self, goal: str, agent_id: str | None = None, tags: list[str] | None = None
    ) -> dict[str, str]:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        session_id = str(uuid.uuid4())[:12]
        now = datetime.now(timezone.utc).isoformat()

        async with self._r.pipeline(transaction=True) as pipe:
            # Pause current active session if any
            current = await self._r.get(self._active_key(agent_id))
            if current:
                pipe.hset(self._session_key(current), "status", "paused")
                pipe.hset(self._session_key(current), "updated_at", now)

            # Create new session
            pipe.hset(self._session_key(session_id), mapping={
                "goal": goal,
                "status": "active",
                "agent_id": agent_id,
                "created_at": now,
                "updated_at": now,
                "tags": json.dumps(tags or []),
                "outcome": "",
                "distillation": "",
            })
            pipe.set(self._active_key(agent_id), session_id)
            pipe.zadd(self.INDEX_KEY, {session_id: datetime.now(timezone.utc).timestamp()})
            await pipe.execute()

        # Enforce MAX_SESSIONS
        await self._enforce_max_sessions()

        return {"session_id": session_id, "created_at": now}

    # ------------------------------------------------------------------
    # Update components
    # ------------------------------------------------------------------

    async def update(
        self,
        category: str,
        content: str,
        key: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        sid = await self._r.get(self._active_key(agent_id))
        if not sid:
            raise ValueError("No active session")

        now = datetime.now(timezone.utc).isoformat()
        count = 0

        if category == "plan":
            if len(content.encode("utf-8")) > self._s.PLAN_MAX_BYTES:
                raise ValueError(f"Plan exceeds {self._s.PLAN_MAX_BYTES} bytes")
            await self._r.set(self._plan_key(sid), content)
            count = 1

        elif category == "decision":
            entry = json.dumps({"timestamp": now, "content": content})
            await self._r.lpush(self._decisions_key(sid), entry)
            await self._r.ltrim(self._decisions_key(sid), 0, self._s.DECISIONS_MAX - 1)
            count = await self._r.llen(self._decisions_key(sid))

        elif category == "file":
            if not key:
                raise ValueError("'key' (file path) is required for file updates")
            entry = json.dumps({"summary": content, "last_action": now})
            await self._r.hset(self._files_key(sid), key, entry)
            count = await self._r.hlen(self._files_key(sid))
            # Evict oldest if over limit (hash doesn't have ordering, so this is best-effort)
            if count > self._s.FILES_MAX:
                all_fields = await self._r.hkeys(self._files_key(sid))
                to_remove = all_fields[: count - self._s.FILES_MAX]
                if to_remove:
                    await self._r.hdel(self._files_key(sid), *to_remove)
                    count = await self._r.hlen(self._files_key(sid))

        elif category == "progress":
            entry = json.dumps({"timestamp": now, "content": content})
            await self._r.lpush(self._progress_key(sid), entry)
            await self._r.ltrim(self._progress_key(sid), 0, self._s.PROGRESS_MAX - 1)
            count = await self._r.llen(self._progress_key(sid))

        elif category == "scratch":
            if not key:
                raise ValueError("'key' is required for scratch updates")
            await self._r.hset(self._scratch_key(sid), key, content)
            count = await self._r.hlen(self._scratch_key(sid))
            if count > self._s.SCRATCH_MAX:
                all_fields = await self._r.hkeys(self._scratch_key(sid))
                to_remove = all_fields[: count - self._s.SCRATCH_MAX]
                if to_remove:
                    await self._r.hdel(self._scratch_key(sid), *to_remove)
                    count = await self._r.hlen(self._scratch_key(sid))

        else:
            raise ValueError(f"Unknown category: {category}")

        # Update timestamp
        await self._r.hset(self._session_key(sid), "updated_at", now)
        await self._r.zadd(self.INDEX_KEY, {sid: datetime.now(timezone.utc).timestamp()})

        return {"status": "ok", "component_count": count}

    # ------------------------------------------------------------------
    # Get session data (for shadow assembly)
    # ------------------------------------------------------------------

    async def get_session_data(self, session_id: str) -> dict[str, Any] | None:
        meta = await self._r.hgetall(self._session_key(session_id))
        if not meta:
            return None
        plan = await self._r.get(self._plan_key(session_id)) or ""
        decisions_raw = await self._r.lrange(self._decisions_key(session_id), 0, -1)
        files_raw = await self._r.hgetall(self._files_key(session_id))
        progress_raw = await self._r.lrange(self._progress_key(session_id), 0, -1)
        scratch = await self._r.hgetall(self._scratch_key(session_id))

        decisions = [json.loads(d) for d in reversed(decisions_raw)]
        progress = [json.loads(p) for p in reversed(progress_raw)]
        files = {k: json.loads(v) for k, v in files_raw.items()}

        return {
            **meta,
            "tags": json.loads(meta.get("tags", "[]")),
            "plan": plan,
            "decisions": decisions,
            "files": files,
            "progress": progress,
            "scratch": scratch,
        }

    async def get_active_session_id(self, agent_id: str | None = None) -> str | None:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        return await self._r.get(self._active_key(agent_id))

    # ------------------------------------------------------------------
    # Complete
    # ------------------------------------------------------------------

    async def complete_session(
        self, session_id: str | None = None, outcome: str | None = None, agent_id: str | None = None
    ) -> dict[str, str]:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        if session_id is None:
            session_id = await self._r.get(self._active_key(agent_id))
        if not session_id:
            raise ValueError("No active session")

        meta = await self._r.hgetall(self._session_key(session_id))
        if not meta:
            raise ValueError(f"Session {session_id} not found")

        now = datetime.now(timezone.utc).isoformat()
        ttl_seconds = self._s.SESSION_TTL_DAYS * 86400

        async with self._r.pipeline(transaction=True) as pipe:
            pipe.hset(self._session_key(session_id), mapping={
                "status": "completed",
                "updated_at": now,
                "outcome": outcome or "",
                "distillation": "pending",
            })
            # Clear active pointer if this is the active session
            if meta.get("agent_id"):
                current_active = await self._r.get(self._active_key(meta["agent_id"]))
                if current_active == session_id:
                    pipe.delete(self._active_key(meta["agent_id"]))
            # Set TTL on all session keys
            for key in self._all_session_keys(session_id):
                pipe.expire(key, ttl_seconds)
            await pipe.execute()

        return {"status": "completed", "session_id": session_id}

    # ------------------------------------------------------------------
    # Abandon
    # ------------------------------------------------------------------

    async def abandon_session(
        self, session_id: str | None = None, agent_id: str | None = None
    ) -> dict[str, str]:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        if session_id is None:
            session_id = await self._r.get(self._active_key(agent_id))
        if not session_id:
            raise ValueError("No active session")

        meta = await self._r.hgetall(self._session_key(session_id))
        if not meta:
            raise ValueError(f"Session {session_id} not found")

        now = datetime.now(timezone.utc).isoformat()
        ttl_seconds = self._s.SESSION_TTL_DAYS * 86400

        async with self._r.pipeline(transaction=True) as pipe:
            pipe.hset(self._session_key(session_id), mapping={
                "status": "abandoned",
                "updated_at": now,
            })
            if meta.get("agent_id"):
                current_active = await self._r.get(self._active_key(meta["agent_id"]))
                if current_active == session_id:
                    pipe.delete(self._active_key(meta["agent_id"]))
            for key in self._all_session_keys(session_id):
                pipe.expire(key, ttl_seconds)
            await pipe.execute()

        return {"status": "abandoned", "session_id": session_id}

    # ------------------------------------------------------------------
    # Resume
    # ------------------------------------------------------------------

    async def resume_session(self, session_id: str, agent_id: str | None = None) -> dict[str, Any]:
        agent_id = agent_id or self._s.DEFAULT_AGENT_ID
        meta = await self._r.hgetall(self._session_key(session_id))
        if not meta:
            raise ValueError(f"Session {session_id} not found")
        if meta.get("status") in ("completed", "abandoned"):
            raise ValueError(f"Cannot resume {meta['status']} session")

        now = datetime.now(timezone.utc).isoformat()

        async with self._r.pipeline(transaction=True) as pipe:
            # Pause current active
            current = await self._r.get(self._active_key(agent_id))
            if current and current != session_id:
                pipe.hset(self._session_key(current), "status", "paused")
                pipe.hset(self._session_key(current), "updated_at", now)
            # Activate target
            pipe.hset(self._session_key(session_id), mapping={
                "status": "active",
                "agent_id": agent_id,
                "updated_at": now,
            })
            pipe.set(self._active_key(agent_id), session_id)
            # Remove TTL (in case it was set during a previous pause/abandon)
            for key in self._all_session_keys(session_id):
                pipe.persist(key)
            await pipe.execute()

        return {"status": "active", "session_id": session_id}

    # ------------------------------------------------------------------
    # List
    # ------------------------------------------------------------------

    async def list_sessions(
        self, status: str | None = None, agent_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        # Get session IDs from index (newest first)
        all_ids = await self._r.zrevrangebyscore(self.INDEX_KEY, "+inf", "-inf", start=0, num=limit * 2)
        results = []
        for sid in all_ids:
            if len(results) >= limit:
                break
            meta = await self._r.hgetall(self._session_key(sid))
            if not meta:
                # Expired — clean up index entry
                await self._r.zrem(self.INDEX_KEY, sid)
                continue
            if status and meta.get("status") != status:
                continue
            if agent_id and meta.get("agent_id") != agent_id:
                continue
            results.append({
                "session_id": sid,
                "goal": meta.get("goal", ""),
                "status": meta.get("status", ""),
                "created_at": meta.get("created_at", ""),
                "updated_at": meta.get("updated_at", ""),
                "agent_id": meta.get("agent_id", ""),
            })
        return results

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def _enforce_max_sessions(self) -> None:
        count = await self._r.zcard(self.INDEX_KEY)
        if count <= self._s.MAX_SESSIONS:
            return
        # Get oldest sessions
        oldest = await self._r.zrange(self.INDEX_KEY, 0, count - self._s.MAX_SESSIONS - 1)
        for sid in oldest:
            meta = await self._r.hgetall(self._session_key(sid))
            if not meta or meta.get("status") in ("completed", "abandoned"):
                for key in self._all_session_keys(sid):
                    await self._r.delete(key)
                await self._r.zrem(self.INDEX_KEY, sid)

    async def set_distillation_status(self, session_id: str, status: str) -> None:
        await self._r.hset(self._session_key(session_id), "distillation", status)
