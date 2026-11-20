"""Evaluate HVE Assurance against the ground truth (metric definitions: docs/metrics.md).

Usage:
    python eval/evaluate.py --llm offline            # deterministic baseline
    python eval/evaluate.py --llm groq               # needs GROQ_API_KEY
    python eval/evaluate.py --llm azure              # needs AZURE_OPENAI_* settings

Each run writes eval/results/<provider>-<timestamp>.json and eval/results/<provider>-latest.json, then
prints the latest results of every provider side by side.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hve_assurance.evaluation import evaluate, render_table  # noqa: E402

RESULTS = ROOT / "eval" / "results"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", default="offline", choices=["offline", "groq", "azure"])
    ap.add_argument("--dataset", type=Path, default=ROOT / "data" / "kyc_poc")
    ap.add_argument("--repo", type=Path, default=None)
    args = ap.parse_args()

    result = evaluate(args.dataset, args.llm, args.repo)
    result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for name in (f"{result['provider']}-{stamp}.json", f"{result['provider']}-latest.json"):
        (RESULTS / name).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    latest = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*-latest.json"))]
    sys.stdout.reconfigure(encoding="utf-8")
    print(render_table(latest))
    print()
    for r in latest:
        state = "ALL TARGETS MET" if r["all_targets_met"] else "TARGETS MISSED: " + ", ".join(
            k for k, ok in r["target_checks"].items() if not ok)
        print(f"{r['provider']}: {state} | LLM calls {r['llm_calls']} (cache hits {r['llm_cache_hits']}) | "
              f"warnings {len(r['llm_warnings'])}")
    imp = result["metrics"]["impact"]
    if imp["missed"] or imp["unexpected"]:
        print(f"impact missed: {imp['missed']} | unexpected: {imp['unexpected']}")
    print("time reduction vs manual:", result["metrics"]["timing_seconds"]["reduction"])
    return 0 if result["all_targets_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
