"""Backwards-compatible module alias for `delphi.core.schema`."""

from __future__ import annotations

import sys

import delphi.core.schema as _impl

sys.modules[__name__] = _impl
