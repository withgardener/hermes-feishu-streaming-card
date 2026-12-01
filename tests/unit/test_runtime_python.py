from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from hermes_feishu_card.install import plugin, runtime_python
from hermes_feishu_card import cli
from gate_targets import carries_pinned_tag, named, siblings

# LOCAL PATCH (PATCH-043): the checkout whose real `pm` package pins the
# facts-row semantics (`pm.extras.venv_selection_recorded`). Name it with
# HFC_PATCH043_HERMES_ROOT (or HERMES_DIR / HFC_HERMES_DIR / HERMES_AGENT_ROOT);
# with nothing named, one unambiguous repo sibling is used. The production
# checkout is never an implicit candidate, and a name that does not qualify
# FAILS rather than falling through -- only the real-PM fidelity cases need this
# tree, so they skip (never silently pass) when it cannot be identified.
COHORT_ENV = "HFC_PATCH043_HERMES_ROOT"
EXPLICIT_ENVS = (
    COHORT_ENV, "HERMES_DIR", "HFC_HERMES_DIR", "HERMES_AGENT_ROOT",
)


def _pm(root, body, *, recorded=False, real_pm=True):
    """A synthetic checkout: `environments.py` is the case, `extras.py` the row flag."""
    package = root / "pm"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("")
    (package / "environments.py").write_text(body)
    if real_pm and not (package / "extras.py").exists():
        (package / "extras.py").write_text(
            "def venv_selection_recorded(root):\n"
            f"    return {recorded!r}\n"
        )


def _legacy(root):
    path = root / "venv" / "bin" / "python"
    path.parent.mkdir(parents=True)
    path.write_text("stale runtime")
    return path


def _qualifies(candidate: Path) -> bool:
    return (candidate / "pm" / "extras.py").is_file() and carries_pinned_tag(candidate)


def _named():
    return named()


def _siblings():
    """This repo's siblings that carry the pinned PM, minus production."""
    return siblings(__file__, _qualifies)


def _hermes_root():
    """The checkout that supplies the real pm package, or None.

    Named beats discovered, and a name never falls through: pointing
    HFC_PATCH043_HERMES_ROOT at a moved stage must fail, not quietly test the
    live tree.
    """
    candidates = _named() or _siblings()
    for candidate in candidates:
        if _qualifies(candidate):
            return candidate
    tried = ", ".join(str(path) for path in candidates) or "(none)"
    if _named():
        pytest.fail(
            f"{COHORT_ENV} (or another explicit target) does not name a checkout "
            f"with pm/extras.py; tried: {tried}. A named target never falls "
            "through to another checkout."
        )
    return None


def test_absent_pm_does_not_probe_and_keeps_legacy_binding(tmp_path, monkeypatch):
    legacy = _legacy(tmp_path)
    monkeypatch.setattr(runtime_python.subprocess, "run", lambda *a, **k: pytest.fail("unexpected probe"))
    assert runtime_python.pm_managed_runtime_python(tmp_path) is None
    assert plugin._runtime_launcher(tmp_path) == legacy
    assert cli._detect_hermes_runtime_python(tmp_path) == legacy


def test_explicitly_unselected_pm_keeps_original_launch_contract(tmp_path):
    legacy = _legacy(tmp_path)
    _pm(tmp_path, "def committed_venv(root): return None\n")
    assert plugin._runtime_launcher(tmp_path) == legacy
    assert cli._detect_hermes_runtime_python(tmp_path) == legacy


def test_pm_runtime_probe_does_not_create_checkout_bytecode(tmp_path):
    runtime = _legacy(tmp_path)
    _pm(tmp_path, "def committed_venv(root): return root / 'venv'\n")
    assert runtime_python.pm_managed_runtime_python(tmp_path) == runtime
    assert not (tmp_path / 'pm' / '__pycache__').exists()


