"""Backwards-compatible module alias for `delphi.core.taxonomy`."""

from __future__ import annotations

import sys

import delphi.core.taxonomy as _impl

sys.modules[__name__] = _impl
