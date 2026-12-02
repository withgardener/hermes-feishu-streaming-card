"""LOCAL PATCH (PATCH-042): the single documented local admission cohort.

HFC 5.0.32 pins the whole admission closure of Hermes v0.23.4
(``SOURCE_HASHES_0234`` plus the published rendered set). This deployment's
Hermes branch carries PATCH-007: nine lines appended to TurnRunner's
provider-usage assembly in ``gateway/run_turn_runner.py``, OUTSIDE every
HFC-owned marker, so an install keeps them and ``remove_patch`` cannot strip
them. Both whole-file cohorts therefore miss by exactly that one file and
admission completion fails closed (``compatibility: partial``).

PATCH-042 accepts exactly one extra whole-file variant. These tests pin that
contract: only ``gateway.run_turn_runner`` may differ, the upstream pair keeps
working untouched, and any mixed or extra edit still fails closed.

GATE: the checkout is NAMED (``HFC_PATCH042_HERMES_ROOT`` / HERMES_DIR /
HFC_HERMES_DIR / HERMES_AGENT_ROOT), or, when nothing is named, discovered
unambiguously among this repo's siblings. A named target that is not a v0.23.4
checkout carrying PATCH-007 FAILS instead of falling through to something else,
and the production checkout (``$HOME/.hermes/hermes-agent``) is never an
implicit candidate: after a stage move the only way to test it is to name it.
For a hard gate that also refuses to skip, run ``tools/local_patch_gate.py``: it
pins the checkout, runs this file together with the PATCH-043 suite, and exits
non-zero on any skip, error or failure. Ambiguity is never resolved by guessing;
the skip names every candidate it saw.

The two digests are measured against the v0.23.4 candidate tree (branch
``hfc-integration-v0.23.4-hfc5.0.32-prod``): the clean form is the owner-removed
bytes (the candidate file itself before its first render), the rendered form is
the whole-file sha256 of the HFC 5.0.32 ``decomposed_ownership.render`` output.
The candidate is a checkout, not an install, so it carries no
``.hermes_feishu_card.bak`` set and no hook markers; the rendered half of the
contract is therefore exercised by rendering the pinned originals in memory and
materialising that install-shaped tree under ``tmp_path``. When the subject tree
does carry an install, the same assertions are also made against its on-disk
bytes.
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
from gate_targets import carries_pinned_tag, candidates, named, siblings

ENV = "HFC_PATCH042_HERMES_ROOT"
TAG = "v0.23.4"
TARGET = "gateway/run_turn_runner.py"
MODULE = "gateway.run_turn_runner"
BAK = TARGET + ".hermes_feishu_card.bak"
HOOK_MARKER = b"HERMES_FEISHU_CARD_"
PENDING = topology.local_cohort_pending()

# The documented patch, verbatim (the v0.23.4 variant: upstream already projects
# input_tokens/output_tokens, so only the fields it does not provide are added).
# Kept here so a drift in either side fails.
PATCH_LINES = (
    "        # PATCH-007: cache fields + rolling per-call history for the Feishu card's cache-rate footer.\n"
    "        # v0.23.4 upstream already projects input_tokens/output_tokens (prompt/completion semantics),\n"
    "        # so only the fields it does not provide are added here.\n"
    '        usage["cache_read_tokens"] = getattr(agent, "session_cache_read_tokens", 0)\n'
    '        usage["cache_write_tokens"] = getattr(agent, "session_cache_write_tokens", 0)\n'
    '        usage["prompt_tokens"] = getattr(agent, "session_prompt_tokens", 0)\n'
    '        usage["cache_history"] = [\n'
    "            [int(prompt), int(cache)] for prompt, cache in (getattr(agent, \"_api_cache_history\", None) or ())\n"
    "        ]\n"
)
PATCH_BYTES = PATCH_LINES.encode()


def _tag_bytes(root: Path, name: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), "show", f"{TAG}:{name}"])


def _target_is_rendered(root: Path) -> bool:
    return HOOK_MARKER in (root / TARGET).read_bytes()


def _clean_local(root: Path) -> bytes:
    """The documented local original: the pre-install file, else the install backup."""
    if _target_is_rendered(root):
        return (root / BAK).read_bytes()
    return (root / TARGET).read_bytes()


def _clean_set(root: Path) -> dict[str, bytes]:
    """The pinned clean originals of the whole closure, local variant included."""
    originals = {name: _tag_bytes(root, name) for name in topology.EXPECTED_RENDERED_HASHES_0234}
    originals[TARGET] = _clean_local(root)
    return originals


def _render(originals: dict[str, bytes], root: Path) -> dict[str, bytes]:
    """The installer's own render path, peers included (they anchor base.py)."""
    return decomposed_ownership.render(
        originals, peer_sources=read_peer_contract_sources(root),
    )


def _installed_tree(destination: Path, root: Path, originals: dict[str, bytes]) -> Path:
    """Materialise the install-shaped tree (rendered files + clean backups).

    The read-only contract peers are copied too: base.py's patch locations are
    anchored by them, so an install-shaped tree without them is not inspectable.
    """
    destination.mkdir(parents=True, exist_ok=True)
    rendered = _render(originals, root)
    for name, clean in originals.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rendered[name])
        (destination / (name + ".hermes_feishu_card.bak")).write_bytes(clean)
    # The rest of the closure is unmanaged and carried through unrendered.
    for module in topology.SOURCE_HASHES_0234:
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


