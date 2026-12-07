"""Session composition: neutral catalog, live engine and write facade."""

from __future__ import annotations

from .catalog import (
    CatalogChanged,
    CatalogDiff,
    DeviceCatalog,
    DeviceEntry,
    NodeEntry,
    NodeTarget,
    as_node_key,
    as_node_ref,
)
from .discovery import (
    WIRE_NODE_TYPES,
    MembershipSnapshot,
    discover_catalog,
    discover_membership,
)
from .observer import Exchange, ExchangeHandler
from .session import SmartboxSession
from .writes import SessionWrites

__all__ = [
    "WIRE_NODE_TYPES",
    "CatalogChanged",
    "CatalogDiff",
    "DeviceCatalog",
    "DeviceEntry",
    "Exchange",
    "ExchangeHandler",
    "MembershipSnapshot",
    "NodeEntry",
    "NodeTarget",
    "SessionWrites",
    "SmartboxSession",
    "as_node_key",
    "as_node_ref",
    "discover_catalog",
    "discover_membership",
]
