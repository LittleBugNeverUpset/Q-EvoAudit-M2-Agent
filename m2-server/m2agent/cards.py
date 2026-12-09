"""Experience-card / playbook retrieval for M2 v5.

The assets are the admitted Artifact JSONL files produced by M4 W2
(`data/experience_cards.jsonl`, `data/playbooks.jsonl`).  Only
`status == "passed"` assets are used.

Retrieval is deliberately simple and deterministic: a card/playbook is a
candidate when the ticket's primitive hint is in its trigger list; candidates
are ranked by how many of their context clues appear in the ticket's
path/notes/candidate call/initial window.  No labels are involved.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional


def load_library(path: str | Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    target = Path(path)
    if not target.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _triggers(content: dict[str, Any]) -> list[str]:
    if content.get("type") == "playbook" or "steps" in content:
        triggers = [str(p) for p in content.get("trigger_primitives") or []]
        if triggers:
            return triggers
        return [str(content.get("primitive"))] if content.get("primitive") else []
    return [str(p) for p in content.get("trigger_primitives") or []]


def _clue_hits(content: dict[str, Any], text: str) -> int:
    clues = [str(c).lower() for c in content.get("context_clues") or []]
    return sum(1 for c in clues if c and c in text)


def select_cards(
    cards: Iterable[dict[str, Any]],
    primitive: Optional[str],
    text: str,
    *,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    text_l = (text or "").lower()
    ranked: list[tuple[int, str, dict[str, Any]]] = []
    for card in cards:
        if card.get("status") != "passed":
            continue
        content = card.get("content") or {}
        if content.get("steps"):
            continue
        triggers = _triggers(content)
        score = 0
        if primitive is not None and primitive in triggers:
            score += 2
        elif primitive is None and "UNKNOWN" in triggers:
            score += 1
        elif "UNKNOWN" in triggers:
            score += 1
        if score == 0:
            continue
        hits = _clue_hits(content, text_l)
        if content.get("action", "answer") == "answer" and hits == 0:
            continue
        score += min(3, hits)
        excluded = [str(c).lower() for c in content.get("exclude_context_clues") or []]
        if any(c and c in text_l for c in excluded):
            continue
        ranked.append((score, str(card.get("artifact_id")), card))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [card for _, _, card in ranked[:top_k]]


def select_playbook(
    playbooks: Iterable[dict[str, Any]],
    primitive: Optional[str],
    text: str,
) -> Optional[dict[str, Any]]:
    text_l = (text or "").lower()
    best: Optional[tuple[int, str, dict[str, Any]]] = None
    for playbook in playbooks:
        if playbook.get("status") != "passed":
            continue
        content = playbook.get("content") or {}
        if primitive is None or primitive not in _triggers(content):
            continue
        clues = [str(c).lower() for c in content.get("context_clues") or []]
        hits = sum(1 for c in clues if c and c in text_l)
        if clues and hits == 0:
            continue
        candidate = (hits, str(playbook.get("artifact_id")), playbook)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best else None


def _ticket_get(ticket: Any, key: str, default: Any = None) -> Any:
    if isinstance(ticket, dict):
        return ticket.get(key, default)
    return getattr(ticket, key, default)


def is_l4(ticket: Any) -> bool:
    difficulty = str(_ticket_get(ticket, "difficulty") or "")
    subtype = str(_ticket_get(ticket, "l4_subtype") or "")
    return difficulty.endswith("L4_Hard_Negative") or subtype.endswith("TEST_CODE")


def render_cards(cards: Iterable[dict[str, Any]]) -> str:
    lines: list[str] = []
    for card in cards:
        content = card.get("content") or {}
        lines.append(f"[{card.get('artifact_id')}]")
        lines.append(f"  triggers: {', '.join(content.get('trigger_primitives') or [])}")
        lines.append(f"  pitfall: {content.get('pitfall_warning', '')}")
        lines.append(f"  check: {content.get('verification_rule', '')}")
    return "\n".join(lines)


def render_playbook(playbook: dict[str, Any]) -> str:
    content = playbook.get("content") or {}
    steps = "\n".join(
        f"  {i}. {s}" for i, s in enumerate(content.get("steps") or [], start=1)
    )
    return (
        f"[{playbook.get('artifact_id')}] suggested tool order "
        f"(optional, max {content.get('max_steps', 4)} steps):\n{steps}"
    )
