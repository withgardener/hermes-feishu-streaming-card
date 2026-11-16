"""Target discovery for the local-patch gates -- explicit, or unambiguous only.

The gates compare this deployment's patched Hermes checkout against pinned
bytes, so the checkout they consume must be the tree somebody meant:

* A NAMED target (``HFC_PATCH042_HERMES_ROOT`` / ``HFC_PATCH043_HERMES_ROOT`` /
  ``HERMES_DIR`` / ``HFC_HERMES_DIR`` / ``HERMES_AGENT_ROOT``) is authoritative.
  If it does not qualify, the caller FAILS; it never falls back to another tree.
* With nothing named, this repo's siblings are scanned. No directory name is
  pinned, so a stage that moved is still found, but the answer must be unique.
* The live production checkout is never an implicit candidate -- both the
  env-derived home and the passwd home are excluded -- because a verdict about
  production is exactly what a stale stage path used to produce by accident.
* A git checkout that does not carry ``v0.23.4`` in its history is not a
  candidate: a stale sibling keeps the tag object, so tag existence alone says
  nothing about the tree.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
from typing import Callable, Iterable

PINNED_TAG = "v0.23.4"
EXPLICIT_ENVS = (
    "HFC_PATCH042_HERMES_ROOT",
    "HFC_PATCH043_HERMES_ROOT",
    "HERMES_DIR",
    "HFC_HERMES_DIR",
    "HERMES_AGENT_ROOT",
)

Qualifies = Callable[[Path], bool]


def named() -> list[Path]:
    """Targets a caller named, in preference order. Empty when none was named."""
    seen: list[Path] = []
    for name in EXPLICIT_ENVS:
        value = os.environ.get(name, "").strip()
        if value:
            candidate = Path(value).expanduser()
            if candidate not in seen:
                seen.append(candidate)
    return seen


def production_trees() -> set[Path]:
    """The live checkouts that must never be picked by accident."""
    homes = {Path.home()}
    hermes_home = os.environ.get("HERMES_HOME", "").strip()
    if hermes_home:
        homes.add(Path(hermes_home).expanduser().parent)
    try:
        import pwd

        homes.add(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except (ImportError, KeyError, OSError):
        pass
    return {(home / ".hermes" / "hermes-agent").resolve() for home in homes}


def carries_pinned_tag(root: Path) -> bool:
    """Whether a git checkout's HEAD actually contains the pinned release.

    Non-git trees (``git archive`` materialisations) have no history to read and
    pass through: the gates' own byte assertions judge those.
    """
    root = Path(root)
    if not (root / ".git").exists():
        return True
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "merge-base", "--is-ancestor", PINNED_TAG, "HEAD"],
            capture_output=True, check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def siblings(repo_file: str, qualifies: Qualifies) -> list[Path]:
    """This repo's siblings that qualify, minus every production checkout."""
    stage = Path(repo_file).resolve().parents[2].parent
    try:
        entries = sorted(stage.iterdir())
    except OSError:
        return []
    production = production_trees()
    found: list[Path] = []
    for entry in entries:
        try:
            if not entry.is_dir() or entry.resolve() in production:
                continue
        except OSError:
            continue
        if not qualifies(entry) or not carries_pinned_tag(entry):
            continue
        found.append(entry)
    return found


def candidates(repo_file: str, qualifies: Qualifies) -> list[Path]:
    """Named targets when present, else the qualifying siblings."""
    return named() or siblings(repo_file, qualifies)


def _describe(paths: Iterable[Path]) -> str:
    return ", ".join(str(path) for path in paths) or "(none)"
