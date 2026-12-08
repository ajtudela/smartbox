# Changelog

## Unreleased

### Fixes

* `device.modes.lock_kind` now follows the Helki heater quick-lock `setLock`
  path as well as the settings row: those nodes use the integer enum from
  firmware 1.7, and keep the `factory_options.super_lock_available` branch for
  the settings payload. This fixes the ignored boolean lock writes on HJM
  `0132` firmware 1.8 units, which serve `locked: 0` and accept only `0`/`1`/`2`.

## 3.3.0rc3

### Compatibility notes

* The `smartbox.device` facade no longer re-exports the concrete controller
  strategies, the gates the aggregate supersedes (`check_boost`,
  `check_htr_mod_status`, `check_legacy_boost`, `check_storage_mode`,
  `check_target_charge`, `check_thermostat_prog`) or
  `control_mode_available`. They stay in their modules for first-party code.
  The facade gains `SettingsShape`, `StorageShape` and `HtrModPolicy`.
* The `smartbox.protocol` facade drops `VALID_MODES`, `build_ws_url`,
  `format_setpoint`, `jwt_account_matches` and `jwt_user_id`, and gains
  `node_path`, `parse_number_or_none`, `normalize_prog`,
  `celsius_to_node_units` and `node_units_to_celsius` — the helpers the
  consumers actually use.
* Module `__all__` declarations now list only the names the curated facades or
  the consumers use. These module-level names were renamed private and direct
  imports of the old names must be updated:
  `protocol.reseller.SMARTBOX_GENERIC_BASIC_AUTH` →
  `_SMARTBOX_GENERIC_BASIC_AUTH`, `protocol.paths.encode_segment` →
  `_encode_segment`, `protocol.ws_user.classify_ws_status` →
  `_classify_ws_status`, `protocol.values.validate_units` → `_validate_units`,
  `protocol.writes.PostedWrite`/`SlotReader`/`WriteSlot` → underscored
  equivalents, `core.state.NodeField`/`DeviceField`/`NODE_SLOTS` → underscored,
  `core.engine.ChangeHandler` → `_ChangeHandler`,
  `core.merging.coerce_power_limit` → `_coerce_power_limit`,
  `device.profile.PROFILES_WITH_OFF`/`HAVERLAND_CODES`/
  `HAVERLAND_HTR_MOD_CODES`/`TEVOLVE_RELAY_CODES`/`THERMOSTAT_CODES` → their
  underscored equivalents, `device.profile.is_htr_mod_code` →
  `_is_htr_mod_code`, `device.settings.node_power_limit_available` →
  `_node_power_limit_available`, and `device.settings.DUTY_LIMIT_OFF` →
  `_DUTY_LIMIT_OFF`.
* `SmartboxSession` keeps one spelling for its live reads and replay seam:
  `node`, `device` and `ingest_event`. The alias methods (`node_state`,
  `device_state`, `handle_event`) and the redundant `capabilities`/
  `boost_options` projections are removed; consumers resolve those from
  `facts`. `discovery_facts` is removed (use `catalog.facts`), and the
  `supervise`/`stop` low-level seams are gone (construct the session with its
  transport and call `resume`/`close`). `DeviceCatalog` drops the unused
  `with_home`/`without_home` mutators, `nodes_for` and
  `NodeEntry.display_name`.
* `smartbox.device.controller` is one concrete, stateless `Controller` carrying
  the behavioural family label; the empty family subclasses are gone, and the
  pure `boost_plan`/`runback_plan` forwarders move to the module planners
  `plan_boost`/`plan_runback`.
  `Capabilities.limits` is removed in favour of `Capabilities.profile.limits`;
  the aggregate also drops the unread `family`, `easy` and `runback` fields
  (`check_easy`/`check_runback` stay public). `Capabilities.boost` now reports
  every boost path (including storage) and its `path`; the status-flag gate is
  `check_status_boost`. `Capabilities.profile.temperature_surface` carries the
  classic-accumulator/NO_PROBES rule. `DeviceCatalog` no longer
  models homes (`HomeEntry` and the home diff fields are gone) and
  `CatalogDiff` reports only device/node additions and removals. `connect`
  drops its unused client/transport factory options and opens no separate
  websocket probe: the supervised transport's first handshake is the
  capability check. `DeviceCatalog.facts` now takes only the optional live
  `NodeState`; its unused keyword overrides are gone. `SmartboxSession.create`,
  `replace_catalog`, `create_client` and the `catalog_from_snapshot` helper
  are removed; `connect` builds the client and transport and is the single
  session entry point. The
  `check_storage_ui_mode_available` alias is removed in favour of
  `check_storage_ui_mode`. `SessionWrites` is now the domain command boundary:
  it drops the wire-level `set_boost_legacy`/`set_storage_mode`/
  `engage_modified_auto`/`set_htr_mod_status`/`set_lock_endpoint` mirrors
  (the engine keeps all five), adds `set_profile`, `set_storage_intent`, and
  `apply_boost_plan`, and orchestrates setpoint/mode/lock/boost/EASY-RUNBACK/
  max-limit/programme writes from the session's merged `NodeFacts`.
  `SmartboxEngine.set_boost` is now the status-flag wire primitive
  `(dev_id, node, on)` and no longer accepts `temperature`, `time_minutes`, or
  `legacy` keyword arguments (direct engine callers pass only `on` or route
  through `SessionWrites.set_boost` / `smartbox.device.resolve_boost_write`).
  All node-addressed session reads (`DeviceCatalog.node`/`without_node`/`facts`,
  `SmartboxSession.node`/`facts`/`view`/`node_power`/`node_samples`) and all
  `SessionWrites` node methods now accept `NodeTarget` (`NodeRef | str`).
  `SmartboxSession.subscribe` returns an unsubscribe callable and `close`
  clears subscribers. `CatalogChanged.complete` marks an incomplete catalog;
  removals from an incomplete read are not evidence. `refresh_catalog` is
  serialized and keeps engine-held entries when a REST snapshot lags.
  `replay_membership_nodes` is add-only: it unions the REST list with the
  engine's current keys.

### Added

* `smartbox.session`: the high-level composition API both adapters use.
  `DeviceCatalog` owns devices and nodes with their discovery snapshots
  and exposes `catalog.facts(dev_id, node_key, state)` as the single
  discovery/live precedence projection. `SmartboxSession` composes the catalog
  with the engine, owns the client/transport lifecycle, exposes `facts` and
  `view` (the merged `NodeView` accessor),
  the named `session.writes` facade,
  `connect`/`resume`/`refresh_catalog`/`read_membership`,
  one subscription stream carrying engine changes and `CatalogChanged` diffs,
  and `close`. Optional `on_raw_frame` and `on_exchange` observers expose the
  literal WS text and each REST request/response for debuggers without changing
  the engine path (`Exchange`). `replay_membership_nodes` replays a confirmed REST node list
  without making the adapter construct protocol events. `discover_catalog`,
  `discover_membership` move the neutral REST reads into the library. The engine, client and transport stay implementation details of
  the session; they remain public for non-adapter consumers.
