"""One stateless controller per node's behavioural family.

The vendor app selects a product/brand controller class once from the product
code; this module keeps one controller implementation plus the family label.
The per-product rules live in the reviewed tables and predicates in this
package (``codes``, ``profile``, ``modes``, ``settings``, ``storage``); the
vendor class hierarchy is recorded in ``hass-smartbox docs/api-contract.md``
§1.9.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from smartbox.protocol.values import parse_number_or_none

from .boost import runback_parameters
from .capabilities import (
    Check,
    NodeFacts,
    check_boost,
    check_boost_mode,
    check_storage_lock,
)
from .codes import product_code
from .control_modes import _family
from .modes import (
    boost_activation_mode,
    boost_modes_available,
    boost_params_editable,
    boost_uses_legacy_path,
    lock_kind,
)
from .profile import ControllerProfile, resolve_profile
from .settings import (
    away_offset_available,
    boost_available,
    duty_limit_available,
    duty_limit_options,
    duty_limit_value,
    extra_energy_indicator_available,
    max_temp_limit_available,
    power_level_limit_available,
    priority_available,
    resistor_indicator_available,
    true_radiant_available,
    true_radiant_indicator_available,
    ventilation_indicator_available,
    venting_indicator_available,
    window_mode_available,
)
from .storage import (
    WATER_FULLY_READY_LEVEL,
    WATER_READY_LEVEL,
    classic_accumulator,
    is_elnur_stepped_storage,
    is_elnur_storage,
    is_helki_storage,
    is_water_storage,
    ui_mode,
    ui_mode_options,
)


@dataclass(frozen=True, slots=True)
class BoostShape:
    """Whether this node has boost, why not, and which path writes it.

    The :class:`Check` keeps the structured refusal, so a consumer that shows
    a disabled control can also say why.
    """

    check: Check
    path: str | None  # "legacy" | "mode"

    @property
    def available(self) -> bool:
        """Whether the controller advertises boost at all."""
        return self.check.ok


@dataclass(frozen=True, slots=True)
class BoostOptions:
    """The status-dependent boost surface an adapter renders.

    ``capabilities`` answers from identity and setup; an entity that gates
    presets, sliders or the activation copy also needs the advertised modes
    from the live status. ``params`` is the combined slider gate, so a caller
    does not repeat the editable-or-temp-and-time rule.
    """

    path: str | None  # "legacy" | "mode"
    legacy: bool  # force the setup+status activation even at FULL
    activation_mode: str | None
    modes: tuple[str, ...]
    params_editable: bool
    params: bool
    runback_params: bool


class LockState(StrEnum):
    """The integer lock wire states."""

    OFF = "off"
    LOCAL = "local"
    REMOTE = "remote"


@dataclass(frozen=True, slots=True)
class LockShape:
    """The lock's wire shape and the endpoint that carries it."""

    kind: str  # "bool" | "int"
    endpoint: str  # "status" | "lock"

    def payload(self, *, on: bool) -> bool | int:
        """Return the value to write for a desired lock state."""
        return (1 if on else 0) if self.kind == "int" else bool(on)

    def decode(self, value: object) -> LockState | bool | None:
        """Decode a status ``locked`` value for the wire shape."""
        if self.kind == "int":
            number = parse_number_or_none(value)
            if number is None or not float(number).is_integer():
                return None
            return {
                0: LockState.OFF,
                1: LockState.LOCAL,
                2: LockState.REMOTE,
            }.get(int(number))
        return value if isinstance(value, bool) else None


@dataclass(frozen=True, slots=True)
class SettingsShape:
    """Entity-setting gates the adapter reads from identity and setup."""

    boost: bool
    window_mode: bool
    true_radiant: bool
    true_radiant_indicator: bool
    away_offset: bool
    extra_energy_indicator: bool
    venting_indicator: bool
    ventilation_indicator: bool
    power_level_limit: bool
    resistor_indicator: bool
    duty_limit: bool
    duty_limit_value: int | None
    duty_limit_options: tuple[tuple[str, int], ...]
    max_temp_limit: bool
    pir: bool
    priority: bool


@dataclass(frozen=True, slots=True)
class StorageShape:
    """Storage identity and setup facts the adapter's storage surface needs."""

    water: bool
    helki: bool
    elnur: bool
    stepped: bool
    classic_accumulator: bool
    ui_mode: int | None
    ui_modes: tuple[tuple[str, int], ...]
    ready_level: int
    full_level: int


