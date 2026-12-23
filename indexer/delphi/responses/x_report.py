"""The Markdown report of X posts that may respond to records."""

from __future__ import annotations

import datetime as dt
from typing import Any

import delphi.sources.base as SB
from delphi.responses.x_strategies import Records


def report(
    found: list[dict[str, Any]],
    records: Records,
    start: dt.date,
    end: dt.date,
    errors: list[str],
    checked: bool,
    backend: str = "x",
) -> str:
    lines = [
        f"# X posts, {start} to {end}",
        "",
        f"Found by `x_candidates.py` ({backend} backend); nothing is attached. Keep only identifiable researchers, labs and journals "
        "(no anonymous accounts, aggregators or reposts), and only posts about that record's result.",
        "",
    ]
    lines += [f"> Not searched: {e}" for e in errors] + ([] if checked else ["> Not checked against attached links (no SUPABASE_DB_URL)."])
    if not found:
        return "\n".join(lines + ["", "No new posts.", ""])
    lines.append(f"{len(found)} posts.")
    for p in sorted(found, key=lambda p: (not p["researcher"], -p["followers"], p["date"])):
        mark = "bio suggests a researcher" if p["researcher"] else "bio does not say"
        meta = f"{mark}, {p['followers']} followers" if p["followers"] else mark
        lines += [
            "",
            f"## {p['name']} (@{p['handle']}), {p['date']}: {meta}",
            f"> {SB.trim(p['bio'], 200) or 'no bio returned (check profile on X)'}",
            "",
            SB.trim(p["text"], 300),
            "",
        ]
        for rid in p["records"]:
            title = (records.by_id.get(rid) or {}).get("title", "")[:90]
            lines.append(f"- `{rid}`: {title}")
            lines.append(f"  `python3 indexer/index.py discuss {rid} {p['url']}`")
    return "\n".join(lines) + "\n"
