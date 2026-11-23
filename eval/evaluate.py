"""Evaluate HVE Assurance against a dataset's ground truth (metric definitions: docs/metrics.md).

Usage:
    python eval/evaluate.py --llm offline                          # development dataset (data/kyc_poc)
    python eval/evaluate.py --llm offline --dataset data/<name>    # any dataset, e.g. the held-out one
    python eval/evaluate.py --llm azure --dataset data/<name> --record-first-run
    python eval/evaluate.py --list                                 # datasets and whether they are held out

Each run writes eval/results/<dataset>/<provider>-<timestamp>.json and -latest.json (gitignored), then
prints the latest results of every provider for that dataset side by side. ``--record-first-run`` also
writes the tracked eval/holdout/<dataset>/first-run-<provider>.json, which is never overwritten: it is
the honest held-out score, measured before anything was changed in response to the dataset.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hve_assurance.evaluation import evaluate, latest_results, list_datasets, render_table, save_result  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", default="offline", choices=["offline", "groq", "azure"])
    ap.add_argument("--dataset", type=Path, default=ROOT / "data" / "kyc_poc")
    ap.add_argument("--repo", type=Path, default=None)
    ap.add_argument("--record-first-run", action="store_true",
                    help="Also record the tracked first-run result for a held-out dataset (refuses to overwrite)")
    ap.add_argument("--list", action="store_true", help="List datasets and exit")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.list:
        for d in list_datasets():
            print(f"{d['name']:<24} {'held-out' if d['held_out'] else 'development'}  frozen {d['frozen']}  "
                  f"ground truth sha256 {d['ground_truth_sha256'][:12]}")
        return 0

    result = evaluate(args.dataset, args.llm, args.repo)
    result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    for p in save_result(result, record_first_run=args.record_first_run):
        print(f"wrote {p.relative_to(ROOT)}")

    latest = latest_results(result["dataset"])
    print(f"\nDataset: {result['dataset']} ({'held-out' if result['held_out'] else 'development'})")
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
