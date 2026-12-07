# ruff: noqa: ARG002, EM101, TRY003
"""The passive REST observer used by the app."""

from __future__ import annotations

import json
from typing import cast

from smartbox.protocol.paths import NodeRef
from smartbox.session.observer import Exchange, _ObservingClient


class FakeClient:
    async def post(self, path: str, body: dict[str, object]) -> None:
        self.last = (path, body)

    async def get_node_status(self, dev_id: str, node: NodeRef) -> dict[str, object]:
        return {"stemp": "21.0"}


async def test_observer_reports_request_and_response() -> None:
    seen: list[Exchange] = []

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(FakeClient(), handler)
    await client.post("devs/d1/htr/0/status", {"stemp": "21.0"})

    assert len(seen) == 1
    assert seen[0].method == "post"
    assert seen[0].path == "devs/d1/htr/0/status"
    assert seen[0].request == {"stemp": "21.0"}
    assert seen[0].error is None


async def test_observer_reports_errors_and_keeps_forwarding() -> None:
    seen: list[Exchange] = []

    class Broken:
        async def post(self, path, body):
            raise RuntimeError("refused")

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(Broken(), handler)
    try:
        await client.post("devs/d1", {})
    except RuntimeError:
        pass
    else:
        raise AssertionError("the client error must propagate")

    assert seen[0].error == "RuntimeError: refused"


async def test_observer_normalizes_node_args_for_json() -> None:
    seen: list[Exchange] = []

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(FakeClient(), handler)
    await client.get_node_status("d1", NodeRef("htr", "0"))

    json.dumps({"request": seen[0].request, "response": seen[0].response})
    request = cast("list[object]", seen[0].request)
    assert request[1] == {"node_type": "htr", "addr": "0"}


async def test_observer_labels_box_level_paths() -> None:
    seen: list[Exchange] = []

    class Client:
        async def get_power_limit(self, dev_id: str):
            return {"power_limit": 1200}

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(Client(), handler)
    await client.get_power_limit("d1")
    assert seen[0].path == "devs/d1/htr_system/power_limit"


async def test_observer_reports_an_unusual_response_as_repr() -> None:
    seen: list[Exchange] = []

    class Client:
        async def get_devices(self) -> object:
            return object()

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(Client(), handler)
    await client.get_devices()
    assert seen[0].path == "get_devices"
    assert isinstance(seen[0].response, str)
    assert seen[0].response.startswith("<object object at")


async def test_observer_records_keyword_arguments() -> None:
    seen: list[Exchange] = []

    async def handler(exchange: Exchange) -> None:
        seen.append(exchange)

    client = _ObservingClient(FakeClient(), handler)
    await client.get_node_status("d1", node=NodeRef("htr", "0"))
    assert seen[0].request == {
        "args": ["d1"],
        "kwargs": {"node": {"node_type": "htr", "addr": "0"}},
    }


async def test_a_failing_observer_callback_is_swallowed() -> None:
    async def handler(_exchange: Exchange) -> None:
        msg = "observer failed"
        raise RuntimeError(msg)

    client = _ObservingClient(FakeClient(), handler)
    await client.get_node_status("d1", NodeRef("htr", "0"))
