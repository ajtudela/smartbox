"""Reseller table: the vendor's per-reseller API endpoints.

The values are pinned by ``tests/test_lib_contract.py``. The model is a
frozen dataclass rather than a validating one: callers only read fields,
so construction cannot fail and there is no validation-error path to
handle.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import ClassVar

from .errors import ResellerNotExistError

_LOGGER = logging.getLogger(__name__)

_SMARTBOX_GENERIC_BASIC_AUTH = "NTRiY2NiZmI0MWE5YTUxMTNmMDQ4OGQwOnZkaXZkaQ=="
#: The vendor's generic basic-auth value, for callers that build a config
#: without a reseller entry.
GENERIC_BASIC_AUTH = _SMARTBOX_GENERIC_BASIC_AUTH

# The API host most CURRENT vendor apps dial. Every decoded ws_user bundle
# except Elnur uses it (2026-11-15 public-app audit); Elnur's current bundle
# points at api-elnur.helki.com. The EHC row keeps its legacy api-ehc host,
# but its socket.io transport is not supported by 3.x. A reseller row's
# ``api_url`` is the BRAND KEY, not a host: it selects the Basic credential,
# the serial id and the ``x-referer``, and it keys the config entry's unique id.
API_HOST = "users-api.helki.com"


def api_base_url(reseller: SmartboxReseller | None = None) -> str:
    """Return the base URL for a reseller, or the shared host when omitted."""
    host = reseller.api_host if reseller is not None else API_HOST
    return f"https://{host}"


@dataclass(frozen=True)
class SmartboxReseller:
    """Model of a Smartbox reseller config."""

    name: str = "Smartbox"
    web_url: str = ""
    api_url: str = ""
    basic_auth: str = _SMARTBOX_GENERIC_BASIC_AUTH
    serial_id: int = 0
    api_host: str = API_HOST


class AvailableResellers:
    """Resellers that have been verified."""

    resellers: ClassVar[dict[str, SmartboxReseller]] = {
        "api": SmartboxReseller(
            name="Helki",
            web_url="https://app.helki.com/",
            api_url="api",
            serial_id=1,
        ),
        "api-lhz": SmartboxReseller(
            name="Lucht LHZ",
            web_url="https://smartcontrol.lucht-lhz.de/",
            api_url="api-lhz",
            serial_id=2,
        ),
        "api-ehc": SmartboxReseller(
            name="Electric Heating Company",
            web_url="https://control.electric-heatingcompany.co.uk/",
            api_url="api-ehc",
            serial_id=3,
            api_host="api-ehc.helki.com",
        ),
        "api-climastar": SmartboxReseller(
            name="Climastar",
            web_url="https://avantwifi.climastar.es/",
            api_url="api-climastar",
            serial_id=5,
        ),
        # Constants decoded from the published Perry mobile bundle
        # (it.perryhome.te, build 2025-07-10): serial 6, client name "perry",
        # generic credential. The web app (te.perryhome.it, 2.52.1) dials the
        # shared host; the mobile build still names api-perry.helki.com, which
        # answers as an alias of the same deployment. Live login unverified.
        "api-perry": SmartboxReseller(
            name="Perry",
            web_url="https://te.perryhome.it/",
            api_url="api-perry",
            serial_id=6,
        ),
        "api-elnur": SmartboxReseller(
            name="Elnur",
            web_url="https://remotecontrol.elnur.es/",
            api_url="api-elnur",
            serial_id=7,
            api_host="api-elnur.helki.com",
        ),
        "api-valderoma": SmartboxReseller(
            name="Valderoma",
            web_url="https://wifi.valderoma.fr/",
            api_url="api-climastar",
            serial_id=8,
        ),
        "api-iheatcontrol": SmartboxReseller(
            name="iHeat Control",
            web_url="https://app.iheatcontrol.com/",
            api_url="api-evconfort",
            serial_id=9,
        ),
        "api-hjm": SmartboxReseller(
            name="HJM",
            web_url="https://api.calorhjm.com/",
            api_url="api-hjm",
            serial_id=10,
        ),
        "api-evconfort": SmartboxReseller(
            name="Electrorad",
            web_url="https://app.controls-electrorad.co.uk/",
            api_url="api-evconfort",
            serial_id=12,
        ),
        "api-haverland": SmartboxReseller(
            name="Haverland",
            web_url="https://i2control.haverland.com/",
            api_url="api-haverland",
            basic_auth="NTU2ZDc0MWI3OGUzYmU5YjU2NjA3NTQ4OnZkaXZkaQ==",
            serial_id=14,
        ),
        # Tenant constants decoded from the vendor's Tevolve web bundle
        # (tevolve.termoweb.net, 2026-10-20); live login not yet exercised.
        "api-tevolve": SmartboxReseller(
            name="Tevolve",
            web_url="https://tevolve.termoweb.net/",
            api_url="api-tevolve",
            basic_auth="NWM0OWRjZTk3NzUxMDM1MTUwNmM0MmRiOnRldm9sdmU=",
            serial_id=15,
        ),
        # The Ducaheat portal (ducaheat.termoweb.net, decoded 2026-11-21)
        # serves the same Tevolve build: serial 15, the Tevolve client
        # credential, users-api.helki.com and ws_user, with the Ducasa theme.
        # The row resolves to the api-tevolve tenant and exists so Ducasa
        # users find their brand in the picker. Live login unverified.
        "api-ducaheat": SmartboxReseller(
            name="Ducasa (Ducaheat)",
            web_url="https://ducaheat.termoweb.net/",
            api_url="api-tevolve",
            basic_auth="NWM0OWRjZTk3NzUxMDM1MTUwNmM0MmRiOnRldm9sdmU=",
            serial_id=15,
        ),
        "api-technoterm": SmartboxReseller(
            name="Technotherm",
            web_url="https://ttiapp.technotherm.com/",
            api_url="api-lhz",
            serial_id=16,
        ),
        "api-smartcontrol": SmartboxReseller(
            name="SmartControl",
            web_url="https://app.smart-control.eu/",
            api_url="api-lhz",
            serial_id=17,
        ),
        # Tenant ids seen in published apps but deliberately NOT rows:
        # 18 = Sangha "WiMa" (fr.sangha.wifi, build 2022-12-14) and
        # 20 = Ath Italia "ATH WiFi" (it.athitalia.wifi, build 2023-01-11).
        # Both web portals are gone (wifi.sangha.fr is parked, wifi.athitalia.it
        # refuses connections) and both apps predate ws_user, so neither can
        # serve the 3.x transport. Recorded so a rediscovery maps the id
        # instead of re-deriving it.
    }

    def __init__(
        self,
        api_url: str,
        basic_auth: str | None = None,
        web_url: str | None = None,
        serial_id: int | None = None,
        name: str = "Smartbox",
    ) -> None:
        """Check if reseller is already available or try to create one."""
        self._api_url = api_url
        self._basic_auth = basic_auth
        self._web_url = web_url
        self._serial_id = serial_id
        self._name = name

    @property
    def reseller(self) -> SmartboxReseller:
        """Get the reseller."""
        reseller = self.resellers.get(self._api_url)
        if reseller is None:
            if (
                self._basic_auth is None
                or self._web_url is None
                or self._serial_id is None
            ):
                msg = f"This reseller {self._api_url} is not yet available or some arguments are missing."
                raise ResellerNotExistError(msg)
            # Note: never log basic_auth — callers may supply their own
            # credential for unknown resellers.
            _LOGGER.debug(
                "Creating a new reseller api_url (%s), name=%s, web_url %s, serial_id=%s",
                self._api_url,
                self._name,
                self._web_url,
                self._serial_id,
            )
            reseller = SmartboxReseller(
                api_url=self._api_url,
                basic_auth=self._basic_auth,
                web_url=self._web_url,
                serial_id=self._serial_id,
                name=self._name,
            )
        _LOGGER.debug(
            "Reseller api_url (%s), name=%s,  web_url %s",
            reseller.api_url,
            reseller.name,
            reseller.web_url,
        )
        return reseller

    @property
    def api_url(self) -> str:
        """Get the api sub domain url."""
        return self.reseller.api_url

    @property
    def name(self) -> str:
        """Get the name of reseller."""
        return self.reseller.name

    @property
    def web_url(self) -> str:
        """Get the public website of the reseller."""
        return self.reseller.web_url