@dataclass(frozen=True, slots=True)
class Capabilities:
    """One node's reviewed capability surface.

    Every gate answers in the same currency: a :class:`Check`, whose ``ok``
    property is true when allowed and which carries the ``Reason`` and detail
    when refused. A summary is a boolean read of it (``boost.available``).
    """

    boost: BoostShape
    lock: LockShape
    profile: ControllerProfile
    settings: SettingsShape
    storage: StorageShape


@dataclass(frozen=True, slots=True)
class Controller:
    """One node's behavioural family and the shared reviewed rules."""

    family: str

    def boost_options(
        self,
        facts: NodeFacts,
        status: Mapping[str, object] | None = None,
    ) -> BoostOptions:
        """Resolve the status-dependent boost surface for an entity."""
        setup: Mapping[str, object] = facts.setup or {}
        pid = facts.pid
        effective = facts.status if status is None else status
        modes = boost_modes_available(effective)
        legacy = boost_uses_legacy_path(pid, setup)
        path: str | None = None
        if check_boost(facts).ok:
            path = "mode" if check_boost_mode(facts).ok else "legacy"
        activation_mode = boost_activation_mode(pid, setup, effective)
        params_editable = boost_params_editable(facts.node_type, pid, setup)
        runback_params = runback_parameters(facts, effective)
        return BoostOptions(
            path=path,
            legacy=legacy,
            activation_mode=activation_mode,
            modes=modes,
            params_editable=params_editable,
            params=params_editable or activation_mode == "temp_and_time",
            runback_params=runback_params,
        )

    def capabilities(self, facts: NodeFacts) -> Capabilities:
        """Resolve the node's capabilities from its identity and setup."""
        boost = check_boost(facts)
        path: str | None = None
        if boost.ok:
            path = "mode" if check_boost_mode(facts).ok else "legacy"
        return Capabilities(
            boost=BoostShape(check=boost, path=path),
            lock=LockShape(
                kind=lock_kind(
                    facts.node_type, facts.pid, facts.fw_version, facts.setup
                ),
                endpoint="lock" if check_storage_lock(facts).ok else "status",
            ),
            profile=resolve_profile(
                facts.node_type, facts.pid, facts.fw_version, facts.setup
            ),
            settings=SettingsShape(
                boost=boost_available(
                    facts.setup,
                    node_type=facts.node_type,
                    pid=facts.pid,
                    fw_version=facts.fw_version,
                    brand_name=facts.brand_name,
                ),
                window_mode=window_mode_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                true_radiant=true_radiant_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                true_radiant_indicator=true_radiant_indicator_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                away_offset=away_offset_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                extra_energy_indicator=extra_energy_indicator_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                venting_indicator=venting_indicator_available(
                    facts.node_type, facts.pid
                ),
                ventilation_indicator=ventilation_indicator_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                power_level_limit=power_level_limit_available(
                    facts.node_type, facts.pid
                ),
                resistor_indicator=resistor_indicator_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                duty_limit=duty_limit_available(facts.pid, facts.setup),
                duty_limit_value=duty_limit_value(facts.setup),
                duty_limit_options=duty_limit_options(facts.setup, facts.pid),
                max_temp_limit=max_temp_limit_available(
                    facts.node_type, facts.pid, facts.setup
                ),
                pir=facts.setup.pir_enabled,
                priority=priority_available(
                    facts.setup,
                    box_power_limit_available=facts.box_power_limit_available,
                ),
            ),
            storage=StorageShape(
                water=is_water_storage(facts.pid),
                helki=is_helki_storage(facts.pid),
                elnur=is_elnur_storage(facts.pid),
                stepped=is_elnur_stepped_storage(facts.pid),
                classic_accumulator=classic_accumulator(facts.pid, facts.setup),
                ui_mode=ui_mode(facts.setup),
                ui_modes=ui_mode_options(facts.pid),
                ready_level=WATER_READY_LEVEL,
                full_level=WATER_FULLY_READY_LEVEL,
            ),
        )


def controller_for(facts: NodeFacts) -> Controller:
    """Return the controller for this node's behavioural family."""
    family = _family(product_code(facts.pid), facts.node_type)
    return Controller(family or "unknown")
