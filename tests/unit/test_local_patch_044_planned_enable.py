"""LOCAL PATCH (PATCH-044): never hand the runtime to PM from an external layout.

Hermes v0.23.1's `plugins enable` publishes through PM
(``hermes_cli.plugins_admission`` -> ``pm.client.sync_venv``) unconditionally,
even when the checkout records no committed dependency generation. On this
deployment's external-stamp layout a fresh home has no ``installs/*/facts.json``,
so the FIRST HFC install's official-enable child creates one, the selected
runtime becomes the PM generation, and every later install refuses
``legacy_observer_runtime_binding_changed`` (observed 2026-11-17). The gateway
would then boot onto a PM venv that carries neither ``lark_oapi`` nor HFC.

The fix bounds the change to one branch: publish the postimage the official
writer already produced (``plugin_config_bytes`` runs that writer in a private
copy) through the existing secure config transaction, and skip the CLI, when the
plugin is NOT yet enabled AND the checkout ships PM but records no selection.
A recorded selection (a real PM install) and an already-enabled config keep the
official CLI path unchanged, so PM admission still happens where it belongs.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from hermes_feishu_card.install import plugin, runtime_python

BEFORE = (
    b"# isolated home\n"
    b"_config_version: 53\n"
    b"model:\n"
    b"  default: acceptance-placeholder\n"
    b"plugins:\n"
    b"  enabled: []\n"
)
POSTIMAGE = (
    b"_config_version: 53\n"
    b"model:\n"
    b"  default: acceptance-placeholder\n"
    b"plugins:\n"
    b"  disabled: []\n"
    b"  enabled:\n"
    b"  - hermes-feishu-card\n"
    b"  entries:\n"
    b"    hermes-feishu-card:\n"
    b"      allow_tool_override: false\n"
)
ENABLED_BEFORE = (
    b"_config_version: 53\n"
    b"model:\n"
    b"  default: acceptance-placeholder\n"
    b"plugins:\n"
    b"  disabled: []\n"
    b"  enabled:\n"
    b"  - hermes-feishu-card\n"
    b"  entries:\n"
    b"    hermes-feishu-card:\n"
    b"      allow_tool_override: false\n"
)


def _fixture(tmp_path, *, config=BEFORE, pm_ships=True):
    root = tmp_path / "checkout"
    root.mkdir()
    (root / "venv" / "bin").mkdir(parents=True)
    runtime = root / "venv" / "bin" / "python"
    runtime.write_text("placeholder")
    if pm_ships:
        (root / "pm").mkdir()
        (root / "pm" / "environments.py").write_text("def committed_venv(root): return None\n")
    home = tmp_path / "home"
    home.mkdir()
    config_path = home / "config.yaml"
    config_path.write_bytes(config)
    binding = plugin.HermesRuntimeBinding(
        checkout_root=root,
        runtime_python=runtime,
        runtime_python_resolved=runtime,
        python_identity="sha256:" + "a" * 64,
        hermes_home=home,
        config_path=config_path,
        purelib=root / "site-packages",
        platlib=root / "site-packages",
    )
    return root, home, config_path, binding


def _patch_plan(monkeypatch, postimage=POSTIMAGE):
    monkeypatch.setattr(
        plugin,
        "_plan_enabled_config_bytes",
        lambda *args, **kwargs: SimpleNamespace(
            postimage=postimage, family="pm-0231", matches_expected=lambda desired: True
        ),
    )
    monkeypatch.setattr(plugin, "_verify_config_plan_source", lambda plan: None)
    monkeypatch.setattr(plugin, "_verify_official_enable_source", lambda root, family=None: None)
    monkeypatch.setattr(plugin, "_official_enable_visibility_note", lambda binding: None)


def _official_cli(monkeypatch, home, postimage=POSTIMAGE, *, takeover=True):
    """Simulate the real child: it writes config, and (upstream) provisions PM."""
    calls = []

    def run(binding):
        calls.append(binding.checkout_root)
        binding.config_path.write_bytes(postimage)
        if takeover:
            facts = home / "installs" / "0e9ab74513ea52d9" / "facts.json"
            facts.parent.mkdir(parents=True, exist_ok=True)
            facts.write_text(json.dumps({"schema": 1, "packages": {"venv": {}}}))
        return 0

    monkeypatch.setattr(plugin, "_run_official_enable", run)
    return calls


def _facts(home: Path):
    return sorted((home / "installs").glob("*/facts.json"))


def test_unrecorded_pm_selection_never_starts_the_official_child(tmp_path, monkeypatch):
    """The defect: a fresh home's first install let `plugins enable` create PM facts."""
    root, home, config_path, binding = _fixture(tmp_path)
    _patch_plan(monkeypatch)
    calls = _official_cli(monkeypatch, home)
    monkeypatch.setattr(plugin, "pm_managed_runtime_python", lambda *a, **k: None)

    preimage = plugin.prepare_plugin_config(binding)
    ownership = plugin.enable_plugin(binding, preimage)

    assert calls == [], "the official CLI would provision a PM generation here"
    assert _facts(home) == []
    assert config_path.read_bytes() == POSTIMAGE
    assert ownership.post_sha256 == sha256(POSTIMAGE).hexdigest()
    assert ownership.added_by_hfc is True

    plugin.restore_plugin_config(binding, preimage, ownership)
    assert config_path.read_bytes() == BEFORE


