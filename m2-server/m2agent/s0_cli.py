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
from .s0 import run_s0, RepoMap


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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
    ap.add_argument("--max-rounds", type=int, default=3)
    ap.add_argument("--max-tool-calls", type=int, default=8)
    args = ap.parse_args(argv)

    tickets = _load(Path(args.tickets))
    if args.limit:
        tickets = tickets[: args.limit]

    if args.backend == "ollama":
        model = OllamaModel(base_url=args.base_url or "http://localhost:11434", model=args.model)
        constructor = (OllamaModel(base_url=args.base_url or "http://localhost:11434",
                                   model=args.constructor_model)
                       if args.constructor_model else None)
    else:
        model = OpenAICompatModel(base_url=args.base_url or "http://localhost:8000/v1", model=args.model)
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
                    max_rounds=args.max_rounds,
                    max_tool_calls=args.max_tool_calls,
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
               "resolution_status": dict(resolution_counts), "errors": errors,
               "elapsed_s": round(time.monotonic() - started, 2), "out": str(out)}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
