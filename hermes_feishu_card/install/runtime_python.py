"""Read the same committed dependency selection as Hermes, in a child process."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


class PMRuntimeRefused(ValueError):
    """A PM checkout was found but its selected runtime cannot be verified."""


# LOCAL PATCH (PATCH-041): also report whether PM *recorded* a dependency
# selection, not just whether it resolves to a usable venv. `committed_venv`
# answers None both for "this is a pre-PM tree" and for "a venv row exists but
# names no environment"; only the first may keep the ordinary in-tree venv path.
# `pm.extras.venv_selection_recorded` is PM's own predicate for that row (0.23+)
# and raises on a damaged facts file, so a broken record cannot read as "no
# record". Older PM trees (0.22.6 has no such helper) get the same row read
# inline; both paths refuse an unreadable facts file instead of defaulting.
_PM_RUNTIME_PROBE = (
    "import sys,json\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from pathlib import Path\n"
    "from pm import environments as env\n"
    "root = Path(sys.argv[1])\n"
    "venv = env.committed_venv(root)\n"
    "recorded = venv is not None\n"
    "if not recorded:\n"
    "    try:\n"
    "        from pm.extras import venv_selection_recorded\n"
    "        recorded = venv_selection_recorded(root)\n"
    "    except ImportError:\n"
    "        facts = Path(env.runtime_facts_path(root))\n"
    "        try:\n"
    "            data = json.loads(facts.read_text(encoding='utf-8-sig'))\n"
    "        except FileNotFoundError:\n"
    "            data = None\n"
    "        if data is not None:\n"
    "            packages = data.get('packages') if isinstance(data, dict) else None\n"
    "            if not isinstance(packages, dict):\n"
    "                raise RuntimeError('dependency facts are unreadable')\n"
    "            recorded = packages.get('venv') is not None\n"
    "print(json.dumps({'venv': str(venv) if venv is not None else None,"
    " 'recorded': recorded}))\n"
)
_PM_RUNTIME_PROBE_TIMEOUT_SECONDS = 30.0


def pm_managed_runtime_python(
    root: Path, *, hermes_home: Path | None = None,
) -> Path | None:
    """None means no PM selection; broken selections never choose a stale venv."""
    if not (root / "pm" / "environments.py").is_file():
        return None
    env = None
    if hermes_home is not None:
        env = dict(os.environ, HERMES_HOME=str(hermes_home))
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", _PM_RUNTIME_PROBE, str(root)],
            capture_output=True, text=True, check=False,
            encoding="utf-8", errors="replace",
            timeout=_PM_RUNTIME_PROBE_TIMEOUT_SECONDS, env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PMRuntimeRefused("Hermes PM runtime selection probe failed") from exc
    if result.returncode != 0:
        raise PMRuntimeRefused("Hermes PM runtime selection probe failed")
    # LOCAL PATCH (PATCH-041): a recorded venv row that resolves to no usable
    # environment is a PM install we cannot verify, not a pre-PM tree. Falling
    # back to the checkout venv there installs into a tree PM has already
    # replaced (the 2026-10 ABI/import outage class), so refuse instead.
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        if not isinstance(payload, dict) or set(payload) != {"venv", "recorded"}:
            raise ValueError("invalid selection")
        value = payload["venv"]
        recorded = payload["recorded"]
        if not isinstance(recorded, bool):
            raise ValueError("invalid selection")
        if value is None:
            selected = None
        else:
            if (not isinstance(value, str) or not value
                    or "\x00" in value or not Path(value).is_absolute()):
                raise ValueError("invalid path")
            selected = Path(value)
    except (ValueError, IndexError, TypeError) as exc:
        raise PMRuntimeRefused("Hermes PM runtime selection is invalid") from exc
    if selected is None:
        if recorded:
            raise PMRuntimeRefused(
                "Hermes PM records a dependency selection with no usable environment"
            )
        return None
    venv = selected
    for candidate in (venv / "bin" / "python", venv / "bin" / "python3",
                      venv / "Scripts" / "python.exe"):
        try:
            if candidate.is_file():
                # Resolve the directory, not the executable symlink: Python must
                # retain the selected venv prefix, rather than use its base runtime.
                return candidate.parent.resolve(strict=True) / candidate.name
        except (OSError, RuntimeError):
            continue
    raise PMRuntimeRefused("Hermes PM selected runtime Python is missing")
