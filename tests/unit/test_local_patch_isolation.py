"""LOCAL PATCH (test isolation): pin what tests/conftest.py promises.

A previous run of this suite posted runtime ownership events to the production
sidecar (127.0.0.1:8765) because the client default was inherited; the sidecar
then reported readiness=degraded (runtime_owner_capacity_exceeded). These
assertions fail if the isolation block is removed or weakened, instead of the
production sidecar paying for it.
"""
from __future__ import annotations

import os
from pathlib import Path
import urllib.error
import urllib.request

import pytest


def test_event_client_targets_a_dead_loopback_port():
    assert os.environ["HERMES_FEISHU_CARD_EVENT_URL"] == "http://127.0.0.1:9/events"


def test_home_is_private():
    if os.environ.get("HFC_PRESERVE_HOME") == "1":
        pytest.skip("HFC_PRESERVE_HOME=1 opts into the operator's real home")
    assert os.environ.get("HOME") == str(Path.home())
    assert Path.home() != Path("/home/hermes")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8765/events",
    "http://localhost:8765/runtime/events",
    "http://[::1]:8765/events",
])
def test_live_sidecar_port_is_refused_even_when_a_test_sets_it(url):
    with pytest.raises(urllib.error.URLError, match="test isolation"):
        urllib.request.urlopen(url, timeout=1)


def test_live_sidecar_port_is_refused_for_request_objects():
    request = urllib.request.Request(
        "http://127.0.0.1:8765/runtime/events", data=b"{}",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.URLError, match="test isolation"):
        urllib.request.urlopen(request, timeout=1)
