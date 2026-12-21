"""Backwards-compatible module alias for `delphi.db.store`."""

from __future__ import annotations

import sys

import delphi.db.store as _impl

sys.modules[__name__] = _impl
