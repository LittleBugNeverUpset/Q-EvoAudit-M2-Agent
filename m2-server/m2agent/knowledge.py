"""Structured crypto knowledge layer (D13.2).

The knowledge base is read-only, local, and versioned.  A ``lookup_knowledge``
hit becomes a ``KnowledgeEvidence`` with a source quote that can be verified
against the local document snapshot.  Knowledge evidence is *semantic*
evidence: it may support usage candidates or API/protocol mappings, but it can
never replace source-code evidence for primitive/mode/curve/key_size.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from .evidence_verifier import EvidenceCheck, EvidenceResult

KNOWLEDGE_FIELDS = {"primitive", "mode", "curve", "key_size", "usage"}
KNOWLEDGE_VERIFIER_VERSION = "knowledge-verifier/0.1.0"
ALLOWED_KINDS = {"api", "protocol", "standard", "parameter", "any"}
DEFAULT_TOP_K = 3


@lru_cache(maxsize=4096)
def _cue_pattern(cue: str) -> Optional[re.Pattern[str]]:
    """Boundary-aware cue matcher.

    Short algorithm cues such as ``DSA`` and ``AESGCM`` must not match inside
    ``ECDSA`` / ``EdDSA`` or ``AESGCMSIV``.  Underscore is treated as a
    separator so ``AES_KEY`` can still match the generic AES cue.
    """
    norm = " ".join(str(cue or "").strip().lower().split())
    if not norm:
        return None
    body = r"\s+".join(re.escape(part) for part in norm.split(" "))
    prefix = r"(?<![a-z0-9])" if norm[0].isalnum() else ""
    suffix = r"(?![a-z0-9])" if norm[-1].isalnum() else ""
    return re.compile(prefix + body + suffix)


def _cue_matches(cue: str, text: str) -> bool:
    pattern = _cue_pattern(cue)
    if pattern is None:
        return False
    return bool(pattern.search(str(text or "").lower()))


class KnowledgeError(RuntimeError):
    """Missing or malformed knowledge base."""


@dataclass
class KnowledgeEvidence:
    """An evidence unit backed by a public source quote (kind=knowledge)."""

    evidence_id: str
    kb_id: str
    summary: str
    source_id: str = ""
    source_title: str = ""
    source_url: str = ""
    quote: str = ""
    quote_type: str = ""
    license: str = ""
    snapshot: str = ""
    start: int = -1
    end: int = -1
    supports: list[str] = field(default_factory=list)
    assertions: dict[str, Any] = field(default_factory=dict)
    constraints: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    retrieval_score: float = 0.0
    match_detail: dict[str, Any] = field(default_factory=dict)
    kind: str = "knowledge"
    source_tool: str = "lookup_knowledge"
    verified: bool = False

    @property
    def file_path(self) -> str:
        # Knowledge is not a source file; keep it out of path-based text cues.
        return ""

    @property
    def start_line(self) -> int:
        return 0

    @property
    def end_line(self) -> int:
        return 0

    @property
    def raw_code(self) -> str:
        return self.quote

    @classmethod
    def from_entry(
        cls,
        entry: dict[str, Any],
        *,
        evidence_id: str,
        retrieval_score: float = 0.0,
        match_detail: Optional[dict[str, Any]] = None,
        verified: bool = False,
    ) -> "KnowledgeEvidence":
        src = entry.get("source") or {}
        assertions = dict(entry.get("assertions") or {})
        supports = list(assertions.get("supports") or [])
        return cls(
            evidence_id=evidence_id,
            kb_id=str(entry.get("kb_id") or ""),
            summary=str(entry.get("claim") or ""),
            source_id=str(src.get("source_id") or ""),
            source_title=str(src.get("title") or ""),
            source_url=str(src.get("url") or ""),
            quote=str(src.get("quote") or ""),
            quote_type=str(src.get("quote_type") or ""),
            license=str(src.get("license") or ""),
            snapshot=str(src.get("snapshot") or ""),
            start=int(src.get("start", -1)),
            end=int(src.get("end", -1)),
            supports=supports,
            assertions=assertions,
            constraints=dict(entry.get("constraints") or {}),
            confidence=float(entry.get("confidence") or 0.0),
            retrieval_score=float(retrieval_score),
            match_detail=dict(match_detail or {}),
            verified=verified,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KnowledgeEvidence":
        src = data.get("source")
        if isinstance(src, dict):
            source_id = str(src.get("source_id") or "")
            source_title = str(src.get("title") or "")
            source_url = str(src.get("url") or "")
            quote = str(src.get("quote") or "")
            quote_type = str(src.get("quote_type") or "")
            license_ = str(src.get("license") or "")
            snapshot = str(src.get("snapshot") or "")
            start = int(src.get("start", -1))
            end = int(src.get("end", -1))
        else:
            source_id = str(data.get("source_id") or "")
            source_title = str(src or data.get("source_title") or "")
            source_url = str(data.get("url") or data.get("source_url") or "")
            quote = str(data.get("quote") or "")
            quote_type = str(data.get("quote_type") or "")
            license_ = str(data.get("license") or "")
            snapshot = str(data.get("snapshot") or data.get("source_snapshot") or "")
            start = int(data.get("start", -1))
            end = int(data.get("end", -1))
        assertions = dict(data.get("assertions") or {})
        supports = data.get("supports")
        if supports is None:
            supports = assertions.get("supports") or []
        return cls(
            evidence_id=str(data.get("evidence_id") or ""),
            kb_id=str(data.get("kb_id") or ""),
            summary=str(data.get("summary") or data.get("claim") or ""),
            source_id=source_id,
            source_title=source_title,
            source_url=source_url,
            quote=quote,
            quote_type=quote_type,
            license=license_,
            snapshot=snapshot,
            start=start,
            end=end,
            supports=list(supports),
            assertions=assertions,
            constraints=dict(data.get("constraints") or {}),
            confidence=float(data.get("confidence") or 0.0),
            retrieval_score=float(data.get("retrieval_score") or 0.0),
            match_detail=dict(data.get("match_detail") or {}),
            verified=bool(data.get("verified", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "kind": "knowledge",
            "kb_id": self.kb_id,
            "summary": self.summary,
            "source": self.source_title,
            "source_id": self.source_id,
            "url": self.source_url,
            "quote": self.quote,
            "quote_type": self.quote_type,
            "license": self.license,
            "snapshot": self.snapshot,
            "start": self.start,
            "end": self.end,
            "supports": list(self.supports),
            "assertions": dict(self.assertions),
            "constraints": dict(self.constraints),
            "confidence": self.confidence,
            "retrieval_score": self.retrieval_score,
            "match_detail": dict(self.match_detail),
            "verified": self.verified,
        }

    def to_prompt_dict(self) -> dict[str, Any]:
        """Compact prompt view; no source code, only public semantic knowledge."""
        assertions = {k: v for k, v in self.assertions.items() if k != "supports"}
        payload: dict[str, Any] = {
            "id": self.evidence_id,
            "kind": "knowledge",
            "kb_id": self.kb_id,
            "summary": self.summary,
            "assertions": assertions,
            "supports": list(self.supports),
        }
        if self.constraints:
            payload["constraints"] = dict(self.constraints)
        payload.update({
            "source": self.source_title,
            "quote": self.quote[:400],
            "confidence": self.confidence,
        })
        return payload


def _resolve_snapshot(snapshot: str, kb_path: Optional[Path]) -> Optional[Path]:
    if not snapshot:
        return None
    raw = Path(snapshot)
    candidates: list[Path] = []
    if raw.is_absolute():
        candidates.append(raw)
    else:
        if kb_path is not None:
            # Prefer the snapshot copy next to the loaded KB before falling
            # back to cwd-relative paths (which may be another checkout).
            candidates += [
                kb_path.parent / raw,
                kb_path.parent / "sources" / raw.name,
                kb_path.parent / raw.name,
                kb_path.parent / "sources" / "raw" / raw.name,
                kb_path.parent.parent / raw,
            ]
        candidates += [raw, Path.cwd() / raw]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def verify_knowledge_evidence(
    kb: "KnowledgeBase",
    item: KnowledgeEvidence | dict[str, Any],
) -> EvidenceResult:
    """Verify one knowledge evidence/entry against the KB and local snapshot."""
    checks: list[EvidenceCheck] = []
    if isinstance(item, KnowledgeEvidence):
        kb_id = item.kb_id
        quote = item.quote
        quote_type = item.quote_type
        snapshot = item.snapshot
        start, end = item.start, item.end
        supports = set(item.supports)
        assertions = dict(item.assertions or {})
        constraints = dict(item.constraints or {})
        license_ = item.license
    elif isinstance(item, dict):
        src = item.get("source")
        if isinstance(src, dict):
            kb_id = str(item.get("kb_id") or "")
            quote = str(src.get("quote") or "")
            quote_type = str(src.get("quote_type") or "")
            snapshot = str(src.get("snapshot") or "")
            start = int(src.get("start", -1))
            end = int(src.get("end", -1))
            license_ = str(src.get("license") or "")
            assertions = dict(item.get("assertions") or {})
            supports = set((item.get("assertions") or {}).get("supports") or [])
        else:
            ev = KnowledgeEvidence.from_dict(item)
            return verify_knowledge_evidence(kb, ev)
        constraints = dict(item.get("constraints") or {})
    else:
        return EvidenceResult(
            False,
            [EvidenceCheck("knowledge_evidence_valid", False, "unsupported item type")],
            "unsupported knowledge evidence type",
        )

    entry = kb.get(kb_id) if kb is not None else None
    checks.append(EvidenceCheck(
        "kb_entry_exists", entry is not None,
        "entry found" if entry is not None else f"unknown kb_id {kb_id!r}"))

    if entry is not None:
        entry_src = entry.get("source") or {}
        entry_assertions = dict(entry.get("assertions") or {})
        entry_supports = set(entry_assertions.get("supports") or [])
        entry_constraints = dict(entry.get("constraints") or {})
        match_issues = []
        if quote != str(entry_src.get("quote") or ""):
            match_issues.append("quote differs from KB entry")
        if quote_type != str(entry_src.get("quote_type") or ""):
            match_issues.append("quote_type differs from KB entry")
        if start != int(entry_src.get("start", -1)) or end != int(entry_src.get("end", -1)):
            match_issues.append("quote span differs from KB entry")
        if supports != entry_supports:
            match_issues.append("supports differ from KB entry")
        if assertions != entry_assertions:
            match_issues.append("assertions differ from KB entry")
        if constraints != entry_constraints:
            match_issues.append("constraints differ from KB entry")
        if license_ != str(entry_src.get("license") or ""):
            match_issues.append("license differs from KB entry")
        checks.append(EvidenceCheck(
            "matches_kb_entry", not match_issues,
            "matches KB entry" if not match_issues else "; ".join(match_issues)))

    checks.append(EvidenceCheck(
        "license_present", bool(license_),
        "license present" if license_ else "missing license"))

    checks.append(EvidenceCheck(
        "quote_type_exact", quote_type == "exact",
        "quote_type=exact" if quote_type == "exact" else f"quote_type={quote_type!r}"))

    snap_path = _resolve_snapshot(snapshot, kb.path if kb is not None else None)
    if snap_path is None:
        checks.append(EvidenceCheck(
            "source_snapshot_exists", False, f"snapshot not found: {snapshot!r}"))
        return EvidenceResult(False, checks, "source snapshot not found")
    checks.append(EvidenceCheck("source_snapshot_exists", True, str(snap_path)))

    try:
        text = kb.read_snapshot(snap_path) if kb is not None else snap_path.read_text(
            encoding="utf-8", errors="replace")
    except OSError as exc:
        checks.append(EvidenceCheck("source_snapshot_readable", False, str(exc)))
        return EvidenceResult(False, checks, f"cannot read source snapshot: {exc}")
    checks.append(EvidenceCheck("source_snapshot_readable", True, str(snap_path)))

    quote_ok = bool(quote) and quote in text
    span_ok = False
    if quote and 0 <= start <= end <= len(text):
        span_ok = text[start:end] == quote
    if not quote:
        detail = "empty quote"
    elif span_ok:
        detail = f"exact quote at [{start}:{end}]"
    elif quote_ok:
        detail = "quote found in snapshot (offset differs)"
    else:
        detail = "quote not found in snapshot"
    checks.append(EvidenceCheck("quote_exact_span", bool(quote and span_ok and quote_ok), detail))
    if not (quote and span_ok and quote_ok):
        return EvidenceResult(False, checks, "quote is not an exact snapshot span")

    supports_ok = supports <= KNOWLEDGE_FIELDS
    checks.append(EvidenceCheck(
        "supports_valid", supports_ok,
        f"supports={sorted(supports)}" if supports_ok else f"invalid supports {sorted(supports - KNOWLEDGE_FIELDS)}"))

    assertion_issues = []
    for f in ("primitive", "mode", "curve", "key_size"):
        if assertions.get(f) is not None and f not in supports:
            assertion_issues.append(f"{f} assertion missing support")
        if f in supports and assertions.get(f) is None:
            assertion_issues.append(f"support {f} has no assertion")
    usage_values = assertions.get("usage_candidates") or []
    if usage_values and "usage" not in supports:
        assertion_issues.append("usage_candidates missing support")
    if "usage" in supports and not usage_values:
        assertion_issues.append("support usage has no usage_candidates")
    checks.append(EvidenceCheck(
        "assertions_supported", not assertion_issues,
        "assertions match supports" if not assertion_issues else "; ".join(assertion_issues)))

    do_not = set(constraints.get("do_not_assert") or [])
    asserted = {f for f in ("primitive", "mode", "curve", "key_size")
                if assertions.get(f) is not None}
    if usage_values:
        asserted.add("usage")
    overlap = do_not & asserted
    checks.append(EvidenceCheck(
        "do_not_assert_no_conflict", not overlap,
        "no conflict" if not overlap else f"do_not_assert conflicts with {sorted(overlap)}"))

    passed = all(c.passed for c in checks)
    reason = None if passed else next(c.detail for c in checks if not c.passed)
    return EvidenceResult(passed, checks, reason)


class KnowledgeBase:
    """Local structured KB loaded from a JSONL file."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        entries: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        if entries is None:
            if path is None:
                raise KnowledgeError("knowledge base path or entries required")
            self.path: Optional[Path] = Path(path).resolve()
            if not self.path.is_file():
                raise KnowledgeError(f"knowledge base not found: {self.path}")
            self.entries = [
                json.loads(line)
                for line in self.path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            self.path = Path(path).resolve() if path is not None else None
            self.entries = [dict(e) for e in entries]
        self.by_id: dict[str, dict[str, Any]] = {}
        self._snapshot_cache: dict[Path, str] = {}
        for entry in self.entries:
            kb_id = str(entry.get("kb_id") or "")
            if not kb_id:
                raise KnowledgeError("knowledge entry missing kb_id")
            if kb_id in self.by_id:
                raise KnowledgeError(f"duplicate kb_id: {kb_id}")
            self.by_id[kb_id] = entry

    def __len__(self) -> int:
        return len(self.entries)

    def get(self, kb_id: str) -> Optional[dict[str, Any]]:
        return self.by_id.get(kb_id)

    def read_snapshot(self, path: Path) -> str:
        if path not in self._snapshot_cache:
            self._snapshot_cache[path] = path.read_text(encoding="utf-8", errors="replace")
        return self._snapshot_cache[path]

    def validate_all(self) -> list[tuple[str, str]]:
        errors: list[tuple[str, str]] = []
        for entry in self.entries:
            result = self.verify_entry(entry)
            if not result.passed:
                errors.append((str(entry.get("kb_id") or ""), result.reason or "verification failed"))
        return errors

    def verify_entry(self, entry: dict[str, Any]) -> EvidenceResult:
        return verify_knowledge_evidence(self, entry)

    def verify_evidence(self, evidence: KnowledgeEvidence | dict[str, Any]) -> EvidenceResult:
        return verify_knowledge_evidence(self, evidence)

    # -- retrieval ---------------------------------------------------------

    @staticmethod
    def _context_parts(query: str, context: Any) -> tuple[list[str], list[str], str, str]:
        calls: list[str] = []
        imports: list[str] = []
        parts: list[str] = []
        if isinstance(context, dict):
            raw_calls = context.get("calls") or context.get("calls_any") or []
            if isinstance(raw_calls, str):
                raw_calls = [raw_calls]
            calls = [str(x) for x in raw_calls]
            raw_imports = context.get("imports") or context.get("imports_any") or []
            if isinstance(raw_imports, str):
                raw_imports = [raw_imports]
            imports = [str(x) for x in raw_imports]
            for key, value in context.items():
                if key in {"calls", "imports", "calls_any", "imports_any"}:
                    continue
                if value is None:
                    continue
                if isinstance(value, (list, tuple)):
                    parts.extend(str(x) for x in value)
                else:
                    parts.append(str(value))
        elif context:
            parts.append(str(context))
        q = str(query or "")
        all_text = " ".join([q] + calls + imports + parts).lower()
        call_text = " ".join([q] + calls).lower()
        return calls, imports, all_text, call_text

    def _score_entry(self, entry: dict[str, Any], query: str, context: Any) -> Optional[tuple[float, dict[str, Any]]]:
        match = entry.get("match") or {}
        calls, imports, all_text, call_text = self._context_parts(query, context)
        score = 0.0
        detail: dict[str, Any] = {}

        if match.get("calls_any"):
            cues = [str(c).lower() for c in match["calls_any"]]
            exact = any(cue == str(call).strip().lower() for cue in cues for call in calls)
            if not exact:
                exact = any(cue == str(query or "").strip().lower() for cue in cues)
            sub = any(_cue_matches(cue, call_text) for cue in cues)
            if not (exact or sub):
                return None
            score += 100.0 if exact else 80.0
            detail["call"] = "exact" if exact else "substring"

        if match.get("imports_any"):
            cues = [str(c).lower() for c in match["imports_any"]]
            exact = any(cue == str(imp).strip().lower() for cue in cues for imp in imports)
            sub = any(_cue_matches(cue, all_text) for cue in cues)
            if not (exact or sub):
                return None
            score += 30.0 if exact else 20.0
            detail["import"] = "exact" if exact else "substring"

        if match.get("context_any"):
            cues = [str(c).lower() for c in match["context_any"]]
            hits = [cue for cue in cues if _cue_matches(cue, all_text)]
            if not hits:
                return None
            best = max(hits, key=len)
            score += 40.0 + min(len(best), 120)
            detail["context"] = best

        if score <= 0:
            return None
        return score, detail

    def lookup(
        self,
        query: str = "",
        *,
        kind: str = "any",
        context: Any = None,
        top_k: int = DEFAULT_TOP_K,
        verified_only: bool = True,
        relative_cutoff: float = 0.5,
    ) -> list[KnowledgeEvidence]:
        """Deterministic structured lookup: exact call > import > context cue."""
        if kind not in ALLOWED_KINDS:
            raise KnowledgeError(f"unsupported kind {kind!r}; expected one of {sorted(ALLOWED_KINDS)}")
        try:
            top_k = max(0, int(top_k))
        except (TypeError, ValueError):
            top_k = DEFAULT_TOP_K
        if top_k == 0:
            return []

        scored: list[tuple[float, float, str, dict[str, Any], dict[str, Any]]] = []
        for entry in self.entries:
            if kind != "any" and entry.get("kind") != kind:
                continue
            result = self._score_entry(entry, query, context)
            if result is None:
                continue
            score, detail = result
            scored.append((score, float(entry.get("confidence") or 0.0),
                           str(entry.get("kb_id") or ""), entry, detail))
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        if scored and relative_cutoff and relative_cutoff > 0:
            floor = scored[0][0] * float(relative_cutoff)
            scored = [item for item in scored if item[0] >= floor]

        hits: list[KnowledgeEvidence] = []
        for score, _conf, _kid, entry, detail in scored:
            evidence = KnowledgeEvidence.from_entry(
                entry,
                evidence_id=f"ev_kb_{len(hits) + 1}",
                retrieval_score=score,
                match_detail=detail,
            )
            if verified_only:
                result = verify_knowledge_evidence(self, evidence)
                if not result.passed:
                    continue
                evidence.verified = True
            hits.append(evidence)
            if len(hits) >= top_k:
                break
        return hits


def load_knowledge_base(path: str | Path) -> KnowledgeBase:
    return KnowledgeBase(path)
