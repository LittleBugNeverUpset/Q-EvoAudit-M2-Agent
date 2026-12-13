"""S0 minimal evidence-induction loop.

This is the W4 prototype: instead of one-shot window QA, M2 builds an evidence
set, synthesizes a candidate fact, identifies evidence gaps, runs targeted tool
tasks, and re-synthesizes from scratch over the accumulated evidence.

The prototype is intentionally conservative in plumbing, not in scope:
  * E0 = local preview + structural repo map + config keys;
  * synthesis model returns a candidate fact + per-field evidence ids + gaps;
  * gaps are translated to bounded tool calls; tool output is normalized into
    EvidenceUnit objects (deterministic constructor by default);
  * every non-null field must cite an evidence unit that supports that field;
  * if no new evidence can be collected, the loop abstains with the open gaps.

A real deployment can replace the deterministic constructor with a 7B model;
the interface is the same.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .tools import BudgetExceeded, ToolError, Toolbox

MAX_ROUNDS = 3
MAX_GAP_TASKS_PER_ROUND = 2

ALLOWED_TOOLS = {
    "inspect_code_window",
    "grep_repo",
    "trace_symbol_def",
    "find_calls",
    "lookup_config",
}

FACT_FIELDS = ("primitive", "mode", "curve", "key_size", "usage")

SYSTEM_PROMPT = """You are the synthesis engine of a cryptography audit.
You receive a ticket, a structural repository map, and an evidence set.
Your job is to synthesize a fact from the evidence, or identify exactly what
evidence is missing.

Rules:
- Do not invent. A non-null field must cite evidence ids in `field_evidence`.
- If a field is not supported, emit a gap with a targeted tool task.
- Evidence gaps are not failures; they are the next investigation step.
- Re-synthesize from the full evidence set; do not extend a previous answer.
- Allowed tools: inspect_code_window, grep_repo, trace_symbol_def,
  find_calls, lookup_config.
- Return ONE JSON object, no markdown.

Output:
{
  "fact": {"primitive": "...", "mode": "...", "curve": "...", "key_size": 0, "usage": "..."},
  "field_evidence": {"primitive": ["ev_0"], "usage": ["ev_1"]},
  "gaps": [
    {"field": "usage", "gap_type": "missing_caller", "why": "...",
     "tool": "find_calls", "args": {"symbol": "Cipher.getInstance"}}
  ],
  "confidence": 0.0
}

