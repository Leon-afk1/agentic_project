"""The agent is frozen: this test fails if anything that determines its behaviour changes.

Frozen on 22 Nov 2026 (git tag `agent-frozen-v3`), before the test split was run.
Changing a prompt, a guardrail, the tool descriptions or the model afterwards would
make the test results describe a different agent. If a change is deliberate, create
a new version (v4), keep v3 reproducible, and update the table below with the new
hashes. Results of different versions are never mixed in one file.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import asdict
from typing import Any

import pytest
from mcp import Client

from oabench.agent import loop, prompts
from oabench.agent.answer import SUBMIT_ANSWER
from oabench.agent.runner import REQUESTS_PER_MINUTE, to_tool_specs
from oabench.catalog import Catalog
from oabench.llm.gemini import DEFAULT_MODEL
from oabench.mcp_server.server import build_server

FROZEN_VERSION = "v3"


def digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def tool_summary(catalog: Catalog) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        async with Client(build_server(catalog)) as client:
            specs = to_tool_specs((await client.list_tools()).tools)
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "properties": sorted(spec.parameters.get("properties", {})),
                "required": sorted(spec.parameters.get("required", [])),
            }
            for spec in specs
        ]

    return asyncio.run(run())


def current(catalog: Catalog) -> dict[str, str]:
    return {
        "version": digest(prompts.AGENT_VERSION),
        "plan_prompt": digest(prompts.AGENT_VERSIONS[FROZEN_VERSION]),
        "agent_prompt": digest(prompts.AGENT_SYSTEM),
        "final_step_prompt": digest(prompts.FINAL_STEP),
        "nudge": digest(prompts.NUDGE),
        "fixed_messages": digest([prompts.NOT_A_SEARCH_MESSAGE, prompts.TOO_VAGUE_MESSAGE]),
        "submit_answer_tool": digest(asdict(SUBMIT_ANSWER)),
        "limits": digest(vars(loop.Limits())),
        "outage_and_suggestion_rules": digest(
            [loop.OUTAGE_ANSWER, list(loop.ALWAYS_ALLOWED), loop.NL]
        ),
        "catalog_tools": digest(tool_summary(catalog)),
        "model_and_rate": digest([DEFAULT_MODEL, REQUESTS_PER_MINUTE]),
    }


FROZEN: dict[str, str] = {
    "version": "1cdaedef147c6c17",
    "plan_prompt": "03c1e895f4851590",
    "agent_prompt": "c7e141692fa6a292",
    "final_step_prompt": "15a3445a8ce0dbd8",
    "nudge": "8648f8adb94e0bc7",
    "fixed_messages": "7852a07fd51f13c9",
    "submit_answer_tool": "9b49741f0dd2bba6",
    "limits": "4430b59d77dc2b2d",
    "outage_and_suggestion_rules": "ecee9eb0c6307eff",
    "catalog_tools": "f5695681db0f802a",
    "model_and_rate": "9e917fb699ed54ef",
}


def test_default_agent_version_is_the_frozen_one() -> None:
    assert prompts.AGENT_VERSION == FROZEN_VERSION


def test_the_agent_has_not_changed_since_the_freeze(catalog: Catalog) -> None:
    now = current(catalog)
    changed = sorted(name for name in FROZEN if FROZEN[name] != now[name])
    assert not changed and set(now) == set(FROZEN), (
        f"The agent is frozen (agent-frozen-v3). Changed: {changed}. "
        "Create a new version instead of editing v3, and update FROZEN."
    )


def test_the_guard_really_detects_a_prompt_change(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(prompts, "NUDGE", prompts.NUDGE + " (edited)")
    assert current(catalog)["nudge"] != FROZEN["nudge"]
    assert current(catalog)["agent_prompt"] == FROZEN["agent_prompt"]  # only the edited part moves