@pytest.mark.parametrize("body", [
    "def committed_venv(root): raise RuntimeError('private diagnostic')\n",
    "def committed_venv(root): return 'relative/venv'\n",
    "def committed_venv(root): return str(root / 'deleted-generation')\n",
    "def committed_venv(root): return ''\n",
])
def test_broken_pm_never_falls_back_to_existing_legacy(tmp_path, body):
    _legacy(tmp_path)
    _pm(tmp_path, body)
    with pytest.raises(plugin.RuntimeBindingRefused, match="Hermes PM") as exc:
        plugin._runtime_launcher(tmp_path)
    assert "private diagnostic" not in str(exc.value)
    with pytest.raises(runtime_python.PMRuntimeRefused):
        cli._detect_hermes_runtime_python(tmp_path)


@pytest.mark.parametrize("body,message", [
    # A damaged record cannot be read as "nothing recorded".
    ("def committed_venv(root): raise RuntimeError('cannot read dependency environment')\n",
     "probe failed"),
    # A record with no environment path is not a pre-PM tree either.
    ("def committed_venv(root): return None\n", "no usable environment"),
])
def test_recorded_selection_without_usable_environment_is_refused(tmp_path, body, message):
    legacy = _legacy(tmp_path)
    _pm(tmp_path, body, recorded=True)
    with pytest.raises(runtime_python.PMRuntimeRefused, match=message) as exc:
        runtime_python.pm_managed_runtime_python(tmp_path)
    assert "cannot read dependency environment" not in str(exc.value)
    with pytest.raises(plugin.RuntimeBindingRefused, match="Hermes PM"):
        plugin._runtime_launcher(tmp_path)
    with pytest.raises(runtime_python.PMRuntimeRefused):
        cli._detect_hermes_runtime_python(tmp_path)
    # The ordinary in-tree venv still exists and is exactly what must not win.
    assert legacy.is_file()


def test_recorded_selection_stops_the_install_before_any_hook_mutation(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    _legacy(tmp_path)
    _pm(tmp_path, "def committed_venv(root): return None\n", recorded=True)
    detection = SimpleNamespace(root=tmp_path, supported=True)
    monkeypatch.setattr(cli, "detect_hermes", lambda root: detection)
    monkeypatch.setattr(cli, "_read_manifest", lambda path: None)
    monkeypatch.setattr(cli, "_run_fixed_tag_v3_install", lambda *a: pytest.fail("unexpected mutation"))
    assert cli._run_install(SimpleNamespace(hermes_dir=tmp_path)) == 1
    assert "no usable environment" in capsys.readouterr().err


def test_older_pm_without_the_row_helper_reads_the_facts_row(tmp_path):
    """Hermes 0.22.6 has no pm.extras.venv_selection_recorded; the probe must not require it."""
    _legacy(tmp_path)
    _pm(
        tmp_path,
        "from pathlib import Path\n"
        "def committed_venv(root): return None\n"
        "def runtime_facts_path(root): return root / 'facts' / 'facts.json'\n",
        real_pm=False,
    )
    facts = tmp_path / "facts" / "facts.json"
    facts.parent.mkdir()
    facts.write_text(json.dumps({"packages": {"venv": {}}}))
    with pytest.raises(runtime_python.PMRuntimeRefused, match="no usable environment"):
        runtime_python.pm_managed_runtime_python(tmp_path)
    facts.write_text(json.dumps({"packages": {"tools": {}}}))
    assert runtime_python.pm_managed_runtime_python(tmp_path) is None
    facts.write_text("not json")
    with pytest.raises(runtime_python.PMRuntimeRefused, match="probe failed"):
        runtime_python.pm_managed_runtime_python(tmp_path)


def test_real_pm_reads_a_facts_file_without_a_venv_row_as_no_selection(tmp_path, monkeypatch):
    """`facts.json` can exist before PM records a venv row: that is still pre-PM."""
    root = _hermes_root()
    if root is None:
        pytest.skip(
            f"no Hermes checkout with pm/extras.py (set {COHORT_ENV}); "
            "the synthetic cases above cover the contract without it"
        )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    (tmp_path / ".hermes").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".hermes" / "config.yaml").write_text("")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _link_pm(root, checkout)
    facts = tmp_path / ".hermes" / "installs" / _install_key(checkout) / "facts.json"
    facts.parent.mkdir(parents=True)
    facts.write_text(json.dumps({"schema": 1, "packages": {"venv": {}}}))
    legacy = _legacy(checkout)
    # A row with no environment is PM's own "selection recorded, nothing usable".
    with pytest.raises(runtime_python.PMRuntimeRefused, match="no usable environment"):
        runtime_python.pm_managed_runtime_python(checkout)
    facts.unlink()
    assert runtime_python.pm_managed_runtime_python(checkout) is None
    assert cli._detect_hermes_runtime_python(checkout) == legacy


