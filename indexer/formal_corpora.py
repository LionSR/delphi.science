"""Backwards-compatible module alias for `delphi.formal.corpora`."""

from __future__ import annotations

import sys

import delphi.formal.corpora as _impl

sys.modules[__name__] = _impl
