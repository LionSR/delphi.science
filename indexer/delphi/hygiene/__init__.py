"""Modular graph-wide hygiene passes backing `indexer/hygiene.py`.

- `author_aliases` — pure author-profile indexing, candidate collection, and canonical alias selection
- `citations`      — citation-graph key/link normalization and citation count drift refresh
- `authors`        — DB-facing author resync, alias input fetching/application, and orphan pruning
- `crossref`       — Crossref authorship/ORCID and deposited reference ingestion
"""