* `DeviceCatalog.diff(other)` and the `with_*`/`without_*` helpers describe
  membership changes without mutating a snapshot. `facts_for(...)` composes
  facts for setup-only gates without constructing `NodeFacts` in an adapter.

* CLI debugging additions: `set-setup-key` writes one arbitrary setup key,
  `set-prog-resolution` covers the programme-resolution pair, `node-caps`
  prints the capability surface with refused gates, `node-power --probe`
  performs the unverified non-PMO `/power` read for E33 while keeping the
  default pmo-only gate, `listen --raw`/`--jsonl`
  captures literal frames, and `doctor --check-ws` gives an explicit socket
  verdict.

* `smartbox.device.setpoint.plan_setpoint_write` and `plan_mode_write` resolve
  a requested temperature or mode into the intent both adapters dispatch:
  `SetpointWrite`, `AutoOverrideWrite` (modified_auto), `HtrModWrite` or
  `ModeWrite`. The htr_mod profile arithmetic and the modified_auto gate move
  into the library, so the HA integration and the debugger share one policy.
  `plan_profile_write`, `is_node_off` and `profile_from_wire`/`wire_profile`
  cover the preset/off vocabulary.
* Device readings and projections now have one library home:
  `power_reading`, `charge_level`, `thermostat_temperature_at`/
  `next_thermostat_change`, `charging_slot`/`charging_days`/`ChargingSlot`,
  `runback_max_minutes`/`runback_parameters`, `thermostat_shape`/
  `ThermostatShape`, `NodeView.prog_resolution`, `NODE_ENERGY_TYPES`/
  `supports_duty_cycle`, `conflicting_easy_runback`, `POWER_LIMIT_MAX`,
  `AWAY_OFFSET_BOUNDS_C`/`_F` and `BOOST_TIME_MAX`. The protocol gains
  `sample_counter`.
* `NodeFacts.with_state(state)` is the single discovery/live precedence rule;
  `DeviceCatalog.facts`, the boost planners and the adapter's runtime facts
  call it instead of re-merging slots.

* `Capabilities` carries the structured `Check` for boost, so one call both
  gates the control and explains a refusal; `BoostShape.available` remains a
  boolean read. The per-value checks (`check_boost_mode(mode)`, …) and the
  EASY/RUNBACK checks stay public for gates the aggregate cannot express.
* `smartbox.device.controller`: the capability aggregate both adapters share.
  `controller_for(facts)` returns the stateless controller for a node's
  behavioural family, selected by the same product-code factory rule as the
  vendor app, and `Controller.capabilities(facts)` answers the boost path, the
  lock shape and endpoint, the resolved profile and limits, and the
  setting/storage gates in one call. The rules stay in the
  reviewed tables and predicates; behaviour is pinned by
  `tests/fixtures/device_controller_corpus.jsonl` (424 rows captured from the
  pre-extraction functions).
* `Controller.boost_options(facts, status)` and `BoostOptions`: the
  status-dependent boost surface an adapter renders — activation mode, the
  advertised modes, the combined slider gate, the runback-parameter gate and
  the legacy flag. It replaces the integration's former status-dependent boost
  wrapper; `Capabilities` stays identity/setup-only.
* `Capabilities.settings` and `Capabilities.storage`: the entity-setting and
  storage facts an adapter reads at platform setup (window/true-radiant/away,
  indicators, duty-limit choices, priority, PIR; water/Helki/Elnur/stepped
  kinds, UI mode and choices, readiness levels). `NodeFacts` carries the
  optional `brand_name`, `box_power_limit_available` and discovery `status`
  the gates and planners need, plus `is_htr_mod`, `is_htr_mod_controller` and
  `htr_mod_policy` properties.
  `ControllerProfile.profile_bounds(profile)` resolves the per-profile range,
  including the htr_mod case, and `SetupView` exposes `has_no_probes` and
  `pir_enabled`.
* `smartbox.device.setpoint`: `target_temperature` (boost owns the target
  before the mode is read, htr_mod reports the device's profile before the
  programme slot, storage reports none while off), the htr_mod setpoint policy
  — `htr_mod_setpoint_limits` in the node's unit on the integer Fahrenheit
  grid, `snap_to_grid` and `eco_split`. The clock for
  the programme fallback is an argument; a missing status key raises `KeyError`
  naming the key, so a consumer keeps its own report link.
* `smartbox.device.schedule`: the wire's time rules, moved from the
  integration's `mapping.py` — `current_prog_profile` and `next_prog_change`
  (Sunday-first day keys, slot length from the day array), `rtc_time_to_datetime`
  (zero-indexed month, caller's timezone) and `boost_end_datetime` (home-local
  minute of day, next occurrence). Malformed values read as None; the clock and
  timezone are arguments, so the library never assumes a home timezone.
* `smartbox.device.boost`: `plan_boost(facts, prefs=None)` and
  `plan_runback(facts, prefs=None)` resolve the vendor's activation frame —
  style, temperature in the node's display unit, duration, legacy flag — from
  the merged `NodeFacts` (callers merge live state with `facts.with_state` or
  `session.facts`) and the user's `BoostPreferences` (always Celsius). A
  refusal raises `BoostPlanError` with stable `kind` and `reason` parts, so a
  consumer maps `f"{kind}_{reason}"` to its own message and passes `detail` as
  the placeholders. A node that is not in the engine store plans from the
  discovery status and setup carried by `NodeFacts`. The slider rules
  (`BOOST_TIME_MIN/STEP`, `RUNBACK_TIME_DEFAULT/STEP/MAX`) travel with the
  planner; both are module functions (`plan_boost`, `plan_runback`).
* `smartbox.session.writes`: `SessionWrites` now lives in its own module (still
  re-exported from `smartbox.session`).
* `smartbox.device.view.NodeView`: read-only accessors over one node's live
  state — units, boolean and float setup keys, the max-stemp ceiling in the
  node's unit and in Celsius, the node power limit, `extra_options` with its
  version-2 Celsius rule, and the boost/runback parameters and limits. The
  vendor defaults (`DEFAULT_BOOST_TEMP`, `DEFAULT_BOOST_TIME`) travel with it,
  and `core.merging.EXTRA_OPTIONS_CELSIUS_VERSION` is now public so the engine
  and the view share one constant.
* `smartbox.protocol.parse_path`: reads one wire path in its REST
  (`devs/<dev>/<type>/<addr>/<leaf>`) or socket (`/<type>/<addr>/<leaf>`)
  spelling into a `ParsedPath` — device, node type and address, the addressed
  leaf (`slot`) and a box-level `managed` path. A viewer groups frames by node
  with the same patterns the client builds them from.