If the evidence is sufficient and every non-null field is grounded, return gaps=[].
If you cannot make progress and no task is possible, return:
{"resolution": "Abstain", "abstain_reason": "..."}
"""


@dataclass
class EvidenceUnit:
    evidence_id: str
    kind: str
    summary: str
    file_path: str
    start_line: int
    end_line: int
    raw_code: str
    source_tool: str
    supports: list[str] = field(default_factory=list)
    confidence: float = 0.5

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "kind": self.kind,
            "summary": self.summary,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "raw_code": self.raw_code,
            "source_tool": self.source_tool,
            "supports": list(self.supports),
            "confidence": self.confidence,
        }


@dataclass
class EvidenceGap:
    field: str
    gap_type: str
    why: str = ""
    tool: Optional[str] = None
    args: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceGap":
        return cls(
            field=str(data.get("field") or ""),
            gap_type=str(data.get("gap_type") or "field_not_visible"),
            why=str(data.get("why") or ""),
            tool=data.get("tool"),
            args=dict(data.get("args") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"field": self.field, "gap_type": self.gap_type, "why": self.why,
                "tool": self.tool, "args": self.args}


@dataclass
class S0Result:
    status: str  # accepted | abstain
    fact: dict[str, Any]
    field_evidence: dict[str, list[str]]
    evidence: list[EvidenceUnit]
    gaps: list[EvidenceGap]
    rounds: int
    tool_calls: int
    reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "fact": self.fact,
            "field_evidence": self.field_evidence,
            "evidence": [e.to_dict() for e in self.evidence],
            "gaps": [g.to_dict() for g in self.gaps],
            "rounds": self.rounds,
            "tool_calls": self.tool_calls,
            "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# Minimal repository map
# ---------------------------------------------------------------------------

_SKIP_DIRS = {".git", ".github", ".gitlab", ".idea", "__pycache__", ".venv", "venv", "node_modules", "target", "build", "dist"}
_CONFIG_SUFFIXES = {".yaml", ".yml", ".json", ".properties", ".toml", ".env", ".xml"}
_SOURCE_SUFFIXES = {".py", ".java"}


class RepoMap:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _files(self, suffixes: set[str]) -> list[Path]:
        out = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.suffix not in suffixes:
                continue
            if any(part in _SKIP_DIRS for part in path.relative_to(self.root).parts):
                continue
            out.append(path)
        return out

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def imports_for(self, file: str) -> list[str]:
        path = self.root / file
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            text = line.strip()
            if text.startswith(("import ", "from ")) or text.startswith("import static "):
                out.append(text)
            if len(out) >= 30:
                break
        return out

    def classes_for(self, file: str) -> list[str]:
        path = self.root / file
        if not path.is_file():
            return []
        pattern = re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract|sealed|non-sealed)\s+)*(class|interface|enum|record)\s+([A-Za-z_]\w*)")
        out = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = pattern.search(line)
            if match:
                out.append(match.group(2))
        return out[:20]

    def enclosing_scope(self, file: str, line: int) -> str:
        path = self.root / file
        if not path.is_file():
            return ""
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        patterns = [
            re.compile(r"^\s*(?:def|class)\s+([A-Za-z_]\w*)"),
            re.compile(r"^\s*(?:public|private|protected|static|final|synchronized|native|abstract|transient|volatile|\s)+[\w<>\[\], .]+\s+([A-Za-z_]\w*)\s*\("),
        ]
        for i in range(min(line, len(lines)) - 1, max(-1, line - 80), -1):
            for pattern in patterns:
                match = pattern.search(lines[i])
                if match:
                    return match.group(1)
        return ""

    def callers(self, symbol: str, limit: int = 5) -> list[str]:
        if not symbol:
            return []
        call = re.compile(rf"\b{re.escape(symbol.split('.')[-1])}\s*\(")
        out = []
        for path in self._files(_SOURCE_SUFFIXES):
            for i, text in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if call.search(text):
                    out.append(f"{self._rel(path)}:{i}: {text.strip()[:160]}")
                    if len(out) >= limit:
                        return out
        return out

    def config_keys(self, limit: int = 20) -> list[str]:
        out = []
        for path in self._files(_CONFIG_SUFFIXES):
            for i, text in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if re.match(r"^\s*[\w.-]+\s*[:=]", text):
                    out.append(f"{self._rel(path)}:{i}: {text.strip()[:160]}")
                    if len(out) >= limit:
                        return out
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "source_files": len(self._files(_SOURCE_SUFFIXES)),
            "config_files": len(self._files(_CONFIG_SUFFIXES)),
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get(ticket: Any, key: str, default: Any = None) -> Any:
    if isinstance(ticket, dict):
        return ticket.get(key, default)
    return getattr(ticket, key, default)


def _extract_json(text: str) -> Optional[dict]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(raw)):
        ch = raw[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    value = json.loads(raw[start:i + 1])
                    return value if isinstance(value, dict) else None
                except json.JSONDecodeError:
                    return None
    return None


def _scope_file_line(args: dict[str, Any], ticket: Any) -> tuple[str, int, int]:
    file = str(args.get("file") or _get(ticket, "file") or "")
    line = int(args.get("line") or _get(ticket, "line") or 1)
    radius = int(args.get("radius") or 0)
    return file, max(1, line - radius), line + radius


def _make_unit(
    evidence_id: str,
    gap: EvidenceGap,
    observation: str,
    ticket: Any,
    source_tool: str,
) -> EvidenceUnit:
    file, start, end = _scope_file_line(gap.args, ticket)
    first = next((ln.strip() for ln in observation.splitlines() if ln.strip()), "(no output)")
    return EvidenceUnit(
        evidence_id=evidence_id,
        kind="call" if gap.gap_type in {"missing_caller", "missing_alias"} else "local",
        summary=first[:240],
        file_path=file,
        start_line=start,
        end_line=end,
        raw_code=observation[:2000],
        source_tool=source_tool,
        supports=[gap.field] if gap.field else [],
        confidence=0.6,
    )


def _normalize_field_evidence(data: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for field_name, value in (data or {}).items():
        if isinstance(value, str):
            out[field_name] = [value]
        elif isinstance(value, list):
            out[field_name] = [str(v) for v in value if v]
    return out


def _validate_fact(
    fact: dict[str, Any],
    field_evidence: dict[str, list[str]],
    evidence_by_id: dict[str, EvidenceUnit],
) -> list[EvidenceGap]:
    """Return gaps for non-null fields without supporting evidence."""
    gaps: list[EvidenceGap] = []
    for field_name in FACT_FIELDS:
        value = fact.get(field_name)
        if value is None or value == "":
            continue
        ids = field_evidence.get(field_name) or []
        supports = False
        for evidence_id in ids:
            unit = evidence_by_id.get(evidence_id)
            if unit is not None and (field_name in unit.supports or not unit.supports):
                supports = True
                break
        if not supports:
            gaps.append(EvidenceGap(
                field=field_name,
                gap_type="field_not_visible",
                why=f"{field_name} is set but no evidence unit supports it",
            ))
    return gaps


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def run_s0(
    ticket: Any,
    repo_root: str | Path,
    model: Any,
    *,
    constructor_model: Any = None,
    max_rounds: int = MAX_ROUNDS,
    max_tool_calls: int = 8,
    repository_map: Optional[RepoMap] = None,
) -> S0Result:
    """Run the minimal evidence-induction loop for one ticket."""
    box = Toolbox(repo_root, max_calls=max_tool_calls)
    repo_map = repository_map or RepoMap(repo_root)

    file_rel = _get(ticket, "file")
    line = int(_get(ticket, "line"))
    preview = box.preview(file_rel, line, radius=25)

    evidence: list[EvidenceUnit] = [
        EvidenceUnit(
            evidence_id="ev_0",
            kind="local",
            summary="initial candidate window",
            file_path=str(file_rel),
            start_line=max(1, line - 25),
            end_line=line + 25,
            raw_code=preview,
            source_tool="preview",
            supports=list(FACT_FIELDS),
            confidence=0.4,
        )
    ]
    map_context = {
        "imports": repo_map.imports_for(file_rel),
        "classes": repo_map.classes_for(file_rel),
        "enclosing_scope": repo_map.enclosing_scope(file_rel, line),
        "callers": repo_map.callers(str(_get(ticket, "candidate", {}).get("call") or "")),
        "config_keys": repo_map.config_keys(),
    }
    evidence.append(EvidenceUnit(
        evidence_id="ev_1",
        kind="structural",
        summary="repository map and config index",
        file_path=str(file_rel),
        start_line=1,
        end_line=1,
        raw_code=json.dumps(map_context, ensure_ascii=False)[:2000],
        source_tool="repo_map",
        supports=[],
        confidence=0.3,
    ))

    gaps: list[EvidenceGap] = []
    fact: dict[str, Any] = {}
    field_evidence: dict[str, list[str]] = {}
    rounds = 0

    for rounds in range(1, max_rounds + 1):
        evidence_by_id = {unit.evidence_id: unit for unit in evidence}
        messages = build_messages(ticket, map_context, evidence)
        raw = model.generate(messages)
        payload = _extract_json(raw)
        if payload is None:
            return S0Result("abstain", fact, field_evidence, evidence, gaps, rounds,
                            len(box.calls), "synthesis returned invalid JSON")

        if payload.get("resolution") in {"Abstain", "Failed_Evidence"}:
            return S0Result("abstain", fact, field_evidence, evidence, gaps, rounds,
                            len(box.calls), payload.get("abstain_reason") or "synthesis abstained")

        fact = dict(payload.get("fact") or {})
        field_evidence = _normalize_field_evidence(payload.get("field_evidence") or {})
        gaps = [EvidenceGap.from_dict(g) for g in (payload.get("gaps") or []) if isinstance(g, dict)]

        # A fact with no fields and no gaps is not progress.
        if not fact and not gaps:
            return S0Result("abstain", fact, field_evidence, evidence, gaps, rounds,
                            len(box.calls), "empty fact and no gaps")

        # Field-level evidence check adds gaps for unsupported non-null fields.
        validation_gaps = _validate_fact(fact, field_evidence, evidence_by_id)
        if validation_gaps:
            gaps.extend(validation_gaps)

        if not gaps:
            return S0Result("accepted", fact, field_evidence, evidence, gaps, rounds,
                            len(box.calls), None)

        # Execute targeted tasks for the first few gaps.
        new_units: list[EvidenceUnit] = []
        executed = 0
        for gap in gaps:
            if executed >= MAX_GAP_TASKS_PER_ROUND:
                break
            if not gap.tool or gap.tool not in ALLOWED_TOOLS:
                continue
            executed += 1
            try:
                observation = box.call(gap.tool, gap.args)
            except (BudgetExceeded, ToolError) as exc:
                observation = f"ERROR: {exc}"
            if observation.startswith("ERROR:"):
                continue
            evidence_id = f"ev_{len(evidence)}"
            unit = _make_unit(evidence_id, gap, observation, ticket, gap.tool)
            new_units.append(unit)
            evidence.append(unit)

        if not new_units:
            return S0Result("abstain", fact, field_evidence, evidence, gaps, rounds,
                            len(box.calls), "no new evidence could be collected")

    return S0Result("abstain", fact, field_evidence, evidence, gaps, rounds,
                    len(box.calls), "round budget exhausted")


def build_messages(ticket: Any, map_context: dict[str, Any], evidence: list[EvidenceUnit]) -> list[dict[str, str]]:
    ticket_view = {
        "ticket_id": _get(ticket, "ticket_id"),
        "repo_id": _get(ticket, "repo_id"),
        "file": _get(ticket, "file"),
        "line": _get(ticket, "line"),
        "language": _get(ticket, "language"),
        "difficulty": _get(ticket, "difficulty"),
        "l4_subtype": _get(ticket, "l4_subtype"),
        "candidate": _get(ticket, "candidate"),
    }
    user = (
        "Ticket:\n" + json.dumps(ticket_view, ensure_ascii=False, indent=2)
        + "\n\nRepository map:\n" + json.dumps(map_context, ensure_ascii=False, indent=2)
        + "\n\nEvidence set:\n" + json.dumps([e.to_dict() for e in evidence], ensure_ascii=False, indent=2)
        + "\n\nSynthesize the fact or list the missing evidence gaps."
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def summarize_tool_output(
    gap: EvidenceGap,
    observation: str,
    ticket: Any,
    constructor_model: Any = None,
) -> EvidenceUnit:
    """Optional 7B constructor hook; deterministic fallback is in _make_unit."""
    if constructor_model is None:
        return _make_unit("ev_tmp", gap, observation, ticket, gap.tool or "tool")
    prompt = (
        "Summarize this tool output into one evidence unit. Return JSON with "
        "summary, supports (fields it supports), confidence.\n"
        f"Gap: {json.dumps(gap.to_dict(), ensure_ascii=False)}\n"
        f"Tool output:\n{observation[:4000]}"
    )
    raw = constructor_model.generate([{"role": "user", "content": prompt}])
    payload = _extract_json(raw) or {}
    unit = _make_unit("ev_tmp", gap, observation, ticket, gap.tool or "tool")
    if payload.get("summary"):
        unit.summary = str(payload["summary"])[:240]
    if isinstance(payload.get("supports"), list):
        unit.supports = [str(x) for x in payload["supports"] if x] or unit.supports
    if isinstance(payload.get("confidence"), (int, float)):
        unit.confidence = float(payload["confidence"])
    return unit
