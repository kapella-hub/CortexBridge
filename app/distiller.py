"""Distillation — converts session data to NexusCortex memories."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class Distiller:
    """Distills completed session data into NexusCortex long-term memory."""

    def __init__(self, settings: Settings) -> None:
        self._api_url = settings.NEXUS_API_URL
        self._api_key = settings.NEXUS_API_KEY
        self._namespace = settings.NEXUS_NAMESPACE

    def build_payload(self, data: dict[str, Any], outcome: str | None = None) -> dict[str, Any]:
        """Build the /memory/learn payload from session data."""
        goal = data.get("goal", "Unknown task")
        plan = data.get("plan", "")

        # Extract completed steps from plan
        completed = re.findall(r"- \[x\] (.+)", plan)
        plan_summary = "; ".join(completed[:5]) if completed else "No plan steps recorded"

        action = f"{goal} — {plan_summary}"

        # Outcome: explicit > last progress > fallback
        if not outcome:
            progress = data.get("progress", [])
            if progress:
                outcome = progress[-1].get("content", "Session completed")
            else:
                outcome = "Session completed"

        # Resolution: join top 3 decisions
        decisions = data.get("decisions", [])
        resolution = "; ".join(d.get("content", "") for d in decisions[:3]) or None

        tags = list(data.get("tags", [])) + ["cortexbridge"]

        return {
            "action": action,
            "outcome": outcome,
            "resolution": resolution,
            "tags": tags,
            "domain": "development",
            "namespace": self._namespace,
        }

    async def distill(self, data: dict[str, Any], outcome: str | None = None) -> dict[str, Any]:
        """Send distilled session to NexusCortex. Returns status dict."""
        payload = self.build_payload(data, outcome)

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["X-API-Key"] = self._api_key

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self._api_url}/memory/learn",
                    json=payload,
                    headers=headers,
                )
                resp.raise_for_status()
                resp_data = resp.json()
                memory_id = resp_data.get("vector_id") or resp_data.get("graph_id")
                logger.info("Distilled session to NexusCortex: %s", memory_id)
                return {"status": "success", "nexus_memory_id": memory_id}
        except Exception as exc:
            logger.error("Distillation failed: %s", exc)
            return {"status": "failed", "error": str(exc)}
