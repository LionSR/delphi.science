"""arXiv-to-AI citation discovery, source parsing, and resolution backing `indexer/arxiv_citations.py`.

- `discover`     — candidate arXiv paper discovery via OpenAlex, INSPIRE-HEP, and local indexed records
- `source_parse` — arXiv HTML / e-print tarball parsing, direct AI URL detection, and per-paper extraction
- `resolve`      — AI citation edge resolution, DB persistence, AI resolver loading, and summary stats
"""