def _named() -> list[Path]:
    return named()


def _siblings() -> list[Path]:
    """This repo's siblings that carry PATCH-007, minus production."""
    return siblings(__file__, _has_patch_carrier)


def _candidates() -> list[Path]:
    """Every checkout this deployment could mean, in preference order."""
    return candidates(__file__, _has_patch_carrier)


def _has_patch_carrier(root: Path) -> bool:
    """Cheap structural test: the pinned target really carries the documented block.

    PATCH-007 sits outside every owned marker, so the block is present in both
    the clean and the rendered state. A stock v0.23.4 tree, a checkout without
    the patch, or an unrelated branch does not qualify.
    """
    if not (root / TARGET).is_file():
        return False
    try:
        data = (root / TARGET).read_bytes()
        if PATCH_BYTES not in data and (root / BAK).is_file():
            data = (root / BAK).read_bytes()
    except OSError:
        return False
    if PATCH_BYTES not in data:
        return False
    return carries_pinned_tag(root)


def _is_v0234_checkout(root: Path) -> bool:
    return _has_patch_carrier(root)


def _is_0235_subject(root: Path) -> bool:
    """True for a v0.23.5 candidate: this file pins the v0.23.4 wording/digests."""
    target = root / TARGET
    if not target.is_file():
        return False
    try:
        data = target.read_bytes()
        if HOOK_MARKER in data and (root / BAK).is_file():
            data = (root / BAK).read_bytes()
    except OSError:
        return False
    return b"# LOCAL PATCH (PATCH-047)" in data


def _root() -> Path:
    """The named checkout, else the one unambiguous sibling. Never a production tree.

    A name that does not qualify FAILS: falling through to another checkout (the
    live one especially) would report a verdict about a tree nobody asked about.
    A v0.23.5 subject is skipped instead: the 0235 cohort has its own file.
    """
    checked = _candidates()
    qualifying = [candidate for candidate in checked if _is_v0234_checkout(candidate)]
    tried = ", ".join(str(path) for path in checked) or "(none)"
    if len(qualifying) == 1:
        return qualifying[0]
    if len(qualifying) > 1:
        pytest.skip(
            "several checkouts could be the target ("
            f"{', '.join(str(path) for path in qualifying)}); set {ENV} to the one "
            "to test. Guessing could silently verify the wrong tree."
        )
    if _named():
        if any(_is_0235_subject(candidate) for candidate in checked):
            pytest.skip(
                "subject is the v0.23.5 candidate; the 0235 cohort contract lives in "
                "test_local_patch_042_patch0235_cohort.py"
            )
        pytest.fail(
            f"{ENV} (or another explicit target) does not name a {TAG} checkout "
            f"carrying PATCH-007; tried: {tried}. A named target never falls "
            "through to another checkout."
        )
    pytest.skip(
        f"no {TAG} checkout carrying PATCH-007 was found among this repo's "
        f"siblings (tried: {tried}). Set {ENV}, or run the explicit gate: "
        "tools/local_patch_gate.py --hermes-root <checkout> (that gate fails "
        "instead of skipping)."
    )


def _closure_tree(destination: Path, root: Path) -> Path:
    """Copy just the closure files (plus any .bak set) so controls stay cheap."""
    destination.mkdir(parents=True, exist_ok=True)
    for module in topology.SOURCE_HASHES_0234:
        relative = module.replace(".", "/") + ".py"
        target_path = destination / relative
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, target_path)
        backup = root / (relative + ".hermes_feishu_card.bak")
        if backup.is_file():
            shutil.copy2(backup, destination / (relative + ".hermes_feishu_card.bak"))
    return destination


def test_local_cohort_differs_from_upstream_in_exactly_one_file():
    local_clean = topology.LOCAL_SOURCE_HASHES_0234
    local_rendered = topology.LOCAL_EXPECTED_RENDERED_HASHES_0234
    assert set(local_clean) == set(topology.SOURCE_HASHES_0234)
    assert set(local_rendered) == set(topology.EXPECTED_RENDERED_HASHES_0234)
    changed_clean = {
        name for name, digest in local_clean.items()
        if digest != topology.SOURCE_HASHES_0234[name]
    }
    changed_rendered = {
        name for name, digest in local_rendered.items()
        if digest != topology.EXPECTED_RENDERED_HASHES_0234[name]
    }
    assert changed_clean == {MODULE}
    assert changed_rendered == {TARGET}
    assert not PENDING, f"unmeasured cohort entries: {PENDING}"


def test_an_unmeasured_digest_still_refuses_the_tree(tmp_path, monkeypatch):
    """An emptied digest is a fail-closed state, never a wildcard."""
    root = _root()
    tree = _closure_tree(tmp_path / "pending", root)
    monkeypatch.setattr(
        topology, "LOCAL_SOURCE_HASHES_0234",
        {**topology.LOCAL_SOURCE_HASHES_0234, MODULE: ""},
    )
    assert topology.local_cohort_pending() == (MODULE,)
    assert topology.source_bytes_0234(tree) is None


