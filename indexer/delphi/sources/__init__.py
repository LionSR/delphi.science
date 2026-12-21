"""Source adapters and registry detectors backing `indexer/sources.py`.

Importing `sources` here guarantees base primitives (`Source`, `NotFound`, `SourceError`, HTTP helpers)
initialize before any submodule adapter executes, so both `import sources` and
`import delphi.sources.<adapter>` work in any order without circular imports.
"""

from __future__ import annotations

from typing import Any

import sources as _sources


def __getattr__(name: str) -> Any:
    return getattr(_sources, name)
