"""Backwards-compatible module alias for `delphi.formal.curated`."""

from __future__ import annotations

import sys

import delphi.formal.curated as _impl

sys.modules[__name__] = _impl
