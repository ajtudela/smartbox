"""Ownership guards for the library session boundary."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "smartbox"


def _sources(package: Path) -> list[Path]:
    return sorted(package.rglob("*.py"))


def test_library_has_no_home_assistant_imports() -> None:
    """The library stays neutral: no HA packages or registry concepts."""
    offenders: list[str] = []
    for path in _sources(SRC):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "homeassistant"
            ):
                offenders.append(f"{path.name}: {node.module}")
            elif isinstance(node, ast.Import):
                offenders.extend(
                    f"{path.name}: {alias.name}"
                    for alias in node.names
                    if alias.name.startswith("homeassistant")
                )
    assert not offenders, offenders


def test_device_policy_does_not_import_session_or_engine() -> None:
    """``smartbox.device`` stays pure: facts in, policy out."""
    offenders: list[str] = []
    for path in _sources(SRC / "device"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if (
                    module.startswith("smartbox.session")
                    or module == "smartbox.core.engine"
                ):
                    offenders.append(f"{path.name}: {module}")
            elif isinstance(node, ast.Import):
                offenders.extend(
                    f"{path.name}: {alias.name}"
                    for alias in node.names
                    if alias.name.startswith("smartbox.session")
                    or alias.name == "smartbox.core.engine"
                )
    assert not offenders, offenders
