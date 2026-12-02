"""The pinned-target contract of the local-patch gates.

Both gates need a real Hermes checkout. Their failure mode used to be a silent
one: a stage move left a stale path in the env var, the candidate did not
qualify, and discovery fell through to the repository sibling list -- whose last
entry was the LIVE production checkout. The suites then reported a verdict about
a tree nobody asked about (and a production tree the gate must never touch).

These tests pin the replacement contract: a named target is authoritative (or
the test fails), and the production checkout is never an implicit candidate.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from gate_targets import EXPLICIT_ENVS

TESTS = Path(__file__).resolve().parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"hfc_gate_{name}", TESTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_patch043_named_target_never_falls_through(tmp_path, monkeypatch):
    module = _load("test_runtime_python")
    for name in EXPLICIT_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(module.COHORT_ENV, str(tmp_path / "moved-stage"))
    with pytest.raises(pytest.fail.Exception) as excinfo:
        module._hermes_root()
    assert "never falls through" in str(excinfo.value)


def test_patch042_named_target_never_falls_through(tmp_path, monkeypatch):
    module = _load("test_local_patch_042_patch007_cohort")
    for name in EXPLICIT_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(module.ENV, str(tmp_path / "moved-stage"))
    with pytest.raises(pytest.fail.Exception) as excinfo:
        module._root()
    assert "never falls through" in str(excinfo.value)


def test_patch043_production_checkout_is_not_an_implicit_candidate(monkeypatch):
    module = _load("test_runtime_python")
    for name in EXPLICIT_ENVS:
        monkeypatch.delenv(name, raising=False)
    production = (Path.home() / ".hermes" / "hermes-agent").resolve()
    assert production not in [candidate.resolve() for candidate in module._siblings()]


def test_patch042_production_checkout_is_not_an_implicit_candidate(monkeypatch):
    module = _load("test_local_patch_042_patch007_cohort")
    for name in EXPLICIT_ENVS:
        monkeypatch.delenv(name, raising=False)
    production = (Path.home() / ".hermes" / "hermes-agent").resolve()
    assert production not in [candidate.resolve() for candidate in module._siblings()]


def test_patch042_siblings_are_scanned_not_named(tmp_path, monkeypatch):
    """A stage that moved to a new directory name is still discoverable."""
    module = _load("test_local_patch_042_patch007_cohort")
    for name in EXPLICIT_ENVS:
        monkeypatch.delenv(name, raising=False)
    stage = tmp_path / "stage-after-a-move"
    repo = stage / "hfc-checkout"
    (repo / "tests" / "unit").mkdir(parents=True)
    candidate = stage / "genuinely-new-stage-dir"
    (candidate / "gateway").mkdir(parents=True)
    # _has_patch_carrier judges the documented PATCH-007 block, so the synthetic
    # tree must carry it (the .bak may hold the pre-install original instead).
    (candidate / "gateway" / "run_turn_runner.py").write_text(module.PATCH_BYTES.decode() + "# target\n")
    (candidate / "gateway" / "run_turn_runner.py.hermes_feishu_card.bak").write_text("# orig\n")
    monkeypatch.setattr(module, "__file__", str(repo / "tests" / "unit" / "test_x.py"))
    assert module._siblings() == [candidate]
