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

Both the env var and a repository sibling are searched, so a plain
``pytest tests/unit`` on this deployment really runs these assertions. For a
hard gate run ``tools/local_patch_gate.py``: it pins the checkout, runs this
file together with the PATCH-043 suite, and exits non-zero on any skip, error
or failure.

The two digests are measured against the v0.23.4 candidate tree, which is built
by a separate job. Until that tree exists the constants are empty on purpose
(``local_cohort_pending()``), the runtime path deliberately returns None (still
fail-closed, never guessed), and the byte-measuring tests below skip with the
reason recorded instead of asserting a fabricated hash.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest

from hermes_feishu_card import admission_topology_0226 as topology
from hermes_feishu_card.install import decomposed_ownership

ENV = "HFC_PATCH042_HERMES_ROOT"
TAG = "v0.23.4"
TARGET = "gateway/run_turn_runner.py"
MODULE = "gateway.run_turn_runner"
BAK = TARGET + ".hermes_feishu_card.bak"
PENDING = topology.local_cohort_pending()
PENDING_REASON = (
    "PATCH-042 cohort digests are not measured yet: "
    + ", ".join(PENDING)
    + f" -- recompute against the {TAG} candidate tree ("
    + "hermes_feishu_card/admission_topology_0226.py, LOCAL_SOURCE_HASHES_0234 / "
    + "LOCAL_EXPECTED_RENDERED_HASHES_0234)"
)
requires_measured = pytest.mark.skipif(bool(PENDING), reason=PENDING_REASON)

# The documented patch, verbatim. Kept here so a drift in either side fails.
PATCH_LINES = (
    "        # PATCH-007: expose cumulative token fields and rolling history for the Feishu cache-rate footer.\n"
    '        usage["input_tokens"] = getattr(agent, "session_input_tokens", 0)\n'
    '        usage["output_tokens"] = getattr(agent, "session_output_tokens", 0)\n'
    '        usage["cache_read_tokens"] = getattr(agent, "session_cache_read_tokens", 0)\n'
    '        usage["cache_write_tokens"] = getattr(agent, "session_cache_write_tokens", 0)\n'
    '        usage["prompt_tokens"] = getattr(agent, "session_prompt_tokens", 0)\n'
    '        usage["cache_history"] = [\n'
    "            [int(prompt), int(cache)] for prompt, cache in (getattr(agent, \"_api_cache_history\", None) or ())\n"
    "        ]\n"
)


def _candidates():
    """Every checkout this deployment could mean, in preference order."""
    seen: list[Path] = []
    names = (ENV, "HERMES_DIR", "HFC_HERMES_DIR", "HERMES_AGENT_ROOT")
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            seen.append(Path(value).expanduser())
    repo = Path(__file__).resolve().parents[2]
    for sibling in ("worktree-v0234", "hermes-agent", "sandbox-v0234"):
        seen.append(repo.parent / sibling)
    home = os.environ.get("HERMES_HOME", "").strip()
    if home:
        seen.append(Path(home).expanduser().parent / "hermes-agent")
    seen.append(Path.home() / ".hermes" / "hermes-agent")
    unique: list[Path] = []
    for candidate in seen:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def _is_v0234_checkout(root: Path) -> bool:
    if not (root / TARGET).is_file() or not (root / BAK).is_file():
        return False
    try:
        subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", TAG + "^{commit}"],
            check=True, capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def _root() -> Path:
    checked = _candidates()
    for candidate in checked:
        if _is_v0234_checkout(candidate):
            return candidate
    pytest.skip(
        f"no {TAG} checkout carrying PATCH-007 was found (tried: "
        f"{', '.join(str(path) for path in checked)}). Set {ENV}, or run the "
        "explicit gate: tools/local_patch_gate.py --hermes-root <checkout> "
        "(that gate fails instead of skipping)."
    )


def _closure_tree(destination: Path, root: Path) -> Path:
    """Copy just the closure files (plus the .bak set) so controls stay cheap."""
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


def test_pending_digests_keep_the_runtime_fail_closed():
    """An unmeasured cohort must never admit anything: empty digests are rejected."""
    if not PENDING:
        pytest.skip("cohort digests are measured; the pending guard is inert")
    assert PENDING == (MODULE, TARGET)
    # Both forms are still named in full -- the closure shape is what fails closed.
    assert set(topology.LOCAL_SOURCE_HASHES_0234) == set(topology.SOURCE_HASHES_0234)
    assert set(topology.LOCAL_EXPECTED_RENDERED_HASHES_0234) == set(
        topology.EXPECTED_RENDERED_HASHES_0234
    )


@requires_measured
def test_clean_bytes_are_the_tag_plus_the_documented_lines():
    root = _root()
    tag_bytes = subprocess.check_output(
        ["git", "-C", str(root), "show", TAG + ":" + TARGET]
    )
    local_bytes = (root / BAK).read_bytes()
    # The only difference is the documented block, inserted after the usage dict.
    assert local_bytes != tag_bytes
    assert PATCH_LINES.encode() in local_bytes
    assert local_bytes.replace(PATCH_LINES.encode(), b"") == tag_bytes
    assert sha256(local_bytes).hexdigest() == topology.LOCAL_SOURCE_HASHES_0234[MODULE]


