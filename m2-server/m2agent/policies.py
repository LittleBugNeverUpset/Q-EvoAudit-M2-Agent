"""Deterministic policy enforcement for M2 v6.

Policies are loaded from an Artifact JSONL (`status=passed` only).  They are
applied to the model's final answer, not injected into the prompt.  A policy
only fires on non-L4, zero-tool-step, Resolved answers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional

from .cards import card_applies, is_l4


def load_library(path: str | Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    target = Path(path)
    if not target.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("type") == "policy":
            rows.append(row)
    return rows


def cards_by_id(cards: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {card["artifact_id"]: card for card in cards}


def _output(sample: dict[str, Any]) -> dict[str, Any]:
    trace = sample.get("trace") or {}
    if isinstance(trace, dict) and isinstance(trace.get("output"), dict):
        return trace["output"]
    if isinstance(sample.get("output"), dict):
        return sample["output"]
    return {}


def _unknown_unknown(sample: dict[str, Any]) -> bool:
    out = _output(sample)
    return out.get("primitive") == "UNKNOWN" and out.get("usage") == "Unknown"


def policy_applies(
    policy: dict[str, Any],
    sample: dict[str, Any],
    cards: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[bool, str]:
    content = policy.get("content") or policy
    ticket = sample.get("ticket") or {}
    if is_l4(ticket):
        return False, "l4"
    out = _output(sample)
    if out.get("resolution") != "Resolved":
        return False, "not_resolved"
    if out.get("tool_steps", 0) != 0:
        return False, "tool_steps"
    if out.get("usage") == "Test_Vector":
        return False, "test_vector"

    trigger = content.get("trigger")
    if trigger == "zero_step_unknown_unknown":
        return (True, "applies") if _unknown_unknown(sample) else (False, "not_unknown_unknown")

    card_id = content.get("card_artifact_id")
    card = (cards or {}).get(card_id) if card_id else None
    if card is None:
        return False, "card_missing"
    card_ok, card_reason = card_applies(card, sample)
    if not card_ok:
        return False, f"card:{card_reason}"

    if trigger == "zero_step_card_applicable":
        return True, "applies"
    if trigger == "zero_step_card_and_unknown":
        return (True, "applies") if _unknown_unknown(sample) else (False, "not_unknown_unknown")
    return False, f"unknown_trigger:{trigger}"


def first_matching_policy(
    policies: Iterable[dict[str, Any]],
    sample: dict[str, Any],
    cards: Optional[dict[str, dict[str, Any]]] = None,
) -> Optional[dict[str, Any]]:
    for policy in policies:
        if policy.get("status") != "passed":
            continue
        applies, _ = policy_applies(policy, sample, cards)
        if applies:
            return policy
    return None
