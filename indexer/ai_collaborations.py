#!/usr/bin/env python3
"""Extract evidence-level AI collaboration history from linked GitHub repositories (`delphi.ai_ack.collaborations`).

    python3 indexer/ai_collaborations.py LionSR/CertifiedGaps --dry-run --json
    python3 indexer/ai_collaborations.py LionSR/CertifiedGaps --record-id app/APP-261217-0000
    python3 indexer/ai_collaborations.py --all-linked --max-repos 5 --refresh
"""

from __future__ import annotations

import argparse

from delphi.ai_ack.collaborations import scan_linked
from delphi.core.identity import norm_gh_repo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", nargs="?", default="", help="GitHub owner/repository; omit with --all-linked")
    parser.add_argument("--record-id", dest="record_ids", metavar="RECORD_ID", action="append", default=[],
                        help="record to mark; repeatable, otherwise discovered from repository links")
    parser.add_argument("--all-linked", action="store_true", help="scan repositories linked from any live Delphi record")
    parser.add_argument("--max-repos", type=int, default=5)
    parser.add_argument("--max-prs", type=int, default=100)
    parser.add_argument("--max-commits", type=int, default=100)
    parser.add_argument("--skip-history", dest="include_history", action="store_false")
    parser.add_argument("--refresh", action="store_true", help="refresh GitHub responses instead of using the persistent cache")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", dest="as_json", action="store_true")
    options = vars(parser.parse_args(argv))
    if bool(options["repo"]) == options.pop("all_linked"):
        parser.error("give either owner/repository or --all-linked")
    if options["repo"]:
        options["repo"] = norm_gh_repo(options["repo"]) or parser.error("invalid GitHub owner/repository")
    return scan_linked(**options)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err))
