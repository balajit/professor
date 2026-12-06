"""Shared OpenCode v2 agent discovery via the supported debug command."""

from __future__ import annotations

import json
from typing import Any


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def parse_agent_discovery(output: str) -> dict[str, str]:
    """Extract agent IDs and modes from the JSON emitted by debug agents."""
    payload = json.loads(output)
    discovered: dict[str, str] = {}
    for item in _walk(payload):
        agent_id = item.get("id")
        mode = item.get("mode")
        if isinstance(agent_id, str) and isinstance(mode, str):
            discovered[agent_id] = mode
    return discovered
