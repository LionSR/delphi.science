"""Modular canonical work identity grouping backing `indexer/works.py`.

- `matching` — pure title, slug, and person-level author matching + `LinkEvidence`/`WorkGroup`
- `edges`    — live-record normalization, umbrella/citation detection, and edge-building passes
- `graph`    — Union-Find component assembly (`build_work_groups`) and Postgres I/O
"""
