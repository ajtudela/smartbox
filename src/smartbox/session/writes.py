"""Domain command boundary over the session's engine and merged facts."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import contextlib

from smartbox.core.engine import SmartboxEngine
from smartbox.core.state import node_key as core_node_key
from smartbox.device import (
    AutoOverrideWrite,
    BoostPlan,
    FullBoostWrite,
    HtrModWrite,
    ModePlan,
    NodeFacts,
    NodeView,
    StorageBoostWrite,
    StorageIntent,
    conflicting_easy_runback,
    controller_for,
    plan_mode_write,
    plan_profile_write,
    plan_setpoint_write,
    product_code,
    resolve_boost_write,
    resolve_profile,
    resolve_stored_profile,
    write_for,
)
from smartbox.protocol.client import NodeRef
from smartbox.protocol.values import node_units_to_celsius

from .catalog import NodeTarget, as_node_ref

__all__ = ["SessionWrites"]


class SessionWrites:
    """Domain command boundary over the session's engine and merged facts.

    Every node-addressed method accepts either a :class:`NodeRef` or a
    ``"type/addr"`` key (:data:`NodeTarget`). Temperature parameters without a
    ``_c`` suffix are in the node's display unit (with ``units`` optional when
    the merged view already knows it); ``_c`` parameters (``bounds_c``,
    ``offset_c``) are always Celsius.
    """

    def __init__(
        self,
        engine: SmartboxEngine,
        *,
        facts_for: Callable[[str, str], NodeFacts] | None = None,
    ) -> None:
        """Wrap the engine as the adapter-facing domain write surface."""
        self._engine = engine
        self._facts_for = facts_for

    def _node_facts(self, dev_id: str, node: NodeRef) -> NodeFacts:
        """Return merged discovery/live facts when in the catalog, else live state."""
        key = core_node_key(node.node_type, node.addr)
        if self._facts_for is not None:
            with contextlib.suppress(KeyError):
                return self._facts_for(dev_id, key)
        state = self._engine.node(dev_id, key)
        if state is None:
            return NodeFacts(node.node_type, None)
        return NodeFacts(node.node_type, None).with_state(state)

    def _node_view(self, dev_id: str, node: NodeRef) -> NodeView:
        """Return read-only accessors over the node's merged discovery/live projection."""
        return NodeView.from_facts(self._node_facts(dev_id, node))

    async def _apply_mode_plan(self, dev_id: str, ref: NodeRef, plan: ModePlan) -> None:
        if isinstance(plan, HtrModWrite):
            await self._engine.set_htr_mod_status(
                dev_id,
                ref,
                on=plan.on,
                mode=plan.mode,
                selected_temp=plan.selected_temp,
            )
            return
        await self._engine.set_mode(dev_id, ref, plan.mode)

    async def set_setpoint(
        self,
        dev_id: str,
        node: NodeTarget,
        temp: float,
        units: str | None = None,
    ) -> None:
        """Write target temperature ``temp`` (in the node's display unit).

        Routes ``htr_mod`` nodes to ``set_htr_mod_status``, heaters inside a
        running programme with ``modified_auto_span`` to ``engage_modified_auto``,
        and all other nodes (including thermostats) to ``{stemp, units}``.
        """
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        status = dict(facts.status)
        resolved_units = units or NodeView.from_facts(facts).units()
        if resolved_units is not None:
            status.setdefault("units", resolved_units)
        plan = plan_setpoint_write(
            facts.node_type,
            status,
            temp,
            facts.setup,
            product_code(facts.pid),
        )
        if isinstance(plan, HtrModWrite):
            await self._engine.set_htr_mod_status(
                dev_id,
                ref,
                on=plan.on,
                mode=plan.mode,
                selected_temp=plan.selected_temp,
                comfort_temp=plan.comfort_temp,
                eco_offset=plan.eco_offset,
                units=plan.units,
            )
            return
        if isinstance(plan, AutoOverrideWrite):
            await self._engine.engage_modified_auto(dev_id, ref, temp, plan.units)
            return
        await self._engine.set_setpoint(dev_id, ref, temp, plan.units)

    async def set_mode(self, dev_id: str, node: NodeTarget, mode: str) -> None:
        """Write a neutral operating mode (``off``/``manual``/``auto``/``htr_mod``)."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        plan = plan_mode_write(
            facts.node_type, facts.status, mode, product_code(facts.pid)
        )
        await self._apply_mode_plan(dev_id, ref, plan)

    async def set_profile(self, dev_id: str, node: NodeTarget, profile: str) -> None:
        """Write an ``htr_mod`` profile selection (``comfort``/``eco``/``frost``/``off``)."""
        ref = as_node_ref(node)
        await self._apply_mode_plan(dev_id, ref, plan_profile_write(profile))

    async def set_lock(self, dev_id: str, node: NodeTarget, locked: bool | int) -> None:
        """Write child lock on the controller's endpoint (``status`` or ``/lock``)."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        shape = controller_for(facts).capabilities(facts).lock
        payload: bool | int = (
            shape.payload(on=locked) if isinstance(locked, bool) else locked
        )
        if shape.endpoint == "lock":
            await self._engine.set_lock_endpoint(dev_id, ref, int(payload))
            return
        await self._engine.set_lock(dev_id, ref, payload)

    async def set_storage_intent(
        self, dev_id: str, node: NodeTarget, intent: StorageIntent
    ) -> None:
        """Write a storage heater mode/charge intent on its controller's wire path."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        write = write_for(facts.node_type, facts.pid, facts.setup, intent)
        if write is None:
            msg = (
                f"storage intent {intent.value!r} is not supported "
                f"on {ref.node_type}/{ref.addr}"
            )
            raise ValueError(msg)
        if write.kind == "charge" and write.target_charge is not None:
            await self._engine.set_target_charge(dev_id, ref, write.target_charge)
            return
        if write.mode is not None:
            await self._engine.set_mode(dev_id, ref, write.mode)
            return
        msg = f"storage intent {intent.value!r} could not be resolved"
        raise ValueError(msg)

    async def set_target_charge(
        self, dev_id: str, node: NodeTarget, value: int
    ) -> None:
        """Write a storage heater's ``target_charge_per`` percentage."""
        await self._engine.set_target_charge(dev_id, as_node_ref(node), value)

    async def set_thermostat_prog(
        self,
        dev_id: str,
        node: NodeTarget,
        days: Mapping[str, Sequence[Mapping[str, object]]],
        units: str | None = None,
    ) -> None:
        """Write thermostat ``{m, t}`` schedule (temperatures in ``units``)."""
        ref = as_node_ref(node)
        resolved_units = units or self._node_view(dev_id, ref).units() or "C"
        await self._engine.set_thermostat_prog(dev_id, ref, days, resolved_units)

    async def set_charging_conf(
        self,
        dev_id: str,
        node: NodeTarget,
        *,
        active_days: list[int] | None = None,
        slot_1: dict[str, int] | None = None,
        slot_2: dict[str, int] | None = None,
    ) -> None:
        """Write a storage heater's charging schedule (days and charge slots)."""
        await self._engine.set_charging_conf(
            dev_id,
            as_node_ref(node),
            active_days=active_days,
            slot_1=slot_1,
            slot_2=slot_2,
        )

    async def set_storage_ui_mode(
        self, dev_id: str, node: NodeTarget, ui_mode: int
    ) -> None:
        """Write ``factory_options.ui_mode`` for a storage heater."""
        await self._engine.set_storage_ui_mode(dev_id, as_node_ref(node), ui_mode)

    async def set_boost_mode(
        self,
        dev_id: str,
        node: NodeTarget,
        *,
        active: bool,
        mode: str | None = None,
        temperature: float | None = None,
        time_minutes: int | None = None,
    ) -> None:
        """Write ``/boost_mode`` directly (``temperature`` in node units)."""
        await self._engine.set_boost_mode(
            dev_id,
            as_node_ref(node),
            active=active,
            mode=mode,
            temperature=temperature,
            time_minutes=time_minutes,
        )

    async def apply_boost_plan(
        self, dev_id: str, node: NodeTarget, plan: BoostPlan
    ) -> None:
        """Execute one planned boost or runback activation on the node's wire path."""
        if plan.mode is None:
            await self.set_boost(
                dev_id,
                node,
                on=True,
                temperature=plan.temperature,
                time_minutes=plan.minutes,
                legacy=plan.legacy,
            )
            return
        await self.set_boost_mode(
            dev_id,
            node,
            active=True,
            mode=plan.mode,
            temperature=plan.temperature,
            time_minutes=plan.minutes,
        )

    async def set_easy(self, dev_id: str, node: NodeTarget, enabled: bool) -> None:
        """Write Tevolve EASY mode, clearing conflicting RUNBACK first when enabling."""
        ref = as_node_ref(node)
        if enabled:
            other = conflicting_easy_runback("easy")
            if (
                other is not None
                and self._node_facts(dev_id, ref).status.get(other) is True
            ):
                await self._engine.set_runback(dev_id, ref, enabled=False)
        await self._engine.set_easy(dev_id, ref, enabled=enabled)

    async def set_runback(self, dev_id: str, node: NodeTarget, enabled: bool) -> None:
        """Write Tevolve RUNBACK mode, clearing conflicting EASY first when enabling."""
        ref = as_node_ref(node)
        if enabled:
            other = conflicting_easy_runback("runback")
            if (
                other is not None
                and self._node_facts(dev_id, ref).status.get(other) is True
            ):
                await self._engine.set_easy(dev_id, ref, enabled=False)
        await self._engine.set_runback(dev_id, ref, enabled=enabled)

    async def set_boost(
        self,
        dev_id: str,
        node: NodeTarget,
        on: bool,
        *,
        temperature: float | None = None,
        time_minutes: int | None = None,
        legacy: bool = False,
    ) -> None:
        """Write boost via the controller family's wire path (``temperature`` in node units)."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        write = resolve_boost_write(
            facts.node_type,
            NodeView.from_facts(facts),
            on,
            temperature=temperature,
            time_minutes=time_minutes,
            legacy=legacy,
        )
        if isinstance(write, StorageBoostWrite):
            if write.on:
                await self._engine.set_boost_legacy(
                    dev_id,
                    ref,
                    on=True,
                    temperature=write.temperature,
                    time_minutes=write.time_minutes,
                    units=write.units,
                )
            else:
                await self._engine.set_boost_legacy(dev_id, ref, on=False)
                if write.restore_mode is not None:
                    await self._engine.set_storage_mode(
                        dev_id, ref, mode=write.restore_mode
                    )
            return
        if isinstance(write, FullBoostWrite):
            await self._engine.set_boost_mode(
                dev_id,
                ref,
                active=write.active,
                mode=write.mode,
                temperature=write.temperature,
                time_minutes=write.time_minutes,
            )
            return
        if write.extra_options is not None:
            await self._engine.set_extra_options(dev_id, ref, write.extra_options)
        await self._engine.set_boost(dev_id, ref, write.on)

    async def set_prog_temps(
        self,
        dev_id: str,
        node: NodeTarget,
        *,
        ice_temp: float | None,
        eco_temp: float | None,
        comf_temp: float | None,
        units: str | None = None,
        changed: str | None = None,
        bounds_c: Mapping[str, tuple[float, float]] | None = None,
        offset_c: float | None = None,
    ) -> None:
        """Write profile temperatures in node units; resolves controller bounds when omitted."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        resolved_units = units or NodeView.from_facts(facts).units() or "C"
        if bounds_c is None or offset_c is None:
            profile = resolve_stored_profile(
                facts.node_type, facts.pid, facts.fw_version, facts.setup.raw
            )
            if bounds_c is None:
                bounds_c = profile.prog_bounds
            if offset_c is None:
                offset_c = profile.limits.profile_offset_c
        await self._engine.set_prog_temps(
            dev_id,
            ref,
            ice_temp=ice_temp,
            eco_temp=eco_temp,
            comf_temp=comf_temp,
            units=resolved_units,
            changed=changed,
            bounds_c=bounds_c,
            offset_c=offset_c,
        )

    async def set_setup_value(
        self, dev_id: str, node: NodeTarget, key: str, value: object
    ) -> None:
        """Write a single raw setup key via GET-merge-POST."""
        await self._engine.set_setup_value(dev_id, as_node_ref(node), key, value)

    async def set_prog_resolution(
        self, dev_id: str, node: NodeTarget, resolution: int
    ) -> None:
        """Write the schedule resolution enum (``0`` hourly, ``1`` half-hourly)."""
        await self._engine.set_prog_resolution(dev_id, as_node_ref(node), resolution)

    async def set_window_mode(
        self, dev_id: str, node: NodeTarget, enabled: bool
    ) -> None:
        """Write ``setup.window_mode_enabled``."""
        await self._engine.set_window_mode(dev_id, as_node_ref(node), enabled)

    async def set_true_radiant(
        self, dev_id: str, node: NodeTarget, enabled: bool
    ) -> None:
        """Write ``setup.true_radiant_enabled``."""
        await self._engine.set_true_radiant(dev_id, as_node_ref(node), enabled)

    async def set_away_offset(
        self, dev_id: str, node: NodeTarget, offset: float
    ) -> None:
        """Write ``setup.away_offset`` in the node's display unit."""
        await self._engine.set_away_offset(dev_id, as_node_ref(node), offset)

    async def set_max_stemp_limit(
        self,
        dev_id: str,
        node: NodeTarget,
        limit: float | None,
        units: str | None = None,
        *,
        bounds_c: Mapping[str, tuple[float, float]] | None = None,
        offset_c: float | None = None,
    ) -> None:
        """Write ``max_stemp_limit`` (``limit`` in ``units``; resolves Celsius ``bounds_c``/``offset_c``)."""
        ref = as_node_ref(node)
        facts = self._node_facts(dev_id, ref)
        resolved_units = units or NodeView.from_facts(facts).units() or "C"
        if bounds_c is None or offset_c is None:
            limit_c = (
                None
                if limit is None or limit <= 0
                else (
                    node_units_to_celsius(limit, "F")
                    if resolved_units == "F"
                    else limit
                )
            )
            profile = resolve_profile(
                facts.node_type,
                facts.pid,
                facts.fw_version,
                facts.setup.raw,
                max_limit_c=limit_c,
            )
            if bounds_c is None:
                bounds_c = profile.prog_bounds
            if offset_c is None:
                offset_c = profile.limits.profile_offset_c
        await self._engine.set_max_stemp_limit(
            dev_id,
            ref,
            limit,
            resolved_units,
            bounds_c=bounds_c,
            offset_c=offset_c,
        )

    async def set_priority(self, dev_id: str, node: NodeTarget, priority: str) -> None:
        """Write ``setup.priority`` (``low``/``medium``/``high``)."""
        await self._engine.set_priority(dev_id, as_node_ref(node), priority)

    async def set_control_mode(
        self, dev_id: str, node: NodeTarget, control_mode: int
    ) -> None:
        """Write ``setup.control_mode`` index."""
        await self._engine.set_control_mode(dev_id, as_node_ref(node), control_mode)

    async def set_extra_options(
        self,
        dev_id: str,
        node: NodeTarget,
        options: Mapping[str, object],
    ) -> None:
        """Merge ``options`` into ``setup.extra_options``."""
        await self._engine.set_extra_options(dev_id, as_node_ref(node), options)

    async def set_node_power_limit(
        self, dev_id: str, node: NodeTarget, value: int
    ) -> None:
        """Write a node's per-unit power limit in watts."""
        await self._engine.set_node_power_limit(dev_id, as_node_ref(node), value)

    async def set_prog(
        self, dev_id: str, node: NodeTarget, days: Mapping[str, Sequence[int]]
    ) -> None:
        """Write the weekly profile schedule (``"0".."6"`` -> 24 or 48 slot indices)."""
        await self._engine.set_prog(dev_id, as_node_ref(node), days)

    async def set_away(self, dev_id: str, away: bool) -> None:
        """Write the box-level away flag."""
        await self._engine.set_away(dev_id, away)

    async def set_power_limit(self, dev_id: str, value: int) -> None:
        """Write the box-level power limit in watts."""
        await self._engine.set_power_limit(dev_id, value)
