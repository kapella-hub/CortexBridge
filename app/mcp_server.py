"""CortexBridge MCP Server — shadow context tools for AI agents."""

from __future__ import annotations

import os

from fastmcp import FastMCP

from app.config import get_settings
from app.distiller import Distiller
from app.redis_client import get_redis, close_redis
from app.session import SessionManager
from app.shadow import assemble_shadow

MCP_HOST = os.getenv("CB_MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("CB_MCP_PORT", "8070"))

mcp = FastMCP("CortexBridge")


async def _get_manager() -> SessionManager:
    r = await get_redis()
    return SessionManager(r, get_settings())


@mcp.tool()
async def ctx_start_session(
    goal: str, agent_id: str = "default", tags: list[str] | None = None
) -> dict:
    """Start a new working session with a goal description.

    Call this when beginning a new task. If you already have an active session,
    it will be automatically paused.

    Args:
        goal: What you are trying to accomplish (e.g., "implement namespace normalization").
        agent_id: Your agent identifier (use different IDs for parallel terminals).
        tags: Optional categorization tags.
    """
    mgr = await _get_manager()
    return await mgr.start_session(goal, agent_id=agent_id, tags=tags)


@mcp.tool()
async def ctx_update(
    category: str, content: str, key: str | None = None, agent_id: str = "default"
) -> dict:
    """Update your working context with new information.

    Call this as you work to record your plan, decisions, file knowledge, and progress.
    This data persists across context compressions and session restarts.

    Args:
        category: What to update — "plan", "decision", "file", "progress", or "scratch".
        content: The content to store. For "plan", send the full current plan (Markdown checklist).
        key: Required for "file" (file path) and "scratch" (entry name). Ignored for others.
        agent_id: Your agent identifier.
    """
    mgr = await _get_manager()
    return await mgr.update(category, content, key=key, agent_id=agent_id)


@mcp.tool()
async def ctx_get_shadow(session_id: str | None = None, agent_id: str = "default") -> dict:
    """Retrieve your full working context as a Markdown document.

    Call this after context compression or when starting a new conversation to restore
    your working state. Returns everything: your plan, decisions, file knowledge,
    progress, and scratchpad.

    Args:
        session_id: Specific session to retrieve (defaults to your active session).
        agent_id: Your agent identifier.
    """
    mgr = await _get_manager()
    if session_id is None:
        session_id = await mgr.get_active_session_id(agent_id)
    if not session_id:
        return {"error": "No active session. Start one with ctx_start_session."}

    data = await mgr.get_session_data(session_id)
    if not data:
        return {"error": f"Session {session_id} not found."}

    shadow = assemble_shadow(data)
    return {
        "session_id": session_id,
        "goal": data.get("goal", ""),
        "status": data.get("status", ""),
        "shadow": shadow,
    }


@mcp.tool()
async def ctx_complete_session(
    session_id: str | None = None, outcome: str | None = None, agent_id: str = "default"
) -> dict:
    """Mark the current session as completed and save learnings to long-term memory.

    Call this when your task is done. The session is distilled into a NexusCortex memory
    so future sessions can benefit from what you learned.

    Args:
        session_id: Session to complete (defaults to active session).
        outcome: Summary of what was accomplished.
        agent_id: Your agent identifier.
    """
    mgr = await _get_manager()
    result = await mgr.complete_session(session_id=session_id, outcome=outcome, agent_id=agent_id)
    sid = result["session_id"]

    # Distill to NexusCortex
    data = await mgr.get_session_data(sid)
    if data:
        distiller = Distiller(get_settings())
        dist_result = await distiller.distill(data, outcome=outcome)
        await mgr.set_distillation_status(sid, dist_result["status"])
        result["distillation"] = dist_result["status"]
        if dist_result.get("nexus_memory_id"):
            result["nexus_memory_id"] = dist_result["nexus_memory_id"]
    else:
        result["distillation"] = "failed"

    return result


@mcp.tool()
async def ctx_abandon_session(session_id: str | None = None, agent_id: str = "default") -> dict:
    """Abandon a session without saving to long-term memory.

    Use this for sessions started by mistake or no longer relevant.

    Args:
        session_id: Session to abandon (defaults to active session).
        agent_id: Your agent identifier.
    """
    mgr = await _get_manager()
    return await mgr.abandon_session(session_id=session_id, agent_id=agent_id)


@mcp.tool()
async def ctx_list_sessions(
    status: str | None = None, agent_id: str | None = None, limit: int = 10
) -> dict:
    """List recent sessions.

    Args:
        status: Filter by status — "active", "paused", "completed", "abandoned".
        agent_id: Filter by agent ID.
        limit: Maximum number of sessions to return.
    """
    mgr = await _get_manager()
    sessions = await mgr.list_sessions(status=status, agent_id=agent_id, limit=limit)
    return {"sessions": sessions}


@mcp.tool()
async def ctx_resume_session(session_id: str, agent_id: str = "default") -> dict:
    """Resume a paused session and get its working context.

    Args:
        session_id: The session ID to resume.
        agent_id: Your agent identifier.
    """
    mgr = await _get_manager()
    await mgr.resume_session(session_id, agent_id=agent_id)

    data = await mgr.get_session_data(session_id)
    if not data:
        return {"error": f"Session {session_id} not found after resume."}

    shadow = assemble_shadow(data)
    return {
        "session_id": session_id,
        "goal": data.get("goal", ""),
        "status": "active",
        "shadow": shadow,
    }


if __name__ == "__main__":
    mcp.run(transport="http", host=MCP_HOST, port=MCP_PORT, stateless_http=True)