- Elnur E2 storage health fields: `controller_health_fields()` now reports
  `error_code` and `pcb_temp` for `acm` codes `20`/`25`, and the new
  `temperature_offset_available()` / `heating_indicator_available()` gates
  back the adapter's disabled diagnostics. Two live Elnur `20` units supply
  the fields; codes `14`/`2A` stay withheld until a live sample confirms them.

### Dependencies

* Lock refresh (2026-12-07, `uv.lock`; pytest 1536 passed, ruff and mypy
  clean): `filelock` 4.2.10→4.3.3 (includes dependabot #84), `idna`
  3.20→3.21, `ruff` 0.17.5→0.17.6, `tox` 4.67.13→4.67.21, `virtualenv`
  21.15.6→21.16.0, `coverage` 7.17.3→7.18.0, and the transitive
  `cachetools`, `librt`, `packaging`, `platformdirs`, `pyproject-api` and
  `python-discovery` patches. The runtime bounds (`aiohttp>=3,<4`) are
  unchanged.

## 3.3.0rc2

### Compatibility notes

* `diagnostic_fields()` is renamed to `controller_health_fields()` and no
  longer returns `true_radiant_active`. The field is a base heater status
  indicator, not controller-health telemetry; consumers use
  `settings.true_radiant_indicator_available()`. The change is RC-only.

### Added

* `smartbox.device.storage.StorageActivity` and `storage_activity()`: the
  controller-specific active indicator for storage heaters. Elnur `14`/`20`
  use the base `active || heating`; the Elnur fan uses `FAN`
  (`venting && !heating`) and `ACTIVE` (`venting && heating`), with no
  indicator for a resistor without venting; Helki `1C`/`2E` and an unknown
  `acm` use `charging`; water `2A` uses `charging && charge_level != 50`.
* `ProductCode.fan` marks the Elnur E2 storage fan (`25`);
  `ProductCode.power_level_limit` marks the E2 controllers that list the
  read-only setting (`20`/`25`). `SetupView.elnur_model` exposes the
  E2/ECOMBI/PRO/ARC model enum.
* `settings.extra_energy_indicator_available()`,
  `settings.venting_indicator_available()`,
  `settings.ventilation_indicator_available()` (Helki storage fan/fanless) and
  `settings.power_level_limit_available()`: decoded status-indicator and
  read-only-setting gates.
* `settings.true_radiant_indicator_available()`: the base heater status
  indicator applies to every heater surface. The app includes it whenever
  `status.true_radiant_active` is present; the predicate uses
  `factory_options.true_radiant_available` as a static entity-presence proxy.
  The fan controller's `E2_USAGE` is unconditional, so
  `extra_energy_indicator_available()` skips the `model != PRO` gate on fan
  products.

## 3.3.0rc1

### Compatibility notes (3.3.0)

* This is a minor release: the documented public APIs are additive, and the
  `smartbox.device` package is new. The package facade in
  `smartbox/device/__init__.py` is the compatibility surface; predicates and
  wire tables remain module-level implementation details.
* `SlotReader` gained a `version()` member. Core supplies the reader, so this
  is not an external extension point; a custom `SlotReader` implementation
  must add the method.
* Setup POSTs now omit `extra_options` for the app's legacy ElectricHeater
  PID list. Callers that compare request bodies will see the omission.
* CLI behaviour changed: write output is an object with `path`/`body`/
  `dry_run`, reads accept `-d`/`-n` and a global `--json`, `node-power` is
  pmo-only, and control-mode labels/indices are distinct.
* `resolve_profile()` takes an explicit `max_limit_c` override; use
  `resolve_stored_profile()` for the stored setup ceiling. Both APIs are new
  in this release.
* The new heater diagnostic entities are disabled by default. Upgraders from a
  pre-release build may see stale orphaned diagnostic registry entries; delete
  them from the HA entity registry if they were enabled during testing.

### Added

* `smartbox.device.profile.diagnostic_fields()`: decoded status-field
  availability for the common htr/htr_mod telemetry, TRIAC act-duty and
  power-PCB temperatures, and the WiFi heater power-failure flag.
* `WriteApi.set_prog_resolution()` and `SmartboxEngine.set_prog_resolution()`:
  write the vendor app's `prog_resol`/`prog_resolution` setup pair for the
  hourly/half-hourly schedule editor.
* `smartbox.device.codes`: one reviewed product-code table (51 rows with
  family, actuation, limits family, surface, label and capability flags).
  `profile` and `control_modes` derive their code sets and maps from it. The
  shared fixture records those columns plus the control-mode wire/UI arrays,
  labels and storage UI-mode options; the device tests assert production
  ⊆ fixture and catalogue equality.
* `smartbox profile --pid` accepts either a 2-character product code or a
  full `version.pid` (the code is `pid[2:4]`) and rejects an unknown code.
  The command applies the setup's stored `max_stemp_limit`; `--max-limit-c`
  overrides it (`0` prints the unclamped catalogue).
* `resolve_stored_profile()` applies the setup's stored `max_stemp_limit`
  (Celsius, `<= 0` disabled); `resolve_profile()` takes an explicit
  `max_limit_c` override and keeps the controller catalogue when it is absent.
* `accepts_extra_options(pid)` exposes the reviewed setup-shape flag to entity
  gates; `ProductCode.thm_heater`, `fixed_time_boost`, `water` and
  `stepped_charge` derive the THM heater-surface, fixed-time-boost,
  water-storage and stepped-charge sets from the table.
* The CLI now covers every named write: EASY/RUNBACK, storage mode/target
  charge/`/lock`/charging schedule/UI mode, legacy and FULL boost, thermostat
  programme, programme temperatures and max-stemp. It also adds `node-profile`, `diagnose`,
  `node-version`, `node-power`, `rtc`, `discovery`, `dev-data`, `codes`,
  `doctor`/`config` and `version`; `-d`/`-n` filters and a global
  `--json`; `--dry-run`/`--yes`; ISO/CSV samples; `@file` JSON arguments; and
  `listen` node/path filters. Storage, htr_mod and max-stemp commands check the
  live product code first and refuse a node that does not support the write.
* `smartbox.device.capabilities`: neutral operation-eligibility checks
  (`check_storage_ui_mode`, `check_target_charge`, `check_charging_schedule`,
  `check_legacy_boost`, `check_htr_mod_status`, `check_max_stemp_limit`,
  `check_control_mode`, `check_easy`, `check_runback`, `check_boost`,
  `check_boost_mode`, `check_node_power_limit`, `check_prog_temps`,
  `check_thermostat_prog`, the storage mode/lock pair) over `NodeFacts`, with
  stable `Reason` codes and structured detail. The CLI uses these checks; the
  HA adapter shares the storage UI-mode pair.
* E2 storage (20/25) no longer offers AUTO when extra energy is enabled
  outside CONFORT, matching the app's `getAvailableUIHeatingModes`; the
  `ProductCode.extra_energy` flag keeps the rule scoped to those rows.
* `node-power` now requires `-d`/`-n` and refuses non-`pmo` nodes locally,
  pointing heaters at `status.power` and the box limit at
  `device-power-limit`, instead of surfacing the endpoint's 404.
* `control-modes` shows the current vendor label and every accepted wire
  index, and `set-control-mode` writes one by exact label or index; both use
  the reviewed product catalogue. `set-control-mode` and
  `set-htr-mod-status` are the canonical paths; the generic `set-setup` no
  longer carries `--control-mode` and `set-status` no longer carries the
  htr_mod fields.
* `ControllerLimits.setpoint_step_c` records the controller's Celsius setpoint
  grid; `settings.pir_enabled` owns the PIR setup gate.
* `SetupView` keeps the setup mapping conventions in one typed read-only
  view; `NodeFacts` normalizes its setup automatically.
* `OperationRefusedError`/`require()` give consumers a structured refusal
  carrying the `Check` instead of flattening it to text.
* The CLI is now the `smartbox.cli` package (`common`, `read`, `write`,
  `diagnostics`) instead of one 2k-line module; `python -m smartbox.cli` and
  the `smartbox` entry point are unchanged.
* The `smartbox.device` facade is curated: product rows, profile resolution,
  storage intents/modes and the operation checks are public; family sets,
  predicates and setting gates stay in their modules.
* `VALID_MODES` is public from `smartbox.protocol.writes`/`smartbox.protocol`.
* `WATER_STORAGE_CODE`, `ELNUR_STEPPED_STORAGE_CODE` and
  `is_elnur_stepped_storage()` move the adapter's storage-code literals into
  the neutral module.
* `smartbox.device.profile`: neutral controller limits, programme catalogues,
  bounds helpers, family code sets/predicates and `resolve_profile()`, with no
  Home Assistant dependency. The adapter imports the moved facts directly. A
  golden fixture test pins all 51 product codes.
* `smartbox.device.control_modes`: the decoded per-product control-mode
  catalogue (family/actuation maps, UI and wire arrays, Celsius/Fahrenheit
  labels, availability gates). The integration imports it directly.
* `smartbox.device.modes`: neutral lock kind (setup-aware `super_lock_available`
  and the fw-1.7 Haverland gate), EASY/RUNBACK support and the boost activation
  policy (kind, fixed-time override, FULL mode list, parameter editability).
* `smartbox.device.storage`: neutral `StorageIntent`/`StorageWrite` storage
  semantics (Helki/Elnur modes, classic target-charge writes, water extra-energy
  filtering, UI-mode options, boost/lock endpoints). The integration maps the
  intents to Home Assistant `HVACMode`.
* `ControllerProfile.programme_kind` distinguishes heater profiles (`profiles`),
  htr_mod, thermostat thresholds, water-storage ON/OFF_AUTO and power monitors;
  non-heater kinds report no programme bounds.
* `profile_bounds`/`prog_bounds_c` accept an optional `max_limit_c` and shift
  the programme ceilings the way the vendor app's `max_stemp_limit` does.
* `smartbox profile`: an offline CLI command resolving a controller profile
  from `--node-type`, `--pid`, `--fw-version` and a `--setup` JSON object. It
  is the second consumer of the neutral profile module.
* `smartbox.device.settings`: neutral entity-setting gates (window mode, true
  radiant, away offset, max-temperature limit, node power limit, duty presets,
  priority, programme temperatures and boost availability), taking identity
  facts instead of a Home Assistant node object.
* `WriteApi.set_lock()` and `SmartboxEngine.set_lock()` accept the wire enum
  `0`/`1`/`2` as well as `bool`; integer-lock controllers distinguish
  unblocked, locally blocked and remotely blocked.
* `SmartboxEngine.set_prog_temps()` and `set_max_stemp_limit()` accept optional
  `bounds_c`/`offset_c` keyword arguments, and `sanitize_prog_temps()` passes
  them through, so the integration can apply the controller's decoded
  per-profile bounds while `max_stemp_limit` still clamps the top.
* `WriteApi` omits `extra_options` from setup POSTs for the app's legacy
  ElectricHeater PID list (via the new `SlotReader.version` hook), matching
  `shouldOmitSetupExtraOptions`.
* Storage and thermostat write operations: `set_boost_legacy` (`/boost`),
  `set_target_charge`, `set_storage_mode` (`/mode`), `set_lock_endpoint`
  (`/lock`), `set_charging_conf`, `set_storage_ui_mode`, and
  `set_thermostat_prog` with the full seven-day `{m, t}` shape.
* `set_easy`/`set_runback` status flags and the generic `set_setup_value`
  engine wrapper used by the adapter.
* The CLI's `devices` output and device helpers flatten `invited_to` as well
  as `devs`. An invited home returns an empty `devs` list with its heater under
  `invited_to`; `devices`, `nodes`, `status`, `setup`, `prog`,
  connected/power-limit and device lookup now work there.

### Changed

* `resolve_profile()` treats `max_limit_c` as an explicit override
  (`None` keeps the controller catalogue). Callers that want the stored setup
  ceiling use `resolve_stored_profile()`; the previous private sentinel default
  is gone.
* The shared product-code fixture is schema 2: each row carries every
  `ProductCode` field (`family`, `actuation`, `limits_family`, `surface`,
  `label`, `supports_extra_options`, `lhz_duty`, `thm_heater`,
  `fixed_time_boost`, `water`, `stepped_charge`) plus the control-mode
  catalogue and stored profile facts.

### Fixed

* `resolve_stored_profile()` treats a non-positive `setup.max_stemp_limit`
  (the app's `"0.0"` disabled sentinel) as unset, so the programme ranges keep
  the controller catalogue instead of inverting.
* An `acm` node whose product code is `00`, `03` or `22` keeps the
  HelkiStorage limits and relay control-mode catalogue; the table-derived
  family map no longer routes those codes to the heater catalogue.
* An unlisted `thm` node uses the thermostat 7-35 limits, matching the
  factory's `ThermostatController` default, and the exact `0A01` full-PID
  match hides the max-stemp setting. `parse_max_stemp_limit()` is the single
  sentinel/parse rule shared by the profile resolver, the core merge and the
  adapter.
* `SmartboxEngine.set_boost()` accepts `legacy=True` to force the setup+status
  activation path even when `boost_config` is FULL, for controllers whose app
  override bypasses `/boost_mode` (Tevolve triac). Legacy activation writes
  `boost_temp`/`boost_time` whenever parameters are supplied, not only for
  config 2.
* The legacy `extra_options` omission set now matches the app exactly:
  `01/02/07/08/0D/10/11/13/16/18/1B/1E/1F`. The Elnur `0B`/`0C` products keep
  the object, and `11`/`1B` are omitted.
* Legacy boost setup writes format `boost_temp` to one decimal, matching the
  app's `.toFixed(1)`.
* `thermostat_prog_days()` accepts integral numeric-string/float minutes and
  normalizes them to the int wire shape.
* The optimistic setup merge keeps the stored `extra_options` when a setup
  POST omits it (the legacy product-code rule), so an unrelated setup write
  no longer blanks boost parameters, duty settings or runback defaults until
  the next setup frame.
* A legacy boost (`boost_config` 2) on a Fahrenheit node with
  `extra_options.version >= 2` now writes `boost_temp` back in Celsius, as the
  app does, instead of storing the Fahrenheit value in a Celsius field.
* Storage boost deactivation posts the app's bare `{"mode": …}` body to
  `/mode`, without the extra `units` key the temperature write carries.

## 3.2.1 (2026-11-21)

### Added

* `SmartboxEngine.set_control_mode()` and `WriteApi.set_control_mode()` write
  the product-specific `control_mode` setup index (GET-merge-POST). The index
  is the position in the product controller's wire-order mode array; the
  caller maps the vendor-app label to it. The integration's Control Mode select
  depends on the engine method, so it ships in the 3.2.1 release.
* The reseller table lists Ducasa (Ducaheat). The
  `https://ducaheat.termoweb.net/` portal serves the same Tevolve build
  (decoded 2026-11-21): serial 15, the Tevolve client credential,
  `users-api.helki.com` and `ws_user`. The row resolves to the `api-tevolve`
  tenant, so the brand appears in the picker and adds no new wire surface.
  A live login remains unverified.

### Fixed

* Write confirmation compares two numeric strings as numbers.
  `same_wire_value` documented that rule but only took its numeric path when
  one side was an `int`/`float`, so an echo that dropped the decimal never
  matched. The server reformats the numbers it stores: an htr_mod setpoint
  posts on the app's one-decimal grid and reads back whole (`"20.0"` written,
  `"20"` stored), so a confirming echo was never recognized as a match; every
  setpoint write ran the window out, logged `accepted but not applied`, and
  re-read the slot even though the heater had applied it. The same comparison
  builds a write's changed-key set, so a value-equal setpoint no longer arms a
  confirmation that can only end in a pointless verification GET (hass-smartbox
  docs/api-contract.md §5.2, §5.3).

## 3.2.0 (2026-11-18)

### Added

* `WriteHost.get_node_status()` joins the public host protocol: the engine
  reads a node's status once to verify a write whose confirmation window
  elapsed without a frame. Custom write hosts must provide it;
  `SmartboxClient` and the test fake do.

### Fixed

* A write-confirmation timeout no longer marks the node Unavailable. The
  engine issues one GET of the written slot: a lost-marked response marks the
  node Unavailable, data is merged back into the store, and an API failure is
  treated as no evidence. Availability stays with lost/ok frames and the feed.
  Lost frames received while a write is pending now arm the normal lost
  window instead of being suppressed by the pending write. The trade-off is
  deliberate: a silently dropped write no longer turns the node Unavailable;
  that waits for lost evidence or feed loss (hass-smartbox
  docs/api-contract.md §5.4, §5.6, §6.3).

* Elapsed deadlines are handled without losing the batch: lost flips are
  applied before the timer task yields, so a frame arriving afterwards is
  newer and wins, and each write verification runs in its own task, so a slow
  GET neither delays another node's lost flip nor the other deadlines taken
  with it. The verification response is accepted at face value and merged
  like any update, with one ordering check: a frame that changed the node
  while the read was in flight is newer, so the read is dropped. Nothing else
  tries to reconcile concurrent changes.

* The htr_mod setpoint body now matches the current app (2.54.2): `units`
  formats `comfort_temp` but is not posted. A body carrying `units` was
  accepted (201) and ignored on 2026-11-17, so the setpoint write could look
  like a timeout; the app-derived no-`units` body still awaits live
  confirmation (hass-smartbox docs/api-contract.md §7 item 7). A units-only
  call now raises `ValueError`, since `units` is not a body key.

## 3.1.0 (2026-11-17)

### Added

* `TokenBundle.to_record()` / `from_record()` give persistence layers one
  codec for the granted pair, and `TokenManager` / `SmartboxClient` accept
  `initial_tokens` to start from a bundle granted by an earlier process. A
  seeded bundle whose access-token claims name a different `email`/`serialId`
  than the configured account is ignored (opaque tokens pass). The new
  `on_grant` callback receives every newly granted bundle after a password,
  refresh or reauth grant. The callback runs after the acquisition deadline,
  under the token lock, and is bounded by `_PERSIST_TIMEOUT`; its failures are
  logged, never propagated, so a caller that keeps tokens across restarts no
  longer needs a password grant per process.
* `TokenBundle` validates its fields: empty tokens or a naive `expires_at`
  raise `ValueError` (the record codec surfaces the same error).
* `smartbox.token_cache.FileTokenCache` (with `account_stamp` and
  `default_cache_path`) gives the CLI and local tools a per-account JSON cache
  for the token bundle, written `0600` and atomically. The account stamp
  includes the effective API host, so a host override cannot reuse tokens
  from another endpoint. The CLI enables it by default
  (`--token-cache/--no-token-cache`, `--token-cache-path`,
  `--forget-tokens`), so repeated invocations continue one vendor session.
  `smartbox sessions` lists the account's active sessions through
  `SmartboxClient.get_sessions()` (read-only; masked `sid`, `--json` for the
  raw payload).
* The reseller table gains Perry (`api-perry`, serial 6), decoded from the
  published mobile bundle (`it.perryhome.te`, build 2025-07-10) and its web
  app (`te.perryhome.it`, 2.52.1). It uses the generic credential and the
  shared host; a live login is not yet exercised. Tenant ids 18 (Sangha
  "WiMa") and 20 (Ath Italia "ATH WiFi") are recorded in a table comment
  only: their 2022/2023 apps predate `ws_user` and both web portals are gone,
  so they are intentionally not selectable.

### Fixed

* The engine's node membership now covers installed nodes only: snapshot
  ingestion and `/mgr/nodes` reconciliation skip entries with
  `installed: false`. Empty slots are not nodes and the engine does not read
  them; keeping them out of the store also makes a later `installed: true` a
  real `NodeAdded` instead of a slot update on a shell. The rule is exposed as
  `smartbox.core.merging.is_empty_slot`.

## 3.0.2 (2026-11-15)

### Fixed

* Elnur uses `api-elnur.helki.com` and the legacy EHC row carries
  `api-ehc.helki.com`; `api_base_url()` now accepts a reseller and honors its
  per-reseller host. The CLI gained `--api-host` for manual checks, and
  `resellers` now prints all connection details in one table with an API-host
  column, with the Basic credential summarized as generic/custom rather than
  printed.

## 3.0.0

First stable release of the standalone protocol/core library used by the 3.x
Home Assistant integration.

### Breaking

* The 2.7 session/update-manager API is replaced by `smartbox.protocol`
  (`SmartboxClient`, auth, `ws_user` transport, named writes) and
  `smartbox.core` (`SmartboxEngine`, state, deadlines, feed).
* The library is Home Assistant-free by construction; the integration depends
  on it instead of vendoring the layers.
* The CLI now uses the new client and `ws_user` transport. The old per-device
  `socket` command is replaced by `listen`; `set-setup` exposes the granular
  setup writes; boost and node power-limit commands are added.

### New

* The CLI remains available as the optional `cli` extra:
  `pip install "smartbox[cli] ..."`.
* `SmartboxClient.get_home_guests()` and the CLI `guests` command.
* `WriteApi.set_setup_value()` as the CLI/debug escape hatch for setup keys
  without a named setter.

See GitHub release notes: https://github.com/jandado/smartbox/releases

## 2.7.0

### New
* Per-user `ws_user` websocket transport (`WsUserSocketSession`,
  `check_ws_user_support`): one connection serves every device of the
  account, replacing N per-device `socket_io` sessions. Wire protocol
  and every failure mode verified live (pre-contract notes, now git history — "Transports —
  socket_io vs ws_user"). Selected via the new `ws_user_socket=` kwarg
  on `UpdateManager`; the default transport is unchanged.
* `WsUserUnsupportedError` + the fallback doctrine: only deterministic
  handshake rejections (HTTP 401/403/404/410 in the one-shot probe on a
  fresh token; 404/410 in the run loop, or 401/403 that keep rejecting
  freshly minted tokens) signal "endpoint unsupported"; transient
  trouble is retried and never demotes.
* In `ws_user` mode `UpdateManager` ignores the SocketSession
  pass-through kwargs (warned at construction) — the shared socket's
  liveness is heartbeat-driven, not knob-driven.

### Breaking
* `UpdateManager.socket_session` now returns `None` when the manager
  runs in `ws_user` mode (previously always a `SocketSession`); use the
  new `ws_user_socket` accessor to distinguish modes.

### Features
* CLI: every authentication option also resolves from a `SMARTBOX_*`
  environment variable, and the `smartbox` console script loads a `.env`
  file (searched upward from the working directory) before parsing
  options. Precedence: command line > shell environment > `.env`. See
  `.env.example`.

### Fixes
* CLI: `.env` parsing now follows python-dotenv semantics — an inline
  `#` starts a comment only when it is preceded by whitespace and lies
  outside quotes, and quoted values unquote even when a trailing
  comment follows them. Previously inline comments silently became
  part of the value and quote-stripping was defeated, corrupting
  credentials written in the conventional quoted style.

### Refactor
* `UpdateManager`: `subscribe_to_node_status`/`_setup`/`_version`/`_prog`
  share one `_subscribe_to_node_key` implementation.

### Tests & CI
* Socket tests for the namespace callbacks, websocket cleanup, SIGINT
  handler and cancellation during connect; coverage floor of 95%
  (`fail_under`) enforced.
* ruff and mypy run over `tests/` in CI; `socket.py` is no longer
  excluded from codecov.

### Docs
* README rewritten: library usage, command table, `.env` section and an
  actionable Support section. api-notes documents how to capture the
  Basic Auth credential and the new-reseller issue template points to it.

## 2.6.2

Port round of upstream PR #64 (ajtudela, `improvements/fix_bugs`, 19
commits) — full per-commit audit, verdicts and evidence in
ajtudela-pr-64-audit.md. Ten commits were already fixed by the 2.6.x
round (independent convergence); of the remainder, seven were ported
(each commit references the upstream source hash), one was declined by
decision (#7: typed-mode sparse statuses keep the rich
`SmartboxValidationError` rejection — the bare `{"sync_status": "lost"}`
dead-node frame is first-class there), and one is upstream-only (#18,
version bump).

### Bug Fixes
* `set_node_setup` never serializes the read-modify-write GET through
  the Pydantic models: the internal read is always raw, so keys the
  setup models do not declare (e.g. `counter_offset` on pmo nodes) can
  no longer be wiped on the device by a setup write (upstream `5618aa3`).
  Completed by `extra="allow"` on `DefaultNodeSetup`/`PmoSetup`, so
  typed (`raw_response=False`) reads keep unknown keys and round-trip
  losslessly (upstream `5618aa3`, completion by decision).
* `InvalidAuthError`, `APIUnavailableError` and `ResellerNotExistError`
  now derive from `SmartboxError` — one `except SmartboxError` catches
  every library failure. `APIUnavailableError` keeps its
  `aiohttp.ClientConnectionError` base for backwards compatibility; the
  data-path 403 → `SmartboxError` mapping is kept deliberately
  (upstream `62efcf8`).
* CLI: unknown `-d`/`-n` values raise `click.BadParameter` with a
  `param_hint` (exit code 2, usage line, offending option named)
  instead of `ClickException`; malformed wire node payloads stay
  `ClickException` (upstream `6ad2014`).

### Build & Docs
* Core dependencies bounded to their current major: `aiohttp>=3,<4`,
  `pydantic>=2,<3`, `python-socketio>=5,<6` (upstream `da3bb9c`; the
  commit's unused-dependency removal was already done in 2.6.0).
* `.vscode/settings.json`: pylint/flake8 editor settings replaced with
  the ruff formatter/code-actions setup (upstream `a78bc3a`; its
  pyproject/ruff halves were already done in 2.6.0).
* CODEOWNERS co-owner and README badge reflow adopted from upstream
  `2ec1ef0`.

### Tests
* `test_all_resellers` (real HTTP calls to twelve reseller servers)
  moved behind a `network` marker, deselected by default; run on demand
  with `pytest -m network`. Sessions in it are closed (upstream
  `0bef64c`).

## 2.6.1

### Features
* Node reachability / write-confirmation tracking on `UpdateManager`:
  `subscribe_to_node_availability` / `get_node_availability` report a
  node Available/Unavailable from its status/setup frames — a bare
  `{"sync_status": "lost"}` frame arms a uniform 6 s grace timer
  (`unavailable_delay` knob, matches the vendor app's unreachable
  window); any ok frame reports Available again. `expect_write_confirmation`
  (knob `write_confirm_timeout`, 6 s) arms a window after an accepted
  write: if no ok frame arrives, a one-shot discriminating GET decides
  "applied (node alive)" vs "silently dropped (node unreachable)" —
  writes to unreachable nodes are ACKed OK with no device ack (observed
  live). Frame taps register lazily; both features share them, each
  enables them independently. Backed by live probes 2026-09-26/30
  (pre-contract notes, now git history, "Node reachability").

## 2.6.0

### Features
* Full node programme (schedule) support: `get_node_prog` / `set_node_prog`
  (+ typed `NodeProg` model, sync `Session.get_prog` / `set_prog` wrappers,
  `subscribe_to_node_prog` websocket helper and `prog` / `set-prog` CLI
  commands). Wire note: GET and POST both use the day-keyed object shape;
  the array shape is rejected with 400 (observed live).
* Full management/fleet surface per webapi-spec §2–3: device discovery
  GET/POST, device rtc/time, device/node/group rename, device/node delete,
  device group move, node select/power, group geo_data/extra_data, invite
  flows (invite/revoke/confirm — confirm is unauthenticated), quiet-home
  notification config GET/POST + test, encrypted-wifi-credentials and
  geocoding helpers. Read-only-verified paths pinned from the official
  vendor app; all writes marked **unverified on live hardware** in docstrings.
  New base helpers: `_api_delete`, host-relative `_api_get` (params not
  logged — may carry secrets) and `_api_post_path` (auth optional).
* Away-status writes default `enabled: true` to match the vendor app shape
  (`{away, enabled}`); the server also honours `{away}` alone (D1 verified
  live).
* Setup models widened for the fw-1.9 htr family: optional
  `user_duty_factor` / `flash_version` / `extra_options`; new
  `max_stemp_limit` / `priority` / `revision` and
  `factory_options.operating_mode` / `power_factor` / `super_lock_available`.
  Its `factory_options` carries no `prog_resolution` (schedule resolution
  not readable from setup on this family).

### Bug Fixes
* `SocketSession.cancel()` is now bounded by a timeout (no more unbounded
  hangs on a wedged websocket) and disconnects exactly once (cancel +
  shutdown no longer double-disconnect).
* The websocket loop checks the exit flag before touching the REST API, so
  cancel is no longer delayed by a slow auth refresh.
* Dangling background cleanup tasks are awaited (bounded) on shutdown
  instead of dying as "Task was destroyed but it is pending" noise.
* Routine retry log downgraded from `_LOGGER.exception` to `_LOGGER.warning`.
* Status models widened for the newer htr firmware family (`error_code`
  str|int; optional `act_duty` / `power_pcb_temp`); optional fields
  `easy` / `runback` / `version` tolerated.

* Code-review round 3 (2026-09-27): request-timeouts and HTTP 5xx now map
  to `APIUnavailableError` (aiohttp's total-timeout raises a plain
  `TimeoutError` that previously escaped all error handling; 5xx GETs are
  retried via the existing retry wrapper — 4xx still raises
  `SmartboxError`); request bodies are redacted in debug logs (the
  invite-confirmation `pass` leaked in plaintext); subscription user
  callbacks are isolated — one raising callback can no longer starve the
  other subscriptions or propagate into the socket loop, and jq-emitted
  `null` node payloads no longer fire callbacks; the socket reconnect
  backoff is capped at 30s per attempt (previously up to ~8.5 min of
  futile retries before the token refresh that usually fixes the
  disconnect); `_attempt_connection` also tolerates transient
  `TimeoutError`/`OSError` from the websocket transport instead of
  killing the run loop; the ping task is cancelled **and** reaped
  (bounded) on cancel/shutdown; `get_device_power_limit` raises
  `SmartboxError` instead of `KeyError` on an unexpected payload;
  sync `Session` annotations aligned with the async surface (`set_setup`
  → `None`, `get_status`/`get_setup`/`get_prog` may return models);
  CLI: non-numeric node addresses give a clean error, `resellers` prints
  a readable list without credentials, and `-u`/`-p` accept the
  `SMARTBOX_USERNAME`/`SMARTBOX_PASSWORD` env vars; `__version__` no
  longer explodes when imported uninstalled.

* Code-review round 4 (2026-09-27): sync `Session` no longer fails on the
  second consecutive call with "RuntimeError: Session is closed" (the
  per-call cleanup now forgets the closed client session so the next
  `asyncio.run` recreates it — regression test drives the real client
  through a local HTTP server); sync `get_device_power_limit` /
  `set_device_power_limit` regain the async `node` parameter (pmo devices
  were unreachable from the sync API) and sync wrappers were added for
  `health_check`, `api_version`, `get_device_connected`,
  `get_node_samples` and `get_node_version`; CLI `-a/--api-name` defaults
  to `api` and session/API failures (auth, network, unknown reseller)
  surface as clean `ClickException` errors instead of tracebacks;
  `set_node_prog` rejects array-shape / `prog`-less payloads with a clear
  error instead of an `AttributeError` traceback or a silent no-op POST
  (CLI guard included); a token endpoint 200 with a non-JSON body raises
  `SmartboxError` instead of `InvalidAuthError` (it must not trigger the
  consumer's reauth flow); `SocketSession.run` authenticates before the
  first connect attempt (a cold CLI session no longer burns its
  reconnect budget on an empty token); the CLI SIGINT handler is removed
  at teardown and platforms without signal-handler support no longer die
  on connect; package exports completed (`NodeVersion` and the remaining
  public model types).

* Code-review round 5 (2026-09-27) — **contract changes**:
  * `raw_response=True` no longer validates responses: `get_devices`,
    `get_homes`, `get_grouped_devices`, `get_home_guests`,
    `get_device_connected` and `get_device_away_status` return the wire
    payload (with only the documented list extraction, e.g. `devs` +
    `invited_to` flattened) instead of model-serialised dicts. Unknown
    keys are kept (live: `grouped_devs` carries `extraData`, previously
    dropped); a payload too malformed to extract from raises
    `SmartboxError`. All raw getters now follow the same rule.
  * New `SmartboxValidationError(SmartboxError)`, exported: with
    `raw_response=False`, payload drift raises it (chained from the
    pydantic error) instead of a bare `pydantic.ValidationError`.
  * Every library call is bounded by a 30s whole-call deadline covering
    token refresh, retries and backoff — also on caller-provided
    websessions (previously aiohttp's 300s default applied there, and 5
    retries could stretch one call to minutes). Expiry raises
    `APIUnavailableError`; a backoff that would overrun it is skipped.
  * A rejected refresh token falls back to one password login before
    `InvalidAuthError` is raised; a mid-session 401 invalidates the
    token and retries the request once after re-authenticating.
* Code-review round 5 — reliability fixes:
  * The websocket loop survives transient auth-refresh failures
    (`APIUnavailableError`/`SmartboxError` are waited out with capped
    backoff; previously one network blip ended `run()` for good); only
    rejected credentials end it.
  * `cancel()` during reconnect backoff stops the reconnect loop
    immediately (it used to keep attempting), and a connect completing
    after `cancel()` is disconnected instead of leaking a live socket
    that kept `run()` alive.
  * The keepalive ping task survives a failed send (it died for the
    rest of the session on one `BadNamespaceError`).
  * Secrets: the INFO "Successfully connected" log no longer prints the
    access token; error messages and logs no longer embed request query
    strings (aiohttp's exception text leaked the wifi password of
    `get_encrypted_wifi_credentials`).
  * Truncated response bodies (`ClientPayloadError`) map to
    `APIUnavailableError` (retried on GETs) and undecodable JSON to
    `SmartboxError` — both previously escaped the library's error types.
  * `retry_attempts=0` makes one attempt instead of raising `TypeError`.
  * Update subscriptions anchor their paths (`/prog` no longer matches
    `/prog_temps` frames, likewise status/setup/version).
  * Hygiene: 45 unneeded `type: ignore`s removed, sync
    `Session.set_device_away_status` annotated `-> None`, dead
    `_basic_auth_credentials` attribute removed, `socket.py` imports
    `urllib.parse` explicitly.

* Code-review round 6 (2026-09-27, every finding reproduced by a probe
  before fixing): the token endpoint (`/client/token`) maps truncated
  bodies (`ClientPayloadError`) and undecodable-JSON 200s to
  `APIUnavailableError` / `SmartboxError` like the REST path — a
  truncated token body previously escaped raw and **ended the websocket
  loop for good** (end-to-end reproduced); `SocketSession` rejects
  `ping_interval <= 0` (hot ping loop) and `reconnect_attempts < 1`
  (endless refresh churn) with a `ValueError` at construction; the CLI
  `set-status` command gives a clean error for `--stemp` without
  `--units` instead of a raw `ValueError` traceback; the token endpoint
  treats HTTP 429 as transient (`APIUnavailableError`) instead of bad
  credentials — rate limiting no longer triggers the password-login
  fallback, the consumer's reauth flow, or the end of the websocket
  loop (400/401 rejections still surface as `InvalidAuthError`).

* Code-review round 6 follow-up (2026-09-27, **breaking** — 2.6.0 is the
  alignment window; every fix probe-verified): `set_node_prog` raises
  `ValueError` for a `prog`-less / array-shaped payload (was `TypeError`
  — now aligned with `set_node_status`'s input validation); the sync
  `Session` wrapper return annotations reflect `raw_response=False`
  (e.g. `get_devices` may return a `Devices` model, `get_nodes` a
  `list[Node]`); the sync `Session` no longer leaks "coroutine was never
  awaited" `RuntimeWarning`s when misused inside a running event loop
  (the pre-built coroutines are closed before re-raising); socket
  teardown reaps cancelled disconnect tasks and cancelled pending
  background tasks (bounded) — no more "Task was destroyed but it is
  pending" noise in edge teardown timing.

* Dependency refresh (2026-09-27, all gates + live socket round green):
  runtime aiohttp 3.14.0→3.14.3, pydantic 2.13.4→2.13.5,
  python-socketio 5.16.2→5.17.0 (+engineio 4.14.0, bidict), asyncclick
  8.3.0.7→8.4.2.1, jq 1.11.0→1.12.0; dev pytest 9.1.1, ruff 0.16.9,
  mypy 2.3.1, time-machine 3.5.1, tox 4.64.3, pytest-randomly 5.0.0.
* Removed dead dependencies `requests` and `websocket-client` (imported
  nowhere; legacy from the pre-asyncio era — the websocket path uses
  python-socketio/simple-websocket, HTTP uses aiohttp).
* Lint config: ruff `target-version` aligned to the runtime floor
  (py313 → py314); disabled CPY001 (no copyright headers in this
  project) and PLR0917 (positional variant of the already-ignored
  PLR0913); dropped dead mypy override modules (`freezegun`, `test`);
  typing-only imports moved behind `TYPE_CHECKING` (ruff TC rules).

* Code-review round (2026-09-27, all gates + contract tests + live smoke
  green): caller-provided websessions are no longer closed on context
  exit (session-ownership model, `aclose_owned_session()`); REST requests
  get bounded timeouts (30s total / 10s connect) on library-created
  sessions; GETs retry on transient connection failures (uses the
  previously dead `retry_attempts`/`backoff_factor` constructor config);
  mid-session HTTP 401 now raises `InvalidAuthError` (consumers can
  trigger reauth); access token is masked in debug logs; sync `Session`
  closes its lazily-created client session per call (no more "Unclosed
  client session" warnings); CLI: clean `ClickException` errors for
  unknown device/node ids and invalid prog JSON, and fixed a latent bug
  where set-* commands could never resolve a node (string vs int address
  comparison); sample-window defaults are computed at call time (they
  were frozen at import and drifted in long-lived processes); docstring
  fixes (`Sample`/`PmoSample` were swapped, `subscribe_to_device_connected`
  claimed to be a power-limit hook); removed redundant field
  redeclarations in status subclasses and 1-tuple call hacks in the
  update manager; dropped dead `[tool.uv.workspace]` and
  `[tool.setuptools.*]` config.

* Code-review round 7 — final pre-release pass (2026-09-27, gates +
  contract tests green): `SocketSession` can now be constructed outside
  a running event loop (the REST websession binding moved from
  `__init__` to `run()`, with `external_http=True` so engineio never
  closes the session shared with REST traffic); the websocket run loop
  no longer dies when the first `dev_data` emit races the server drop
  (`BadNamespaceError` is a *sibling* of `ConnectionError` under
  `SocketIOError` — the catch family was widened to `SocketIOError`);
  a token-endpoint 200 with a wrong-shaped body raises `SmartboxError`
  instead of `InvalidAuthError` (consistent with the undecodable-JSON /
  non-JSON mapping: a server-side drift is not "credentials rejected");
  `AsyncSession` rejects a negative `backoff_factor` at construction
  (it previously silently disabled backoff); CLI node resolution gives
  a clean error on malformed wire payloads (missing/non-numeric `addr`)
  instead of a raw `KeyError`/`ValueError` traceback.

## 0.0.5 (alpha)

### Features
* Rename `away_status` to `device_away_status`
* Update API docs
* Add tox, tox and flake8 on github action

### Bug Fixes
* Pin dependency of python-socketio to match server

## 0.0.4 (alpha)

### Features
* Refactor socket session and implement reconnect
* Add note on basic auth credentials

## 0.0.3 (alpha)

### Features
* Fixed packaging

### Bug Fixes
* Fixed disconnect handling on token refresh

## 0.0.2 (alpha)

### Features
* Added `get_api_name` function
* Added basic tests for REST interactions
* Added token refresh support
* Added socket.io interface via `open_socket` function (no tests as yet)
* Added documentation for known REST and websocket endpoints

## 0.0.1 (alpha)

### Features
* Initial version supporting some REST endpoints
