"""The `step` shape's user counts can be set with LOADTEST_STEPS (loadtest/README.md).

Locust is in the `loadtest` group, which the test run does not install, so the shapes module is
loaded beside a stand-in for its one import.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

SHAPES = Path(__file__).resolve().parents[2] / "loadtest" / "shapes.py"


@pytest.fixture
def shapes(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    locust = types.ModuleType("locust")
    locust.LoadTestShape = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "locust", locust)
    spec = importlib.util.spec_from_file_location("loadtest_shapes", SHAPES)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def users(module: types.ModuleType) -> list[int]:
    return [count for _, count, _ in module.StagedShape().stages()]


def test_step_uses_its_default_counts(
    shapes: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOADTEST_SHAPE", "step")
    monkeypatch.delenv("LOADTEST_STEPS", raising=False)
    assert users(shapes) == list(shapes.STEPS)


def test_step_takes_its_counts_from_loadtest_steps(
    shapes: types.ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOADTEST_SHAPE", "step")
    monkeypatch.setenv("LOADTEST_STEPS", "40, 80,120")
    monkeypatch.setenv("LOADTEST_STEP_SECONDS", "30")
    stages = shapes.StagedShape().stages()
    assert [count for _, count, _ in stages] == [40, 80, 120]
    assert [until for until, _, _ in stages] == [30, 60, 90]


@pytest.mark.parametrize("given", ["80,40", "40,40", "0,10", "ten"])
def test_step_refuses_counts_that_do_not_rise(
    shapes: types.ModuleType, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    monkeypatch.setenv("LOADTEST_SHAPE", "step")
    monkeypatch.setenv("LOADTEST_STEPS", given)
    with pytest.raises(ValueError, match="LOADTEST_STEPS"):
        shapes.StagedShape().stages()