def _link_pm(root: Path, checkout: Path) -> None:
    """Give the synthetic checkout the real ``pm`` package and the one module it imports.

    Hermes v0.23.4's ``pm/environments.py`` is deliberately stdlib-only plus
    ``hermes_constants`` (environment selection must work before any dependency is
    importable), so a checkout that symlinks only ``pm`` is not importable at all.
    """
    (checkout / "pm").symlink_to(root / "pm", target_is_directory=True)
    constants = root / "hermes_constants.py"
    if constants.is_file():
        (checkout / "hermes_constants.py").symlink_to(constants)


def _install_key(root: Path) -> str:
    import hashlib
    return hashlib.sha256(str(Path(root).resolve()).encode("utf-8")).hexdigest()[:16]


def test_real_pm_managed_tree_selects_the_committed_environment(tmp_path, monkeypatch):
    root = _hermes_root()
    if root is None:
        pytest.skip(
            f"no Hermes checkout with pm/extras.py (set {COHORT_ENV}); "
            "the synthetic cases above cover the contract without it"
        )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    (tmp_path / ".hermes").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".hermes" / "config.yaml").write_text("")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _link_pm(root, checkout)
    generations = tmp_path / ".hermes" / "installs" / _install_key(checkout) / "environments"
    environment = generations / "gen1" / "venv"
    python = environment / "bin" / "python"
    python.parent.mkdir(parents=True)
    (environment / "pyvenv.cfg").write_text("home = /usr/bin\n")
    python.symlink_to(sys.executable)
    facts = tmp_path / ".hermes" / "installs" / _install_key(checkout) / "facts.json"
    facts.parent.mkdir(parents=True, exist_ok=True)
    facts.write_text(json.dumps({
        "schema": 1,
        "packages": {"venv": {"environment": str(environment)}},
    }))
    assert runtime_python.pm_managed_runtime_python(checkout) == python.parent.resolve() / "python"


def test_patched_admission_gate_follows_the_committed_selection(tmp_path, monkeypatch):
    """PATCH-043 keys admission on the checkout's selection, not on pm/ shipping."""
    from types import SimpleNamespace
    from hermes_feishu_card.install import pm_dependency

    legacy = _legacy(tmp_path)
    detection = SimpleNamespace(root=tmp_path)
    calls = []

    class Registration:
        python = legacy
        source_family = None
        post_python = None

    monkeypatch.setattr(pm_dependency, "available", lambda root: True)
    monkeypatch.setattr(pm_dependency, "ensure", lambda *a, **k: calls.append(a) or Registration())
    monkeypatch.setattr(pm_dependency, "_call", lambda *a, **k: {"home": str(tmp_path)})
    monkeypatch.setattr(pm_dependency, "verify_installed", lambda *a: True)
    monkeypatch.setattr(cli, "_runtime_report_uses_installed_package", lambda report, python: True)
    monkeypatch.setattr(
        cli, "_check_runtime_hook_import",
        lambda python: {"status": "ok", "version": cli.PACKAGE_VERSION},
    )
    monkeypatch.setattr(cli, "_detect_hermes_runtime_python", lambda *a, **k: legacy)

    # No committed selection: a shipped pm/environments.py alone must not admit.
    monkeypatch.setattr(cli, "_pm_managed_runtime_python", lambda *a, **k: None)
    assert cli._ensure_hermes_runtime_package(detection) is None
    assert calls == []

    # A committed selection keeps the PM path on a PM-managed install.
    monkeypatch.setattr(cli, "_pm_managed_runtime_python", lambda *a, **k: legacy)
    registration = cli._ensure_hermes_runtime_package(detection)
    assert isinstance(registration, Registration)
    assert len(calls) == 1
    assert registration.post_python == legacy
