#!/usr/bin/env python3
"""Hard gate for the local-patch suites this deployment depends on.

Why this exists: the PATCH-042 cohort tests and the PATCH-043 PM-selection
tests need a Hermes v0.23.4 checkout. When it was only read from an env var,
`pytest tests/unit` silently skipped both gates, so a drifted hash or a broken
PM gate could reach staging unproven. This runner pins the checkout, points the
sidecar client at a dead loopback port, gives the suite a private HOME, and
treats ANY skip, error or failure as a gate failure. It never opens a listener.

Exit codes: 0 = every selected test passed and none skipped; 1 = test
verdict failure; 2 = usage/environment problem (never silently skipped).

Usage:
  tools/local_patch_gate.py --hermes-root <candidate-checkout> \
      --fixed-tag-root <fixed-tag-src> [--scope full]

Both roots are REQUIRED: neither has a discovered default, so a moved stage can
never make this gate verify a different tree. `--hermes-root` must not be the
live production checkout (`~/.hermes/hermes-agent`); pass
`--allow-production-root` only when production itself is the subject.

`--fixed-tag-root` must be a checkout whose HEAD is the HFC fixed-tag source the
approval/clarify fixtures assert (3c27eb6234bf91b8ceee9e9071591b31e9b148cb).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NoReturn
import time

REPO = Path(__file__).resolve().parents[1]
HFC_FIXED_TAG_COMMIT = "3c27eb6234bf91b8ceee9e9071591b31e9b148cb"
DEAD_EVENT_URL = "http://127.0.0.1:9/events"
LIVE_SIDECAR_PORT = 8765
_PLATFORM_SKIP = re.compile(r"windows|macos|darwin|posix|platform|requires .*os", re.IGNORECASE)

CORE = (
    "tests/unit/test_local_patch_isolation.py",
    "tests/unit/test_local_patch_042_patch007_cohort.py",
    "tests/unit/test_local_patch_044_planned_enable.py",
    "tests/unit/test_runtime_python.py",
    "tests/unit/test_approval_tool_status.py",
    "tests/unit/test_clarify_timeout_status.py",
    "tests/unit/test_clarify_delivery_admission.py",
    "tests/unit/test_pm_dependency.py",
    "tests/unit/test_admission_completion_detection.py",
)
# --scope full adds the ownership/rebind files. On this host three nodes in
# them spin at ~100% CPU without ever failing, identically on the pristine tag
# tree (bounded -v runs pin them): hybrid_gateway_ownership::
# test_exact_historical_504_install_remains_inspectable_and_restorable,
# install_v3_transaction::test_inspect_fixed_tag_install_rejects_patched_source_drift
# and admission_completion_detection::
# test_detector_exposes_admission_limit_without_disabling_ordinary_delivery.
# Run full with a wall-clock bound, or deselect those three.
FULL = (
    "tests/unit/test_hybrid_gateway_ownership.py",
    "tests/unit/test_issue470_config_ownership.py",
    "tests/unit/test_legacy_rebind.py",
    "tests/unit/test_legacy_observed_rate.py",
    "tests/unit/test_plugin_turn_metrics.py",
    "tests/unit/test_install_v3_transaction.py",
    "tests/unit/test_native_hook_capabilities.py",
    "tests/unit/test_native_probe_diagnostics.py",
    "tests/unit/test_issue524_repair_rebind_chain.py",
)
def _die(message: str) -> "NoReturn":
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def _carries_patch_007(root: Path) -> bool:
    """The documented PATCH-007 block, in the file or its install backup."""
    marker = b'usage["cache_history"] = ['
    for name in ("gateway/run_turn_runner.py",
                 "gateway/run_turn_runner.py.hermes_feishu_card.bak"):
        try:
            if marker in (root / name).read_bytes():
                return True
        except OSError:
            continue
    return False


def _checkout(path: str | None, label: str, *, allow_production: bool = False) -> Path:
    if not path:
        _die(f"{label} is required (--{label.replace('_', '-')})")
    root = Path(path).expanduser().resolve()
    if label == "hermes_root":
        if not allow_production and root == (Path.home() / ".hermes" / "hermes-agent").resolve():
            _die(
                f"{root} is the live production checkout; point --hermes-root at "
                "the candidate to verify (pass --allow-production-root when "
                "production itself is the subject)"
            )
        missing = [name for name in (
            "gateway/run_turn_runner.py",
            "pm/environments.py",
        ) if not (root / name).is_file()]
        if missing:
            _die(f"{root} is not a patched v0.23.4 checkout (missing {missing})")
        # PATCH-007 sits outside every owned marker, so it is present both before
        # and after an install: the candidate is a checkout, not an install, and
        # does not have to carry the ``.hermes_feishu_card.bak`` set.
        if not _carries_patch_007(root):
            _die(f"{root} is not the PATCH-007 candidate (documented block absent)")
        try:
            subprocess.run(
                ["git", "-C", str(root), "cat-file", "-e", "v0.23.4^{commit}"],
                capture_output=True, check=True,
            )
        except (OSError, subprocess.SubprocessError):
            _die(f"{root} has no v0.23.4 tag object")
    else:
        try:
            head = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            _die(f"{root} is not a git checkout: {exc}")
        if head != HFC_FIXED_TAG_COMMIT:
            _die(
                f"{root} HEAD {head} != fixed-tag fixture commit "
                f"{HFC_FIXED_TAG_COMMIT}; the approval/clarify fixtures assert it"
            )
    return root


def _private_home(scratch: Path) -> tuple[Path, Path]:
    home = scratch / "home"
    hermes = home / ".hermes"
    hermes.mkdir(parents=True)
    (home / ".hermes_feishu_card").mkdir(mode=0o700)
    (hermes / "config.yaml").write_text("_config_version: 53\n", encoding="utf-8")
    os.chmod(hermes / "config.yaml", 0o600)
    return home, hermes


def _listener_snapshot() -> str:
    try:
        out = subprocess.run(
            ["ss", "-ltnH", f"sport = :{LIVE_SIDECAR_PORT}"],
            capture_output=True, text=True, check=False,
        ).stdout
    except OSError:
        return "unavailable"
    return "\n".join(sorted(out.splitlines()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hermes-root", default=os.environ.get("HFC_PATCH042_HERMES_ROOT"))
    parser.add_argument("--fixed-tag-root", default=os.environ.get("HFC_FIXED_TAG_SOURCE_ROOT"))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--scope", choices=("core", "full"), default="core")
    parser.add_argument("--allow-production-root", action="store_true",
                        help="permit --hermes-root to be the live production checkout")
    parser.add_argument("--keep-scratch", action="store_true")
    args = parser.parse_args(argv)

    hermes_root = _checkout(
        args.hermes_root, "hermes_root", allow_production=args.allow_production_root
    )
    fixed_root = _checkout(args.fixed_tag_root, "fixed_tag_root")
    python = Path(args.python).expanduser()
    if not python.is_file():
        _die(f"python {python} does not exist")

    files = list(CORE) + (list(FULL) if args.scope == "full" else [])
    missing = [name for name in files if not (REPO / name).is_file()]
    if missing:
        _die(f"missing test files: {missing}")

    before = _listener_snapshot()
    scratch = Path(tempfile.mkdtemp(prefix="hfc-local-patch-gate-"))
    home, hermes_home = _private_home(scratch)
    env = dict(os.environ)
    for key in (
        "HERMES_DIR", "HFC_HERMES_DIR", "HERMES_AGENT_ROOT", "HFC_CONFIG",
        "HFC_ENV_FILE", "VIRTUAL_ENV", "PYTHONPATH",
    ):
        env.pop(key, None)
    env.update({
        "HOME": str(home),
        "HFC_TEST_HOME": str(home),
        "HERMES_HOME": str(hermes_home),
        "TMPDIR": str(scratch / "tmp"),
        "HERMES_FEISHU_CARD_EVENT_URL": DEAD_EVENT_URL,
        "HERMES_DISABLE_LAZY_INSTALLS": "1",
        "HFC_FIXED_TAG_SOURCE_ROOT": str(fixed_root),
        "HFC_PATCH042_HERMES_ROOT": str(hermes_root),
        "HFC_PATCH043_HERMES_ROOT": str(hermes_root),
        "PYTHONPATH": str(REPO),
    })
    (scratch / "tmp").mkdir()
    command = [
        str(python), "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
        "-rs", *files,
    ]
    print("gate:", " ".join(command))
    print(f"gate: HOME={home} HERMES_HOME={hermes_home} event_url={DEAD_EVENT_URL}")
    started = time.time()
    result = subprocess.run(command, cwd=REPO, env=env, text=True, capture_output=True)
    elapsed = time.time() - started
    sys.stdout.write(result.stdout[-40000:])
    sys.stderr.write(result.stderr[-8000:])
    after = _listener_snapshot()
    if before != after:
        print(f"gate: FAIL listener on :{LIVE_SIDECAR_PORT} changed during the run", file=sys.stderr)
        print(f"gate: before={before!r} after={after!r}", file=sys.stderr)
        return 1
    tail = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
    counts = {"failed": 0, "passed": 0, "skipped": 0, "error": 0}
    for piece in re.findall(r"(\d+) (failed|passed|skipped|error|errors)", tail):
        key = "error" if piece[1].startswith("error") else piece[1]
        counts[key] = int(piece[0])
    # A skip is a failure UNLESS the test itself is platform-conditional; the
    # whole point of PATCH-042's complaint was a gate that skipped by default.
    skip_lines = [line for line in result.stdout.splitlines() if line.startswith("SKIPPED")]
    platform_skips = [line for line in skip_lines if _PLATFORM_SKIP.search(line)]
    unexpected_skips = [line for line in skip_lines if line not in platform_skips]
    counts["skipped_platform"] = counts["skipped"] if not unexpected_skips else 0
    verdict = {
        "ok": result.returncode == 0 and counts["failed"] == 0
              and counts["error"] == 0 and not unexpected_skips and counts["passed"] > 0,
        "returncode": result.returncode,
        "summary": tail,
        "counts": counts,
        "unexpected_skips": unexpected_skips,
        "seconds": round(elapsed, 1),
        "scope": args.scope,
        "hermes_root": str(hermes_root),
        "files": files,
    }
    print("gate:", json.dumps(verdict, ensure_ascii=False))
    if not args.keep_scratch:
        shutil.rmtree(scratch, ignore_errors=True)
    else:
        print(f"gate: scratch kept at {scratch}")
    if not verdict["ok"]:
        print("gate: FAIL (a skip is a failure: re-run with the pinned roots)", file=sys.stderr)
        return 1
    print("gate: PASS", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())