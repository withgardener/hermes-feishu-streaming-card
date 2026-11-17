"""PATCH-038 gate: the footer must show the named channel (``OKHEMA/...``).

Retiring a patch requires verifying the *behaviour*, not the file's markers. PATCH-038 existed
because the gateway result dict moved into ``TurnRunner._run_sync_scoped`` and the provider-usage
capture silently stopped finding it, so the footer fell back from ``OKHEMA/CLAUDE/Sonnet-5.5`` to
``custom/CLAUDE/Sonnet-5.5``. The lesson recorded in LOCAL-PATCHES.md is explicit: testing
``effective_response_model()`` alone passes even when nothing calls it — only the rendered footer
proves the chain.

These tests therefore drive the whole path on a verbatim v0.23-era excerpt:

    installer render (``apply_gateway_fragment``) -> execute the rendered method -> the usage dict
    the gateway would carry -> ``hook_runtime._event_data("message.completed", ...)`` ->
    ``CardSession.apply`` -> ``render.render_card`` -> footer text

The production agent shape is not a guess: this host's main model is ``CODEX/GPT-6.1-Terra`` with
billing provider ``custom:okhema`` (``state.db`` ``session_model_usage``), the gateway normalises
``custom:okhema`` down to ``custom`` and keeps the pre-normalisation value in
``agent.requested_provider``. That is exactly the shape PATCH-002/PATCH-038 were written for.

Two further cases pin the boundaries the channel label must not cross: a route with no
``base:channel`` identity never grows one, and a channel wired to a different bucket is
ignored. ``provider_usage`` stays a declared anchor so a future move of the result dict
fails doctor/preflight instead of degrading the footer silently.

No network, no listener: every payload is built in-process.
"""
from __future__ import annotations

import textwrap
import types

import pytest

from hermes_feishu_card import hook_runtime
from hermes_feishu_card.events import SidecarEvent
from hermes_feishu_card.install import detect, patcher
from hermes_feishu_card.install.provider_route import (
    apply_provider_route_patch,
    remove_provider_route_patch,
)
from hermes_feishu_card.render import render_card
from hermes_feishu_card.session import CardSession
from hermes_feishu_card.session_store import SessionStore

# Verbatim shape of gateway/run_turn_runner.py::TurnRunner._run_sync_scoped (v0.22.5/v0.23.x):
# the result dict lives in the extracted body, reached through run_sync.
SCOPED_SOURCE = textwrap.dedent(
    '''
    _LEDGER_PASSTHROUGH_KEYS = ("session_id",)


    class TurnRunner:
        def run_sync(self):
            return self._run_sync_scoped()

        def _run_sync_scoped(self, ctx):
            result = {"final_response": "查完了：/var 占用 71%", "session_id": "s-1"}
            agent = ctx.agent_holder[0]
            has_comp = bool(agent) and hasattr(agent, "context_compressor")
            comp = agent.context_compressor if has_comp else None
            usage = {
                "last_prompt_tokens": getattr(comp, "last_prompt_tokens", 0) if has_comp else 0,
                "input_tokens": getattr(agent, "session_prompt_tokens", 0) if has_comp else 0,
                "output_tokens": getattr(agent, "session_completion_tokens", 0) if has_comp else 0,
                "model": getattr(agent, "model", None) if agent else None,
                "provider": getattr(agent, "provider", None) if agent else None,
                "context_length": (getattr(comp, "context_length", 0) or 0) if has_comp else 0,
                **{key: result.get(key) for key in _LEDGER_PASSTHROUGH_KEYS if key in result},
            }
            return usage
    '''
)

# The task preset's footer, as the sidecar renders it in production.
PROD_RENDER = dict(presentation="task", footer_fields=("duration", "model", "cache_rate", "context"))
MAIN_MODEL = "CODEX/GPT-6.1-Terra"


def _agent(**overrides):
    base = dict(
        model=MAIN_MODEL,
        provider="custom",
        requested_provider="custom:okhema",
        session_prompt_tokens=12000,
        session_completion_tokens=300,
        context_compressor=types.SimpleNamespace(
            last_prompt_tokens=12000, context_length=1000000
        ),
    )
    base.update(overrides)
    return types.SimpleNamespace(**base)


def _run_capture(source: str, agent, *, rendered: bool = True) -> dict:
    text = apply_provider_route_patch(source) if rendered else source
    namespace: dict = {}
    exec(compile(text, "<footer-route-probe>", "exec"), namespace)
    return namespace["TurnRunner"]()._run_sync_scoped(
        types.SimpleNamespace(agent_holder=[agent])
    )


