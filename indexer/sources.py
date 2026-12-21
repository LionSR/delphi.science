"""Backwards-compatible module alias for `delphi.sources`."""

from __future__ import annotations

import sys

import delphi.sources as _impl

sys.modules[__name__] = _impl