def test_clean_bytes_are_the_tag_plus_the_documented_lines():
    root = _root()
    tag_bytes = _tag_bytes(root, TARGET)
    local_bytes = _clean_local(root)
    # The only difference is the documented block, inserted after the usage dict.
    assert local_bytes != tag_bytes
    assert PATCH_BYTES in local_bytes
    assert local_bytes.replace(PATCH_BYTES, b"") == tag_bytes
    assert sha256(local_bytes).hexdigest() == topology.LOCAL_SOURCE_HASHES_0234[MODULE]


def test_rendered_bytes_are_the_published_render_of_those_originals():
    root = _root()
    originals = _clean_set(root)
    rendered = _render(originals, root)
    assert sha256(rendered[TARGET]).hexdigest() == (
        topology.LOCAL_EXPECTED_RENDERED_HASHES_0234[TARGET]
    )
    # The install is reversible: owned removal reproduces the documented original.
    assert decomposed_ownership._remove_target(TARGET, rendered[TARGET]) == originals[TARGET]
    if _target_is_rendered(root):
        assert rendered[TARGET] == (root / TARGET).read_bytes()


def test_upstream_pair_is_still_accepted(tmp_path):
    """A stock v0.23.4 tree must keep passing through the original cohort."""
    root = _root()
    upstream = {name: _tag_bytes(root, name) for name in topology.EXPECTED_RENDERED_HASHES_0234}
    tree = _installed_tree(tmp_path / "upstream", root, upstream)
    assert topology.source_bytes_0234(tree) is not None


def test_local_pair_is_accepted_on_the_candidate_tree():
    """The pre-install candidate is the clean local variant, and it is admitted."""
    assert topology.source_bytes_0234(_root()) is not None


def test_local_pair_is_accepted_after_the_install_render(tmp_path):
    root = _root()
    tree = _installed_tree(tmp_path / "local", root, _clean_set(root))
    assert topology.source_bytes_0234(tree) is not None


def test_extra_line_in_the_patched_file_fails_closed(tmp_path):
    """An edit that is neither pinned form must be refused, not absorbed."""
    root = _root()
    tree = _closure_tree(tmp_path / "stray", root)
    path = tree / TARGET
    path.write_text(path.read_text() + "\n# stray local edit\n")
    assert topology.source_bytes_0234(tree) is None


def test_extra_line_in_another_closure_file_fails_closed(tmp_path):
    root = _root()
    tree = _closure_tree(tmp_path / "extra", root)
    path = tree / "gateway/run.py"
    path.write_text(path.read_text() + "\n# stray local edit\n")
    assert topology.source_bytes_0234(tree) is None


def test_extra_line_inside_the_install_render_fails_closed(tmp_path):
    root = _root()
    tree = _installed_tree(tmp_path / "stray-rendered", root, _clean_set(root))
    path = tree / TARGET
    path.write_bytes(path.read_bytes().replace(b"\n", b"\n# stray\n", 1))
    assert topology.source_bytes_0234(tree) is None


def test_every_target_is_the_published_render_of_the_backup_set(tmp_path):
    """The whole render set, not just run_turn_runner, must reproduce."""
    root = _root()
    tree = _installed_tree(tmp_path / "whole", root, _clean_set(root))
    targets = sorted(topology.LOCAL_EXPECTED_RENDERED_HASHES_0234)
    assert sorted(path.relative_to(tree).as_posix().removesuffix(".hermes_feishu_card.bak")
                  for path in tree.rglob("*.hermes_feishu_card.bak")) == targets
    for name in targets:
        digest = sha256((tree / name).read_bytes()).hexdigest()
        assert digest == topology.LOCAL_EXPECTED_RENDERED_HASHES_0234[name], name
    if _target_is_rendered(root):
        for name in targets:
            assert (tree / name).read_bytes() == (root / name).read_bytes(), name


def test_dropped_patch_block_fails_closed(tmp_path):
    """A partially stripped local block is neither pinned form (not a clean drop)."""
    root = _root()
    tree = _closure_tree(tmp_path / "dropped", root)
    installed = tree / TARGET
    data = installed.read_bytes()
    assert PATCH_BYTES in data
    # Remove one self-contained line of the nine, not the whole block: the whole
    # block removed is exactly the pristine upstream form, which the first
    # cohort must accept. The result here stays valid Python, so the rejection
    # is a byte-contract rejection, not a syntax error.
    line = '        usage["cache_read_tokens"] = getattr(agent, "session_cache_read_tokens", 0)\n'
    assert line.encode() in data
    installed.write_bytes(data.replace(line.encode(), b""))
    assert topology.source_bytes_0234(tree) is None


def test_incomplete_closure_fails_closed(tmp_path):
    """Every closure file or nothing: a missing member cannot pass either cohort."""
    root = _root()
    tree = _closure_tree(tmp_path / "partial", root)
    (tree / "gateway/run.py").unlink()
    assert topology.source_bytes_0234(tree) is None
