"""Backwards-compatible module alias for `delphi.manifests`."""

from __future__ import annotations

import sys

import delphi.manifests as _impl

sys.modules[__name__] = _impl
