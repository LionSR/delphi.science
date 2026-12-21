"""Backwards-compatible module alias for `delphi.citations.software`."""

from __future__ import annotations

import sys

import delphi.citations.software as _impl

sys.modules[__name__] = _impl