@requires_measured
def test_rendered_bytes_are_the_published_render_of_those_originals():
    root = _root()
    targets = sorted(
        path.relative_to(root).as_posix().removesuffix(".hermes_feishu_card.bak")
        for path in root.rglob("*.hermes_feishu_card.bak")
        if not any(part.startswith(".") for part in path.relative_to(root).parts)
    )
    targets = [
        name for name in targets
        if (root / name).is_file() and name in topology.EXPECTED_RENDERED_HASHES_0234
    ]
    assert TARGET in targets
    originals = {name: (root / (name + ".hermes_feishu_card.bak")).read_bytes() for name in targets}
    rendered = decomposed_ownership.render(originals)
    assert rendered[TARGET] == (root / TARGET).read_bytes()
    assert sha256(rendered[TARGET]).hexdigest() == (
        topology.LOCAL_EXPECTED_RENDERED_HASHES_0234[TARGET]
    )


def test_upstream_pair_is_still_accepted(tmp_path):
    """A stock v0.23.4 tree must keep passing through the original cohort."""
    root = _root()
    tree = tmp_path / "upstream"
    tree.mkdir()
    targets = sorted(topology.EXPECTED_RENDERED_HASHES_0234)
    originals = {}
    for name in targets:
        originals[name] = subprocess.check_output(
            ["git", "-C", str(root), "show", TAG + ":" + name]
        )
    rendered = decomposed_ownership.render(originals)
    for module in topology.SOURCE_HASHES_0234:
        relative = module.replace(".", "/") + ".py"
        (tree / relative).parent.mkdir(parents=True, exist_ok=True)
        data = rendered.get(relative) or subprocess.check_output(
            ["git", "-C", str(root), "show", TAG + ":" + relative]
        )
        (tree / relative).write_bytes(data)
    for name, data in originals.items():
        (tree / (name + ".hermes_feishu_card.bak")).write_bytes(data)
    assert topology.source_bytes_0234(tree) is not None


@requires_measured
def test_local_pair_is_accepted(tmp_path):
    root = _root()
    tree = _closure_tree(tmp_path / "local", root)
    assert topology.source_bytes_0234(tree) is not None


@requires_measured
def test_extra_line_in_the_patched_file_fails_closed(tmp_path):
    """An edit that is neither pinned form must be refused, not absorbed."""
    root = _root()
    tree = _closure_tree(tmp_path / "stray", root)
    path = tree / TARGET
    path.write_text(path.read_text() + "\n# stray local edit\n")
    assert topology.source_bytes_0234(tree) is None


@requires_measured
def test_extra_line_in_another_closure_file_fails_closed(tmp_path):
    root = _root()
    tree = _closure_tree(tmp_path / "extra", root)
    path = tree / "gateway/run.py"
    path.write_text(path.read_text() + "\n# stray local edit\n")
    assert topology.source_bytes_0234(tree) is None


@requires_measured
def test_every_target_is_the_published_render_of_the_backup_set():
    """The whole render set, not just run_turn_runner, must reproduce."""
    root = _root()
    targets = sorted(topology.LOCAL_EXPECTED_RENDERED_HASHES_0234)
    originals = {
        name: (root / (name + ".hermes_feishu_card.bak")).read_bytes()
        for name in targets
    }
    rendered = decomposed_ownership.render(originals)
    assert sorted(rendered) == targets
    for name in targets:
        digest = sha256(rendered[name]).hexdigest()
        assert digest == topology.LOCAL_EXPECTED_RENDERED_HASHES_0234[name], name
        assert sha256((root / name).read_bytes()).hexdigest() == digest, name


@requires_measured
def test_dropped_patch_block_fails_closed(tmp_path):
    """A partially stripped local block is neither pinned form (not a clean drop)."""
    root = _root()
    tree = _closure_tree(tmp_path / "dropped", root)
    installed = tree / TARGET
    data = installed.read_bytes()
    assert PATCH_LINES.encode() in data
    # Remove one self-contained line of the nine, not the whole block: the whole
    # block removed is exactly the pristine upstream form, which the first
    # cohort must accept. The result here stays valid Python, so the rejection
    # is a byte-contract rejection, not a syntax error.
    line = '        usage["input_tokens"] = getattr(agent, "session_input_tokens", 0)\n'
    assert line.encode() in data
    installed.write_bytes(data.replace(line.encode(), b""))
    assert topology.source_bytes_0234(tree) is None


@requires_measured
def test_incomplete_closure_fails_closed(tmp_path):
    """Every closure file or nothing: a missing member cannot pass either cohort."""
    root = _root()
    tree = _closure_tree(tmp_path / "partial", root)
    (tree / "gateway/run.py").unlink()
    assert topology.source_bytes_0234(tree) is None
