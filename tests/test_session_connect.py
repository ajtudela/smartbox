"""Composition-root wiring for SmartboxSession.connect."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from smartbox.core.engine import SmartboxEngine
from smartbox.protocol import AuthConfig, SmartboxError
from smartbox.session import DeviceCatalog, SmartboxSession

CONFIG = AuthConfig(
    api_host="https://example.test",
    basic_auth_creds="basic",
    serial_id="1",
    username="user@example.test",
    password="pw",
)


class FakeAuth:
    seed_accepted = True
    last_grant = "refresh_token"

    async def get_token(self):
        return SimpleNamespace(access_token="access")


class FakeClient:
    last: FakeClient | None = None

    def __init__(self, config, session=None, *, on_grant=None, initial_tokens=None):
        self.config = config
        self.session = session or object()
        self.on_grant = on_grant
        self.initial_tokens = initial_tokens
        self.auth = FakeAuth()
        self.closed = False
        FakeClient.last = self

    async def get_api_version(self):
        return {"version": "1"}

    async def close(self):
        self.closed = True


class FakeTransport:
    last: FakeTransport | None = None

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        FakeTransport.last = self

    async def close(self):
        return None


async def test_connect_forwards_the_injected_seams():
    websession = object()
    initial = object()
    grant = AsyncMock()
    raw = AsyncMock()
    exchange = AsyncMock()
    with (
        patch("smartbox.session.session.SmartboxClient", FakeClient),
        patch(
            "smartbox.session.session.discover_catalog",
            AsyncMock(return_value=DeviceCatalog()),
        ),
        patch("smartbox.session.session.ws_user_transport", FakeTransport),
    ):
        session = await SmartboxSession.connect(
            config=CONFIG,
            websession=websession,
            on_grant=grant,
            initial_tokens=initial,
            on_raw_frame=raw,
            on_exchange=exchange,
        )

    client = FakeClient.last
    transport = FakeTransport.last
    assert client is not None
    assert transport is not None
    assert client.session is websession
    assert client.on_grant is grant
    assert client.initial_tokens is initial
    assert transport.args[0].manager is client.auth
    assert transport.kwargs["session"] is websession
    assert transport.kwargs["on_raw_frame"] is raw
    assert session.token_origin == "restored"
    assert await session.api_version() == {"version": "1"}
    exchange.assert_awaited()
    await session.close()
    assert client.closed


async def test_close_releases_the_client_even_when_transport_close_fails():
    class FailingTransport:
        async def close(self):
            msg = "close failed"
            raise RuntimeError(msg)

    client = FakeClient(CONFIG)
    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=SmartboxEngine(),
        client=client,
        transport=FailingTransport(),
    )
    await session.close()
    assert client.closed
    assert session.closed


async def test_connect_closes_the_client_when_discovery_fails():
    with (
        patch("smartbox.session.session.SmartboxClient", FakeClient),
        patch(
            "smartbox.session.session.discover_catalog",
            AsyncMock(side_effect=SmartboxError("boom")),
        ),
        pytest.raises(SmartboxError, match="boom"),
    ):
        await SmartboxSession.connect(config=CONFIG)

    assert FakeClient.last is not None
    assert FakeClient.last.closed


async def test_close_stops_supervision_before_the_transport() -> None:
    events: list[str] = []

    class RecordingEngine(SmartboxEngine):
        async def stop(self) -> None:
            events.append("engine")
            await super().stop()

    class RecordingTransport:
        async def close(self) -> None:
            events.append("transport")

    client = FakeClient(CONFIG)
    session = SmartboxSession(
        catalog=DeviceCatalog(),
        engine=RecordingEngine(),
        client=client,  # type: ignore[arg-type]
        transport=RecordingTransport(),  # type: ignore[arg-type]
    )
    await session.close()
    assert events == ["engine", "transport"]
    assert client.closed