def test_recorded_pm_selection_still_runs_the_official_admission(tmp_path, monkeypatch):
    """Control: a real PM install must keep PM's own admission and config writer."""
    root, home, config_path, binding = _fixture(tmp_path)
    _patch_plan(monkeypatch)
    calls = _official_cli(monkeypatch, home)
    monkeypatch.setattr(plugin, "pm_managed_runtime_python", lambda *a, **k: Path("/pm/venv/bin/python"))

    preimage = plugin.prepare_plugin_config(binding)
    ownership = plugin.enable_plugin(binding, preimage)

    assert calls == [root]
    assert _facts(home) != []  # PM's own publication is not HFC's business to undo
    assert config_path.read_bytes() == POSTIMAGE
    assert ownership.post_sha256 == sha256(POSTIMAGE).hexdigest()


def test_pre_pm_checkout_keeps_the_official_child(tmp_path, monkeypatch):
    """No `pm/` package: nothing can be provisioned, so the CLI path is unchanged."""
    root, home, config_path, binding = _fixture(tmp_path, pm_ships=False)
    _patch_plan(monkeypatch)
    calls = _official_cli(monkeypatch, home, takeover=False)
    monkeypatch.setattr(
        plugin, "pm_managed_runtime_python", lambda *a, **k: pytest.fail("unexpected PM probe")
    )

    preimage = plugin.prepare_plugin_config(binding)
    plugin.enable_plugin(binding, preimage)

    assert calls == [root]
    assert config_path.read_bytes() == POSTIMAGE


def test_already_enabled_config_keeps_the_official_child(tmp_path, monkeypatch):
    """A second install must stay a byte-identical no-op, not a rewrite."""
    root, home, config_path, binding = _fixture(tmp_path, config=ENABLED_BEFORE)
    _patch_plan(monkeypatch, postimage=ENABLED_BEFORE)
    calls = _official_cli(monkeypatch, home, postimage=ENABLED_BEFORE, takeover=False)
    monkeypatch.setattr(
        plugin, "pm_managed_runtime_python", lambda *a, **k: pytest.fail("unexpected PM probe")
    )

    preimage = plugin.prepare_plugin_config(binding)
    ownership = plugin.enable_plugin(binding, preimage)

    assert calls == [root]
    assert config_path.read_bytes() == ENABLED_BEFORE
    assert ownership.added_by_hfc is False


def test_broken_pm_record_refuses_before_any_write(tmp_path, monkeypatch):
    """Fail closed: an unreadable PM record is never read as 'no selection'."""
    root, home, config_path, binding = _fixture(tmp_path)
    _patch_plan(monkeypatch)
    calls = _official_cli(monkeypatch, home)

    def refuse(root, *, hermes_home=None):
        raise runtime_python.PMRuntimeRefused("Hermes PM runtime selection is invalid")

    monkeypatch.setattr(plugin, "pm_managed_runtime_python", refuse)

    preimage = plugin.prepare_plugin_config(binding)
    with pytest.raises(plugin.PluginConfigRefused, match="Hermes PM runtime selection is invalid"):
        plugin.enable_plugin(binding, preimage)

    assert calls == []
    assert _facts(home) == []
    assert config_path.read_bytes() == BEFORE
