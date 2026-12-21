"""Backwards-compatible module alias for `delphi.common`."""

from __future__ import annotations

import sys

import delphi.common as _impl

sys.modules[__name__] = _impl
