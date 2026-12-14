"""CLI for the S0 minimal evidence-induction loop.

Example:
    python -m m2agent.s0_cli --tickets data/tickets_w4_dev.jsonl \
      --repo-root repos --out ../results/s0_smoke/results.jsonl \
      --model qwen2.5-coder:14b --backend ollama --limit 10
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from .models import ModelError, OllamaModel, OpenAICompatModel
from .s0 import S0_OUTPUT_SCHEMA, run_s0, RepoMap


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_scaffold_config(path: str | Path) -> dict:
    """Accept both a bare config and an exported candidate wrapper."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("config"), dict):
        return raw["config"]
    return raw


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S0 minimal evidence-induction loop")
    ap.add_argument("--tickets", required=True)
    ap.add_argument("--repo-root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend", choices=["ollama", "openai"], default="ollama")
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--model", default="qwen2.5-coder:14b")
    ap.add_argument("--constructor-model", default=None,
                    help="optional 7B model for evidence summaries; default deterministic")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-rounds", type=int, default=None)
    ap.add_argument("--max-tool-calls", type=int, default=None)
    ap.add_argument("--max-tasks-per-round", type=int, default=None)
    ap.add_argument("--scaffold-config", default=None,
                    help="resolved scaffold JSON; S0/S2 keys configure the loop")
    ap.add_argument("--num-ctx", type=int, default=8192,
                    help="Ollama context window (num_ctx)")
    ap.add_argument("--max-tokens", type=int, default=4096,
                    help="max generated tokens (num_predict)")
    ap.add_argument("--think", choices=["auto", "true", "false"], default="auto",
                    help="Ollama thinking mode; false for strict JSON")
    args = ap.parse_args(argv)

    config = {}
    if args.scaffold_config:
        config = _load_scaffold_config(args.scaffold_config)
    s0_cfg = config.get("S0") or {}
    s2_cfg = config.get("S2") or {}
    max_rounds = args.max_rounds if args.max_rounds is not None else int(s0_cfg.get("max_rounds", 3))
    max_tool_calls = (args.max_tool_calls if args.max_tool_calls is not None
                      else int(s0_cfg.get("max_tool_calls", 8)))
    max_tasks = (args.max_tasks_per_round if args.max_tasks_per_round is not None
                 else int(s2_cfg.get("max_tasks")
                          or s0_cfg.get("max_tasks_per_round", 2)))
    gap_templates = s0_cfg.get("gap_task_templates") or s2_cfg.get("task_templates")
    from_file_required = bool(s2_cfg.get("from_file_required", False))
    retry_alternate_tool = bool(s2_cfg.get("retry_alternate_tool", False))
    require_inspect = bool(s2_cfg.get("require_inspect_on_required_gap", False))
    trace_constants = bool(s2_cfg.get("trace_constants", False))
    trace_modulus = bool(s2_cfg.get("trace_modulus", False))
    trace_recursive = bool(s2_cfg.get("trace_recursive_constants", False))

    tickets = _load(Path(args.tickets))
    if args.limit:
        tickets = tickets[: args.limit]

    think_value = None if args.think == "auto" else (args.think == "true")
    if args.backend == "ollama":
        model = OllamaModel(base_url=args.base_url or "http://localhost:11434",
                            model=args.model, num_ctx=args.num_ctx,
                            max_tokens=args.max_tokens,
                            format_schema=S0_OUTPUT_SCHEMA, think=think_value)
        constructor = (OllamaModel(base_url=args.base_url or "http://localhost:11434",
                                   model=args.constructor_model, num_ctx=args.num_ctx)
                       if args.constructor_model else None)
    else:
        model = OpenAICompatModel(base_url=args.base_url or "http://localhost:8000/v1",
                                  model=args.model, max_tokens=args.max_tokens,
                                  format_schema=S0_OUTPUT_SCHEMA)
        constructor = (OpenAICompatModel(base_url=args.base_url or "http://localhost:8000/v1",
                                         model=args.constructor_model)
                       if args.constructor_model else None)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    repo_root = Path(args.repo_root)
    maps: dict[str, RepoMap] = {}
    counts: Counter = Counter()
    usage_counts: Counter = Counter()
    resolution_counts: Counter = Counter()
    errors = []
    started = time.monotonic()

    with out.open("w", encoding="utf-8") as fh:
        for i, ticket in enumerate(tickets, start=1):
            repo = repo_root / ticket["repo_id"]
            if not repo.is_dir():
                counts["skipped_missing_repo"] += 1
                continue
            repo_map = maps.setdefault(ticket["repo_id"], RepoMap(repo))
            try:
                result = run_s0(
                    ticket, repo, model,
                    constructor_model=constructor,
                    max_rounds=max_rounds,
                    max_tool_calls=max_tool_calls,
                    max_tasks_per_round=max_tasks,
                    gap_task_templates=gap_templates,
                    from_file_required=from_file_required,
                    retry_alternate_tool=retry_alternate_tool,
                    require_inspect_on_required_gap=require_inspect,
                    trace_constants=trace_constants,
                    trace_modulus=trace_modulus,
                    trace_recursive_constants=trace_recursive,
                    repository_map=repo_map,
                )
            except (ModelError, RuntimeError, OSError) as exc:
                counts["error"] += 1
                errors.append({"ticket_id": ticket["ticket_id"], "error": str(exc)})
                print(f"[{i}/{len(tickets)}] error {ticket['ticket_id']}: {exc}", file=sys.stderr)
                continue
            row = {"ticket_id": ticket["ticket_id"], "repo_id": ticket["repo_id"], **result.to_dict()}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            counts[result.status] += 1
            method = result.usage_resolution.method if result.usage_resolution else "none"
            usage_counts[method] += 1
            resolution_counts[result.resolution_status()] += 1
            print(f"[{i}/{len(tickets)}] {ticket['ticket_id']} {result.status} "
                  f"rounds={result.rounds} tools={result.tool_calls} usage={method}",
                  file=sys.stderr)

    summary = {"tickets": len(tickets), "outcomes": dict(counts),
               "usage_resolution": dict(usage_counts),
               "resolution_status": dict(resolution_counts),
               "scaffold_config": args.scaffold_config,
               "num_ctx": args.num_ctx,
               "max_tokens": args.max_tokens,
               "think": args.think,
               "loop_config": {"max_rounds": max_rounds,
                               "max_tool_calls": max_tool_calls,
                               "max_tasks_per_round": max_tasks,
                               "from_file_required": from_file_required,
                               "retry_alternate_tool": retry_alternate_tool,
                               "require_inspect_on_required_gap": require_inspect,
                               "trace_constants": trace_constants,
                               "trace_modulus": trace_modulus,
                               "trace_recursive_constants": trace_recursive},
               "errors": errors,
               "elapsed_s": round(time.monotonic() - started, 2), "out": str(out)}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
