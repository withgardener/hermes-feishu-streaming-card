"""LOCAL PATCH (PATCH-042): the v0.23.5 local admission cohort.

v0.23.5 shipped its own whole-file admission closure (``SOURCE_HASHES_0235``
plus the published rendered set). This deployment's v0.23.5 branch carries two
local blocks in ``gateway/run_turn_runner.py``, both OUTSIDE every HFC-owned
marker so an install keeps them and ``remove_patch`` cannot strip them:

* PATCH-007 — the cache/rolling-history fields the Feishu footer reads;
* PATCH-047 — restore the agent's provider identity where the card's
  provider-scoped usage block left it blank (TUI/desktop error surfaces).

Both whole-file cohorts therefore miss by exactly that one file. PATCH-042
accepts exactly one extra whole-file variant. These tests pin that contract for
the 0235 closure: only ``gateway.run_turn_runner`` may differ, the pristine
v0.23.5 pair keeps working untouched, and any mixed or extra edit still fails
closed. The v0.23.4 contract lives in ``test_local_patch_042_patch007_cohort.py``.
"""
from __future__ import annotations

import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest

from hermes_feishu_card import admission_topology_0226 as topology
from hermes_feishu_card.install import decomposed_ownership
from hermes_feishu_card.install.source_layout import (
    DECOMPOSED_PEER_SOURCES,
    read_peer_contract_sources,
)
from gate_targets import carries_pinned_tag, candidates, named

ENV = "HFC_PATCH042_HERMES_ROOT"
TAG = "v0.23.5"
TARGET = "gateway/run_turn_runner.py"
MODULE = "gateway.run_turn_runner"
BAK = TARGET + ".hermes_feishu_card.bak"
HOOK_MARKER = b"HERMES_FEISHU_CARD_"

# The two documented blocks, verbatim, in install order.
PATCH_047_LINES = (
    "        # LOCAL PATCH (PATCH-047): the provider-scoped usage block above blanks ``provider``\n"
    "        # (and strips the model's family prefix) whenever the turn has no card channel to name.\n"
    "        # This dict is spread into the turn result, and ``agent.error_surface`` needs the\n"
    "        # failing provider to offer the sign-in / update-key action on the TUI and desktop\n"
    "        # paths, so restore what the agent actually ran with where the hook left none. Feishu\n"
    "        # is excluded: there the card footer owns that pair.\n"
    "        _patch_identity_platform = str(getattr(\n"
    "            getattr(ctx.source, \"platform\", None), \"value\",\n"
    "            getattr(ctx.source, \"platform\", None))).lower()\n"
    "        if _patch_identity_platform != \"feishu\" and not usage.get(\"provider\"):\n"
    "            usage[\"provider\"] = getattr(agent, \"provider\", None) if agent else None\n"
    "            usage[\"model\"] = (getattr(agent, \"model\", None) if agent else None) or usage.get(\"model\")\n"
)
PATCH_007_LINES = (
    "        # PATCH-007: cache fields + rolling per-call history for the Feishu card's cache-rate footer.\n"
    "        # Upstream already projects input_tokens/output_tokens (prompt/completion semantics), so only\n"
    "        # the fields it does not provide are added here. The card's PROVIDER_USAGE hook block (HFC\n"
    "        # render) sits above; both are independent, so this survives a hook re-render.\n"
    '        usage["cache_read_tokens"] = getattr(agent, "session_cache_read_tokens", 0)\n'
    '        usage["cache_write_tokens"] = getattr(agent, "session_cache_write_tokens", 0)\n'
    '        usage["prompt_tokens"] = getattr(agent, "session_prompt_tokens", 0)\n'
    '        usage["cache_history"] = [\n'
    "            [int(prompt), int(cache)] for prompt, cache in (getattr(agent, \"_api_cache_history\", None) or ())\n"
    "        ]\n"
)
PATCH_BYTES = PATCH_047_LINES.encode() + PATCH_007_LINES.encode()
PENDING = topology.local_cohort_0235_pending()


def _tag_bytes(root: Path, name: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), "show", f"{TAG}:{name}"])


def _has_patch_carrier(root: Path) -> bool:
    """A genuine v0.23.5 subject: both documented blocks, and the tag in history."""
    target = root / TARGET
    if not target.is_file():
        return False
    try:
        data = target.read_bytes()
        if HOOK_MARKER in data and (root / BAK).is_file():
            data = (root / BAK).read_bytes()
    except OSError:
        return False
    if PATCH_047_LINES.encode() not in data or PATCH_007_LINES.encode() not in data:
        return False
    return carries_pinned_tag(root) or _carries_0235(root)


def _carries_0235(root: Path) -> bool:
    if not (root / ".git").exists():
        return True
    result = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", TAG, "HEAD"],
        capture_output=True, check=False,
    )
    return result.returncode == 0


