#!/usr/bin/env python3
"""Looks for unexpected finds from anywhere: research news with the reactions to it, and new papers that bear on an open problem (delphi.radar).

Prints a short report, also into the summary of a workflow run. Nothing is written to a record.

    python3 indexer/radar.py --days 2 --allow-paid-deepseek --max-cost-usd 0.20
    X_BEARER_TOKEN=... python3 indexer/radar.py     # searches X as well, which costs money for each post read
"""

from __future__ import annotations

import argparse
import os
import sys

import delphi.index.deepseek as deepseek
from delphi import radar


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=2, help="how far back to look, 1 to 6")
    ap.add_argument("--allow-paid-deepseek", action="store_true", help="authorize DeepSeek for this run; needs a positive cap")
    ap.add_argument("--max-cost-usd", help="spending cap of the run (default: ORI_DEEPSEEK_MAX_RUN_USD)")
    ap.add_argument("--follow", default="", help="search words of an event whose reactions are looked for as well, for a week")
    args = ap.parse_args(argv)
    enabled, cap = deepseek.generation_settings()
    if args.max_cost_usd is not None:
        cap = deepseek.parse_usd(args.max_cost_usd, "--max-cost-usd must be a finite nonnegative number")
    deepseek.GENERATION_BUDGET = deepseek.GenerationBudget(enabled or args.allow_paid_deepseek, cap)
    deepseek.GENERATION_BUDGET.require_enabled()
    try:
        found = radar.run(min(6, max(1, args.days)), x_token=os.environ.get("X_BEARER_TOKEN", "").strip(), follow=" ".join(args.follow.split())[:80])
    except deepseek.Refused as err:
        print(f"::error::Radar: {err}")
        return 1
    text = radar.report(found)
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    return 0 if found.read else 1


if __name__ == "__main__":
    sys.exit(main())