def _footer(usage: dict) -> str:
    data = hook_runtime._event_data(
        "message.completed",
        {"agent_result": {"final_response": "查完了：/var 占用 71%", **usage}},
        None,
        None,
    )
    event = SidecarEvent.from_dict(
        {
            "schema_version": "1",
            "event": "message.completed",
            "conversation_id": "conv-1",
            "message_id": "msg-1",
            "chat_id": "chat-1",
            "platform": "feishu",
            "sequence": 3,
            "created_at": 1700000000.0,
            "data": data,
        }
    )
    session = CardSession(conversation_id="conv-1", message_id="msg-1", chat_id="chat-1")
    session.apply(event)
    card = render_card(session, **PROD_RENDER)
    for element in card.get("body", {}).get("elements") or []:
        if element.get("element_id") == "footer":
            return str(element.get("content") or "")
    return ""


# --- the installer side ----------------------------------------------------


SCOPED_MARKER_BEGIN = "# HERMES_FEISHU_CARD_PROVIDER_SCOPED_USAGE_BEGIN"


def test_the_scoped_result_builder_is_recognised():
    rendered = apply_provider_route_patch(SCOPED_SOURCE)

    assert rendered != SCOPED_SOURCE
    assert rendered.count(SCOPED_MARKER_BEGIN) == 1
    # The capture sits at the closing brace of the usage assignment it extends.
    lines = rendered.splitlines()
    index = next(i for i, line in enumerate(lines) if line.strip() == SCOPED_MARKER_BEGIN)
    assert lines[index - 1].strip() == "}"
    assert "effective_response_route" in rendered


def test_the_capture_is_rendered_once_and_is_reversible():
    rendered = patcher.apply_gateway_fragment(SCOPED_SOURCE, "gateway/run_turn_runner.py")

    assert rendered.count(SCOPED_MARKER_BEGIN) == 1
    assert "effective_response_route" in rendered
    assert remove_provider_route_patch(rendered) == SCOPED_SOURCE
    assert patcher.remove_patch(rendered) == SCOPED_SOURCE
    # The installer re-renders; a second render must be a no-op.
    assert patcher.apply_gateway_fragment(rendered, "gateway/run_turn_runner.py") == rendered


def test_a_drifted_result_shape_is_left_untouched_rather_than_guessed():
    drifted = SCOPED_SOURCE.replace(
        '"provider": getattr(agent, "provider", None) if agent else None,',
        '"provider": "unknown",',
        1,
    )

    assert apply_provider_route_patch(drifted) == drifted
    assert patcher.apply_gateway_fragment(drifted, "gateway/run_turn_runner.py") == drifted


# --- the footer, end to end ------------------------------------------------


@pytest.mark.parametrize(
    "agent",
    [
        _agent(),
        _agent(requested_provider=None, _provider_fallback_route=(MAIN_MODEL, "custom:okhema")),
    ],
    ids=["requested-provider", "fallback-route"],
)
def test_footer_shows_the_named_channel(agent):
    usage = _run_capture(SCOPED_SOURCE, agent)

    assert _footer(usage).startswith(f"OKHEMA/{MAIN_MODEL}")


def test_footer_keeps_a_route_the_gateway_already_qualified():
    """The one production-adjacent shape that survives: a coherent OKHEMA/OKHEMA pair."""
    usage = _run_capture(
        SCOPED_SOURCE,
        _agent(model=f"OKHEMA/{MAIN_MODEL}", provider="OKHEMA", requested_provider="custom:okhema"),
    )

    assert usage["model"] == f"OKHEMA/{MAIN_MODEL}"
    assert _footer(usage).startswith(f"OKHEMA/{MAIN_MODEL}")


def test_footer_leaves_a_builtin_provider_untouched():
    usage = _run_capture(
        SCOPED_SOURCE,
        _agent(model="gpt-5", provider="openrouter", requested_provider="openrouter"),
    )

    # A built-in route is already coherent: the capture keeps the (model, provider) pair as given
    # and the footer composes "provider/model".
    assert usage["model"] == "gpt-5"
    assert usage["provider"] == "openrouter"
    assert _footer(usage).startswith("openrouter/gpt-5")


