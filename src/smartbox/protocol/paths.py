"""REST addressing primitives.

``NodeRef``, segment encoding and node paths are pure addressing, shared by the
client (which builds read paths) and the named write operations (which build
write paths), so neither module has to import the other. ``parse_path`` reads
both spellings back, so a viewer can group a frame by node without repeating
the patterns.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import quote

__all__ = [
    "AWAY_STATUS_PATH",
    "CONNECTED_PATH",
    "DEV_DATA_PATH",
    "DISCOVERY_PATH",
    "NODES_PATH",
    "POWER_LIMIT_PATH",
    "RTC_TIME_PATH",
    "NodeRef",
    "ParsedPath",
    "device_path",
    "node_path",
    "parse_path",
]

#: Device-level leaves shared by the client, the named writes and the observer.
CONNECTED_PATH = "connected"
AWAY_STATUS_PATH = "mgr/away_status"
POWER_LIMIT_PATH = "htr_system/power_limit"
RTC_TIME_PATH = "mgr/rtc/time"
NODES_PATH = "mgr/nodes"
DEV_DATA_PATH = "dev_data"
DISCOVERY_PATH = "mgr/discovery"

#: The node leaves the socket addresses: ``/htr/0/status`` and friends.
_NODE_LEAVES = frozenset({"status", "setup", "prog", "version"})

_REST_NODE = re.compile(r"devs/([^/]+)/([a-z_]+)/(\d+)/([^/?]+)$")
_SOCKET_NODE = re.compile(r"/([a-z_]+)/([^/?]+)/([^/?]+)$")


@dataclass(frozen=True)
class NodeRef:
    """Path reference to one node: ``devs/<dev>/<node_type>/<addr>/...``."""

    node_type: str
    addr: str


@dataclass(frozen=True)
class ParsedPath:
    """Where one REST or socket path points, without reading its body.

    ``dev_id`` is set by the REST form only (``devs/<dev>/...``); a socket
    event carries the device in its envelope. ``slot`` is the leaf when it is
    one of the four addressed leaves, so a viewer groups ``status`` updates
    apart from an unknown leaf on the same node. ``managed`` is the whole path
    when the node form does not address it (``htr_system/power_limit``,
    ``mgr/nodes``, or a node leaf outside the four).
    """

    dev_id: str | None = None
    node_type: str | None = None
    addr: str | None = None
    leaf: str | None = None
    managed: str | None = None

    @property
    def slot(self) -> str | None:
        """The addressed node leaf, or None for any other leaf."""
        return self.leaf if self.leaf in _NODE_LEAVES else None


def _encode_segment(value: str) -> str:
    """URL-encode one path segment (dev ids/node addresses are opaque)."""
    return quote(value, safe="")


def node_path(dev_id: str, node: NodeRef, leaf: str) -> str:
    """Build ``devs/<dev>/<type>/<addr>/<leaf>``."""
    return f"devs/{_encode_segment(dev_id)}/{_encode_segment(node.node_type)}/{_encode_segment(node.addr)}/{leaf}"


def device_path(dev_id: str, leaf: str) -> str:
    """Build ``devs/<dev>/<leaf>`` for a device-level endpoint."""
    return f"devs/{_encode_segment(dev_id)}/{leaf}"


def parse_path(path: str | None) -> ParsedPath:
    """Read one wire path in its REST or socket spelling.

    REST paths are ``devs/<dev>/<type>/<addr>/<leaf>``; socket events are
    ``/<type>/<addr>/<leaf>`` for the four addressed leaves. Every other path
    comes back as ``managed`` without its leading slash
    (``htr_system/power_limit``, ``mgr/nodes``, ``htr/0/boost_mode``). Parsing
    only says where a path points, never what a body means.
    """
    if not path:
        return ParsedPath()
    rest = _REST_NODE.match(path)
    if rest:
        dev_id, node_type, addr, leaf = rest.groups()
        return ParsedPath(dev_id, node_type, addr, leaf)
    if not path.startswith("/"):
        return ParsedPath(managed=path)
    socket = _SOCKET_NODE.match(path)
    if socket:
        node_type, addr, leaf = socket.groups()
        if leaf in _NODE_LEAVES:
            return ParsedPath(None, node_type, addr, leaf)
    return ParsedPath(managed=path.removeprefix("/"))
