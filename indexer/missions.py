"""Backwards-compatible module alias for `delphi.missions`."""

from __future__ import annotations

import sys

import delphi.missions as _impl

sys.modules[__name__] = _impl