def test_negative_control_without_the_capture_the_channel_is_gone():
    """Proves the footer assertion above is not vacuous.

    Rendering is what installs the resolver; without it the same turn shows the bare runtime
    bucket, which is the shape the 2026-10-30 incident started from.
    """
    usage = _run_capture(SCOPED_SOURCE, _agent(), rendered=False)

    assert usage["model"] == MAIN_MODEL
    footer = _footer(usage)
    assert footer.startswith(f"custom/{MAIN_MODEL}")
    assert "OKHEMA/" not in footer


@pytest.mark.parametrize(
    "agent",
    [
        _agent(requested_provider=None),
        _agent(requested_provider="custom"),
    ],
    ids=["no-requested-provider", "bucket-only-requested-provider"],
)
def test_footer_never_invents_a_channel(agent):
    """No ``base:channel`` identity means no channel — and none is fabricated.

    5.0.13 leaked the runtime bucket (``custom/CODEX/GPT-6.1-Terra``); showing a generic
    bucket is worse than showing the model alone, and inventing ``OKHEMA`` would be worse
    still, so the contract here is only "the model is named, no channel appears".
    """
    usage = _run_capture(SCOPED_SOURCE, agent)
    footer = _footer(usage)

    assert "OKHEMA" not in footer
    assert "custom/" not in footer
    assert MAIN_MODEL.split("/", 1)[1] in footer


def test_a_channel_wired_to_another_bucket_is_refused():
    """The channel must extend the runtime provider; a foreign identity cannot relabel it."""
    usage = _run_capture(SCOPED_SOURCE, _agent(requested_provider="antigravity:gemini"))
    footer = _footer(usage)

    assert "ANTIGRAVITY" not in footer
    assert "OKHEMA" not in footer
    assert MAIN_MODEL.split("/", 1)[1] in footer


def test_a_real_completion_event_survives_the_checkpoint_round_trip(tmp_path):
    """event -> CardSession -> SessionStore -> reload -> rendered footer.

    The sidecar renders from checkpoints after a restart, so the channel has to be part of
    the persisted session, not of the in-memory handoff only.
    """
    usage = _run_capture(SCOPED_SOURCE, _agent())
    data = hook_runtime._event_data(
        "message.completed",
        {"agent_result": {"final_response": "查完了：/var 占用 71%", **usage}},
        None,
        None,
    )
    session = CardSession(conversation_id="conv-1", message_id="msg-1", chat_id="chat-1")
    session.apply(
        SidecarEvent.from_dict(
            {
                "schema_version": "1",
                "event": "message.completed",
                "conversation_id": "conv-1",
                "message_id": "msg-1",
                "chat_id": "chat-1",
                "platform": "feishu",
                "sequence": 3,
                "created_at": 1700000000.0,
                "data": data,
            }
        )
    )

    store = SessionStore(tmp_path)
    store.save("conv-1", session, "msg-1", "bot-1", "", {}, "probe-client")
    records = store.load()

    assert records, "checkpoint was not readable back"
    card = render_card(records[0]["session"], **PROD_RENDER)
    footer = next(
        str(element.get("content") or "")
        for element in card.get("body", {}).get("elements") or []
        if element.get("element_id") == "footer"
    )
    assert footer.startswith(f"OKHEMA/{MAIN_MODEL}")


# --- the anchor (PATCH-038's loud-failure half) -----------------------------


def test_the_provider_usage_anchor_is_declared_for_doctor():
    assert patcher.DECOMPOSED_LAYOUT_MARKERS["provider_usage"] == SCOPED_MARKER_BEGIN


def test_a_tree_without_the_result_dict_reports_the_anchor_without_refusing_the_layout():
    """Visible and singular, but not a hard layout gate (mirrors the 5.0.13 contract).

    A minimal source set has no gateway result dict, so the capture cannot be placed there.
    ``hermes-preflight`` rejects any anchor that is not ``True``; that is where the loud
    failure belongs, not in the install gate.
    """
    capabilities, locations, error = detect._detect_layout_capabilities(
        {"gateway/run_turn_runner.py": "class TurnRunner:\n    pass\n"},
        "",
        "cron/scheduler.py",
    )

    assert capabilities["provider_usage"] is False
    assert locations["provider_usage"] == ()
    assert "provider_usage" not in (error or "")


def test_a_moved_result_dict_loses_the_capture_the_anchor_declares():
    drifted = SCOPED_SOURCE.replace(
        '"provider": getattr(agent, "provider", None) if agent else None,',
        '"provider": "unknown",',
        1,
    )

    assert SCOPED_MARKER_BEGIN not in apply_provider_route_patch(drifted)
    assert "provider_usage" in patcher.DECOMPOSED_LAYOUT_MARKERS

