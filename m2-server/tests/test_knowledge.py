import json
from pathlib import Path

from m2agent.knowledge import KnowledgeBase, KnowledgeEvidence, verify_knowledge_evidence
from m2agent.models import DummyModel
from m2agent.s0 import (
    EvidenceUnit, build_messages, run_s0, validate_crypto_fact,
)
from m2agent.tools import ToolError, Toolbox
from m2agent.usage_policy import knowledge_usage_candidates, resolve_usage

KB_PATH = Path(__file__).resolve().parents[1] / "data" / "knowledge" / "crypto_kb_v1.jsonl"


def _kb():
    return KnowledgeBase(KB_PATH)


def _repo(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "A.java").write_text(
        "class A {\n"
        "  void f() throws Exception {\n"
        '    Cipher.getInstance("AES/GCM/NoPadding");\n'
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    return tmp_path


def _ticket():
    return {
        "ticket_id": "T-2026-999999",
        "repo_id": "demo",
        "file": "src/A.java",
        "line": 3,
        "language": "java",
        "difficulty": "L1_Direct",
        "l4_subtype": None,
        "candidate": {
            "primitive": "AES",
            "call": "Cipher.getInstance",
            "unresolved_slots": [],
            "literal_params": {},
        },
    }


def test_kb_v1_loads_and_all_entries_verify():
    kb = _kb()
    assert len(kb) >= 100
    bad = []
    for entry in kb.entries:
        result = kb.verify_entry(entry)
        if not result.passed:
            bad.append((entry["kb_id"], result.reason))
    assert bad == []
    assert kb.validate_all() == []
    assert kb.get("kb_v1_jca_aes_gcm_nopadding") is not None


def test_lookup_respects_token_boundaries():
    kb = _kb()
    ecdsa_hits = kb.lookup("ECDSA sign", context={"context": "ECDSA signature"}, top_k=5)
    assert all(h.kb_id != "kb_v1_std_dsa" for h in ecdsa_hits)

    dsa_hits = kb.lookup("DSA", top_k=3)
    assert any(h.kb_id == "kb_v1_std_dsa" for h in dsa_hits)

    siv_hits = kb.lookup(
        "cryptography AESGCMSIV",
        context={"calls": ["AESGCMSIV"], "imports": ["cryptography"]},
        top_k=5,
    )
    assert siv_hits and siv_hits[0].kb_id == "kb_v1_pyca_aesgcmsiv"
    assert all(h.kb_id != "kb_v1_pyca_aesgcm" for h in siv_hits)


def test_lookup_exact_api_returns_verified_knowledge_evidence():
    kb = _kb()
    hits = kb.lookup(
        "Cipher.getInstance AES/GCM/NoPadding",
        context={"calls": ["Cipher.getInstance"], "context": "AES/GCM/NoPadding"},
        top_k=3,
    )
    assert hits
    top = hits[0]
    assert top.kb_id == "kb_v1_jca_aes_gcm_nopadding"
    assert top.kind == "knowledge"
    assert top.assertions["primitive"] == "AES"
    assert top.assertions["mode"] == "GCM"
    assert set(top.supports) == {"primitive", "mode"}
    assert top.verified is True
    assert top.evidence_id == "ev_kb_1"
    payload = top.to_dict()
    assert payload["kind"] == "knowledge"
    assert payload["quote"]
    prompt = top.to_prompt_dict()
    assert prompt["kind"] == "knowledge"
    assert "raw_code" not in prompt


def test_lookup_kind_filter_and_top_k():
    kb = _kb()
    hits = kb.lookup("ES256", kind="api", top_k=2)
    assert hits and hits[0].kb_id == "kb_v1_jwa_es256"
    assert hits[0].assertions["curve"] == "P-256"
    assert hits[0].assertions["primitive"] == "ECDSA"

    params = kb.lookup("ML-KEM-768", kind="parameter", top_k=1)
    assert params and params[0].kb_id == "kb_v1_ml_kem_768"
    assert params[0].assertions.get("supports") == []
    assert params[0].constraints.get("allowed_modes") == ["ML-KEM-768"]

    two = kb.lookup("SHA-256", top_k=2)
    assert len(two) == 2


def test_knowledge_verifier_rejects_tampering():
    kb = _kb()
    good = kb.lookup("ES256", top_k=1)[0]
    assert kb.verify_evidence(good).passed

    tampered_quote = good.to_dict()
    tampered_quote["quote"] = "this is not in the snapshot"
    res = kb.verify_evidence(KnowledgeEvidence.from_dict(tampered_quote))
    assert not res.passed
    assert any(c.name == "quote_exact_span" and not c.passed for c in res.checks)

    bad_assertion = good.to_dict()
    bad_assertion["assertions"]["mode"] = "GCM"  # supports has no mode
    res = kb.verify_evidence(KnowledgeEvidence.from_dict(bad_assertion))
    assert not res.passed
    assert any(c.name == "assertions_supported" and not c.passed for c in res.checks)

    bad_constraint = good.to_dict()
    bad_constraint["constraints"]["do_not_assert"] = ["primitive"]
    res = kb.verify_evidence(KnowledgeEvidence.from_dict(bad_constraint))
    assert not res.passed
    assert any(c.name == "do_not_assert_no_conflict" and not c.passed for c in res.checks)

    missing = good.to_dict()
    missing["kb_id"] = "kb_v1_does_not_exist"
    res = kb.verify_evidence(KnowledgeEvidence.from_dict(missing))
    assert not res.passed
    assert any(c.name == "kb_entry_exists" and not c.passed for c in res.checks)

    mismatch = good.to_dict()
    mismatch["assertions"]["curve"] = "P-384"  # valid shape, but differs from KB entry
    res = kb.verify_evidence(KnowledgeEvidence.from_dict(mismatch))
    assert not res.passed
    assert any(c.name == "matches_kb_entry" and not c.passed for c in res.checks)


def test_toolbox_lookup_knowledge_tool(tmp_path):
    kb = _kb()
    box = Toolbox(tmp_path, knowledge_base=kb)
    raw = box.call("lookup_knowledge", {"query": "ES256", "top_k": 1})
    payload = json.loads(raw)
    assert payload[0]["kb_id"] == "kb_v1_jwa_es256"
    assert payload[0]["kind"] == "knowledge"
    assert len(box.calls) == 1

    no_kb = Toolbox(tmp_path)
    try:
        no_kb.call("lookup_knowledge", {"query": "ES256"})
    except ToolError as exc:
        assert "knowledge base not configured" in str(exc)
    else:
        raise AssertionError("lookup_knowledge without KB should raise ToolError")


def test_s0_injects_knowledge_evidence_and_prompt_rules(tmp_path):
    kb = _kb()
    repo = _repo(tmp_path)
    response = json.dumps({
        "fact": {"primitive": "AES", "mode": "GCM", "curve": None, "key_size": 256},
        "usage_candidates": [],
        "field_evidence": {"primitive": ["ev_0"], "mode": ["ev_0"],
                            "key_size": ["ev_0"]},
        "gaps": [],
    })
    result = run_s0(_ticket(), repo, DummyModel([response]),
                    knowledge_base=kb, knowledge_top_k=2)
    assert result.status == "accepted"
    knowledge = [e for e in result.evidence if getattr(e, "kind", "") == "knowledge"]
    assert knowledge and knowledge[0].kb_id == "kb_v1_jca_aes_gcm_nopadding"
    assert all(e.verified for e in knowledge)
    assert result.to_dict()["evidence"][-1]["kind"] == "knowledge"

    messages = build_messages(
        _ticket(), {"imports": [], "classes": []}, result.evidence,
        seed={}, knowledge_enabled=True)
    assert "Knowledge evidence rules" in messages[0]["content"]
    assert "kb_v1_jca_aes_gcm_nopadding" in messages[1]["content"]
    plain = build_messages(_ticket(), {"imports": [], "classes": []}, result.evidence, seed={})
    assert "Knowledge evidence rules" not in plain[0]["content"]


def test_knowledge_cannot_support_crypto_fact_fields(tmp_path):
    kb = _kb()
    ke = kb.lookup("ES256", top_k=1)[0]
    ev0 = EvidenceUnit("ev_0", "local", "window", "A.java", 1, 1,
                       "x", "preview", supports=["primitive", "mode", "key_size"],
                       confidence=0.4)
    fact, filtered, gaps, _ = validate_crypto_fact(
        {"primitive": "AES", "mode": "GCM", "curve": None, "key_size": 256},
        {"primitive": [ke.evidence_id], "mode": ["ev_0"], "key_size": ["ev_0"]},
        {"ev_0": ev0, ke.evidence_id: ke},
    )
    assert "primitive" not in filtered
    assert any(g.field == "primitive" for g in gaps)

    fact, filtered, gaps, _ = validate_crypto_fact(
        {"primitive": "AES", "mode": "GCM", "curve": None, "key_size": 256},
        {"primitive": ["ev_0", ke.evidence_id], "mode": ["ev_0"],
         "key_size": ["ev_0"]},
        {"ev_0": ev0, ke.evidence_id: ke},
    )
    assert filtered["primitive"] == ["ev_0"]
    assert not any(g.field == "primitive" for g in gaps)


def test_unknown_primitive_not_backed_by_knowledge(tmp_path):
    kb = _kb()
    repo = _repo(tmp_path)
    response = json.dumps({
        "fact": {"primitive": "UNKNOWN", "mode": None, "curve": None, "key_size": None},
        "field_evidence": {"primitive": ["ev_kb_1"]},
        "gaps": [],
    })
    result = run_s0(
        _ticket(), repo,
        DummyModel([response, json.dumps({"resolution": "Abstain",
                                          "abstain_reason": "done"})]),
        knowledge_base=kb, knowledge_top_k=1,
    )
    assert result.status == "abstain"
    assert result.fact.get("primitive") == "UNKNOWN"


def test_s0_knowledge_tool_gap_can_add_knowledge_evidence(tmp_path):
    kb = _kb()
    repo = _repo(tmp_path)
    first = json.dumps({
        "fact": {"primitive": "AES", "mode": "GCM", "curve": None, "key_size": 256},
        "field_evidence": {"primitive": ["ev_0"], "mode": ["ev_0"],
                            "key_size": ["ev_0"]},
        "gaps": [{"field": "mode", "gap_type": "semantic_lookup",
                  "why": "check transformation semantics",
                  "tool": "lookup_knowledge",
                  "args": {"query": "ES256", "top_k": 1}}],
    })
    second = json.dumps({
        "fact": {"primitive": "AES", "mode": "GCM", "curve": None, "key_size": 256},
        "field_evidence": {"primitive": ["ev_0"], "mode": ["ev_0"],
                            "key_size": ["ev_0"]},
        "gaps": [],
    })
    result = run_s0(_ticket(), repo, DummyModel([first, second]),
                    knowledge_base=kb, knowledge_top_k=0,
                    max_tasks_per_round=2)
    assert result.status == "accepted"
    assert result.tool_calls == 1
    assert any(getattr(e, "kind", "") == "knowledge"
               and getattr(e, "kb_id", "") == "kb_v1_jwa_es256"
               for e in result.evidence)


def test_resolve_usage_from_knowledge_token_signing():
    kb = _kb()
    ke = kb.lookup("EdDSA JWS", context={"context": "RFC 8037 EdDSA JWS"}, top_k=1)[0]
    assert ke.kb_id == "kb_v1_rfc8037_eddsa"
    cands = knowledge_usage_candidates([ke])
    assert cands[0].usage == "Token_Signing"
    assert cands[0].evidence_ids == [ke.evidence_id]

    ticket = {
        "ticket_id": "T-2026-999999", "file": "src/sign.py", "line": 1,
        "difficulty": "L1_Direct", "l4_subtype": None,
        "candidate": {"primitive": "Ed25519", "call": "eddsa_sign",
                      "unresolved_slots": [], "literal_params": {}},
    }
    out = resolve_usage(ticket, {"primitive": "Ed25519"}, [], [ke],
                        knowledge_evidence=[ke])
    assert out.value == "Token_Signing"
    assert out.method == "knowledge"
    assert out.rule == "kb_token_signing"
    assert out.evidence_ids == [ke.evidence_id]


def test_resolve_usage_knowledge_fallback_after_policy():
    kb = _kb()
    ke = kb.lookup("RFC 6979 deterministic signature",
                   context={"context": "RFC 6979 deterministic DSA/ECDSA"},
                   top_k=1)[0]
    assert ke.kb_id == "kb_v1_rfc6979_deterministic"
    ticket = {
        "ticket_id": "T-2026-999999", "file": "src/foo.py", "line": 1,
        "difficulty": "L1_Direct", "l4_subtype": None,
        "candidate": {"primitive": "HMAC", "call": "hmac_sign",
                      "unresolved_slots": [], "literal_params": {}},
    }
    out = resolve_usage(ticket, {"primitive": "HMAC"}, [], [ke],
                        knowledge_evidence=[ke])
    assert out.value == "Authentication_Signature"
    assert out.method == "knowledge"
    assert out.rule == "kb_usage"
    assert out.evidence_ids == [ke.evidence_id]
