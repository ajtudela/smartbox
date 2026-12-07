"""Smartbox protocol and domain layers.

The package is Home Assistant-agnostic: ``smartbox.protocol`` owns the
wire, ``smartbox.core`` owns the domain state, ``smartbox.device`` owns the
decoded controller facts, and ``smartbox.session`` composes them. All are
usable without the HA test harness.
"""

from importlib.metadata import PackageNotFoundError, version

from . import core, device, protocol, session, token_cache

__all__ = ["__version__", "core", "device", "protocol", "session", "token_cache"]

try:
    __version__ = version("smartbox")
except PackageNotFoundError:  # pragma: no cover - vendored/undist import
    __version__ = "0.0.0"
