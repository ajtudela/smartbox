"""Passive observation of the client calls the session makes.

The app needs the vendor's REST responses as evidence: discovery fills the
catalog, verification reads confirm or repair a write, and error bodies explain
refusals. This module wraps the client for the session without becoming a
write host or changing the client contract.
"""

# ruff: noqa: ANN401, BLE001

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, is_dataclass
import time
from typing import Any

from smartbox.protocol.paths import (
    AWAY_STATUS_PATH,
    CONNECTED_PATH,
    DEV_DATA_PATH,
    DISCOVERY_PATH,
    NODES_PATH,
    POWER_LIMIT_PATH,
    RTC_TIME_PATH,
    device_path,
    node_path,
)

__all__ = ["Exchange", "ExchangeHandler"]

ExchangeHandler = Callable[["Exchange"], Awaitable[None]]
_NODE_ARGS = 2


@dataclass(frozen=True, slots=True)
class Exchange:
    """One REST call the session made, request and result."""

    method: str
    path: str | None
    request: object
    response: object
    error: str | None
    elapsed_ms: float


def _plain(value: object) -> object:
    """Convert client arguments/results into JSON-safe evidence."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if is_dataclass(value) and not isinstance(value, type):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]
    return repr(value)


_BOX_PATHS = {
    "get_connected": CONNECTED_PATH,
    "get_away_status": AWAY_STATUS_PATH,
    "get_power_limit": POWER_LIMIT_PATH,
    "get_rtc_time": RTC_TIME_PATH,
    "get_nodes": NODES_PATH,
    "get_dev_data": DEV_DATA_PATH,
    "get_discovery": DISCOVERY_PATH,
}


def _path_for(method: str, args: tuple[Any, ...]) -> str | None:
    """Best-effort wire path for the named client method."""
    path: str | None = None
    if not args:
        if method in {"get_devices", "get_grouped_devices"}:
            path = method
    elif method == "post":
        path = str(args[0])
    elif method.startswith("get_node_") and len(args) >= _NODE_ARGS:
        path = node_path(str(args[0]), args[1], method.removeprefix("get_node_"))
    elif method in _BOX_PATHS:
        path = device_path(str(args[0]), _BOX_PATHS[method])
    return path


class _ObservingClient:
    """Forward every client call and report its request/result.

    Only callable attributes are instrumented; properties such as ``auth`` and
    ``session`` pass through untouched. Observer failures never affect the
    call.
    """

    def __init__(self, inner: object, handler: ExchangeHandler) -> None:
        """Wrap ``inner`` and report each call to ``handler``."""
        self._inner = inner
        self._handler = handler

    def __getattr__(self, name: str) -> Any:
        """Return a forwarding callable for client methods."""
        attr = getattr(self._inner, name)
        if not callable(attr) or name == "close":
            return attr

        async def observed(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            path = _path_for(name, args)
            if name == "post" and len(args) > 1:
                request = args[1]
            elif kwargs:
                request = {"args": args, "kwargs": kwargs}
            else:
                request = args
            try:
                result = await attr(*args, **kwargs)
            except Exception as err:
                await self._report(
                    Exchange(
                        method=name,
                        path=path,
                        request=_plain(request),
                        response=None,
                        error=(
                            f"{type(err).__name__}: {err}"
                            if str(err)
                            else type(err).__name__
                        ),
                        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
                    )
                )
                raise
            await self._report(
                Exchange(
                    method=name,
                    path=path,
                    request=_plain(request),
                    response=_plain(result),
                    error=None,
                    elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
                )
            )
            return result

        return observed

    async def _report(self, exchange: Exchange) -> None:
        try:
            await self._handler(exchange)
        except Exception:  # a broken observer must not break the session
            return