def _root() -> Path:
    checked = candidates(__file__, _has_patch_carrier)
    qualifying = [candidate for candidate in checked if _has_patch_carrier(candidate)]
    tried = ", ".join(str(path) for path in checked) or "(none)"
    if len(qualifying) == 1:
        return qualifying[0]
    if len(qualifying) > 1:
        pytest.skip(
            "several checkouts could be the target ("
            f"{', '.join(str(path) for path in qualifying)}); set {ENV} to the one to test."
        )
    if named():
        pytest.fail(
            f"{ENV} (or another explicit target) does not name a {TAG} checkout carrying "
            f"PATCH-047; tried: {tried}. A named target never falls through to another checkout."
        )
    pytest.skip(f"no {TAG} checkout carrying PATCH-047 was found (tried: {tried}). Set {ENV}.")


def _target_is_rendered(root: Path) -> bool:
    return HOOK_MARKER in (root / TARGET).read_bytes()


def _clean_local(root: Path) -> bytes:
    if _target_is_rendered(root):
        return (root / BAK).read_bytes()
    return (root / TARGET).read_bytes()


def _clean_set(root: Path) -> dict[str, bytes]:
    originals = {name: _tag_bytes(root, name) for name in topology.EXPECTED_RENDERED_HASHES_0235}
    originals[TARGET] = _clean_local(root)
    return originals


def _render(originals: dict[str, bytes], root: Path) -> dict[str, bytes]:
    return decomposed_ownership.render(
        originals, peer_sources=read_peer_contract_sources(root),
    )


def _installed_tree(destination: Path, root: Path, originals: dict[str, bytes]) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    rendered = _render(originals, root)
    for name, clean in originals.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rendered[name])
        (destination / (name + ".hermes_feishu_card.bak")).write_bytes(clean)
    for module in topology.SOURCE_HASHES_0235:
        relative = module.replace(".", "/") + ".py"
        if relative not in originals:
            path = destination / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_tag_bytes(root, relative))
    for name in DECOMPOSED_PEER_SOURCES:
        source = root / name
        if source.is_file():
            peer = destination / name
            peer.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, peer)
    return destination


def _closure_tree(destination: Path, root: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    for module in topology.SOURCE_HASHES_0235:
        relative = module.replace(".", "/") + ".py"
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, path)
        backup = root / (relative + ".hermes_feishu_card.bak")
        if backup.is_file():
            shutil.copy2(backup, destination / (relative + ".hermes_feishu_card.bak"))
    return destination


def test_local_0235_cohort_differs_from_upstream_in_exactly_one_file():
    assert set(topology.LOCAL_SOURCE_HASHES_0235) == set(topology.SOURCE_HASHES_0235)
    assert set(topology.LOCAL_EXPECTED_RENDERED_HASHES_0235) == set(topology.EXPECTED_RENDERED_HASHES_0235)
    changed_clean = {
        name for name, digest in topology.LOCAL_SOURCE_HASHES_0235.items()
        if digest != topology.SOURCE_HASHES_0235[name]
    }
    changed_rendered = {
        name for name, digest in topology.LOCAL_EXPECTED_RENDERED_HASHES_0235.items()
        if digest != topology.EXPECTED_RENDERED_HASHES_0235[name]
    }
    assert changed_clean == {MODULE}
    assert changed_rendered == {TARGET}
    assert not PENDING, f"unmeasured cohort entries: {PENDING}"


def test_clean_bytes_are_the_tag_plus_the_documented_blocks():
    root = _root()
    tag_bytes = _tag_bytes(root, TARGET)
    local_bytes = _clean_local(root)
    assert local_bytes != tag_bytes
    assert PATCH_BYTES in local_bytes
    assert local_bytes.replace(PATCH_BYTES, b"", 1) == tag_bytes
    assert sha256(local_bytes).hexdigest() == topology.LOCAL_SOURCE_HASHES_0235[MODULE]


def test_rendered_bytes_are_the_published_render_of_those_originals():
    root = _root()
    originals = _clean_set(root)
    rendered = _render(originals, root)
    assert sha256(rendered[TARGET]).hexdigest() == (
        topology.LOCAL_EXPECTED_RENDERED_HASHES_0235[TARGET]
    )
    assert decomposed_ownership._remove_target(TARGET, rendered[TARGET]) == originals[TARGET]
    if _target_is_rendered(root):
        assert rendered[TARGET] == (root / TARGET).read_bytes()


def test_upstream_0235_pair_is_still_accepted(tmp_path):
    root = _root()
    upstream = {name: _tag_bytes(root, name) for name in topology.EXPECTED_RENDERED_HASHES_0235}
    tree = _installed_tree(tmp_path / "upstream", root, upstream)
    assert topology.source_bytes_0235(tree) is not None


def test_local_0235_pair_is_accepted_on_the_candidate_tree():
    assert topology.source_bytes_0235(_root()) is not None


def test_extra_line_in_the_patched_file_fails_closed(tmp_path):
    root = _root()
    tree = _closure_tree(tmp_path / "stray", root)
    path = tree / TARGET
    path.write_text(path.read_text() + "\n# stray local edit\n")
    assert topology.source_bytes_0235(tree) is None


def test_dropped_patch047_block_fails_closed(tmp_path):
    root = _root()
    tree = _closure_tree(tmp_path / "dropped", root)
    path = tree / TARGET
    data = path.read_bytes()
    assert PATCH_047_LINES.encode() in data
    path.write_bytes(data.replace(PATCH_047_LINES.encode(), b"", 1))
    assert topology.source_bytes_0235(tree) is None
