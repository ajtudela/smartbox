"""Core layer - domain state.

The versioned state store, pending-write confirmation, availability-window
logic and the reconnection policy, as HA-agnostic asyncio driven by typed
protocol events (``smartbox.protocol.Event``), exposing typed change
notifications. Zero ``homeassistant`` imports (enforced by the library
tests); it must stay testable against the fake transport without the HA
test harness.
"""

from .engine import (
    SUPERVISE_RUN_RESET_SECONDS,
    UNAVAILABLE_DELAY,
    WRITE_CONFIRM_TIMEOUT,
    SmartboxEngine,
)
from .merging import is_empty_slot, normalize_node_addr, valid_power_limit
from .state import (
    Change,
    DeviceChange,
    DeviceRemoved,
    DeviceState,
    FeedChange,
    NodeAdded,
    NodeChange,
    NodeRemoved,
    NodeState,
    WorldState,
    node_device_id,
    node_key,
)

__all__ = [
    "SUPERVISE_RUN_RESET_SECONDS",
    "UNAVAILABLE_DELAY",
    "WRITE_CONFIRM_TIMEOUT",
    "Change",
    "DeviceChange",
    "DeviceRemoved",
    "DeviceState",
    "FeedChange",
    "NodeAdded",
    "NodeChange",
    "NodeRemoved",
    "NodeState",
    "SmartboxEngine",
    "WorldState",
    "is_empty_slot",
    "node_device_id",
    "node_key",
    "normalize_node_addr",
    "valid_power_limit",
]
