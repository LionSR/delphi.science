#!/usr/bin/env bash
# Builds the delphi wheel, installs it in a new environment, and imports every module there, away from the checkout.
set -euo pipefail
indexer="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
python3 -m venv "$tmp/env"
"$tmp/env/bin/pip" wheel --quiet --no-deps --wheel-dir "$tmp" "$indexer"
"$tmp/env/bin/pip" install --quiet "$(echo "$tmp"/*.whl)[all]"
mkdir "$tmp/empty" && cd "$tmp/empty"
"$tmp/env/bin/python" - <<'PY'
import importlib
import pkgutil

import delphi
from delphi.core.constants import DATA

names = [m.name for m in pkgutil.walk_packages(delphi.__path__, "delphi.")]
for name in names:
    importlib.import_module(name)
assert (DATA / "blogs.json").is_file() and (DATA / "prompts" / "label.md").is_file()
print(f"{len(names)} modules import from {delphi.__path__[0]}")
PY
