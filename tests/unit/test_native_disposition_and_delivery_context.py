"""Safety gates for native-disposition fallback and delivery-context scoping.

Two failure modes decide whether a Feishu notice is lost or lands on the wrong policy:

1. **Native disposition.** When the sidecar/policy answers "deliver natively", the notice-card
   door must decline with ``delivery_disposition=native`` (the caller then sends the original
   text), and an unreachable policy endpoint must fail *closed* the same way. A door that posts
   anyway, raises, or reports success without a card would drop the message.
2. **Delivery context.** The policy query identifies the chat/profile from the task-local delivery
   context installed for the inbound event. If that context belongs to a *different* chat, or is
   invalid/foreign, the door must not borrow its ``profile_id``/``message_id``: otherwise a chat
   pinned to native delivery could be handed a policy decision made for another chat.

The measured gap (strict xfail below): ``_hfc_direct_policy_locals`` copies
``profile_id``/``message_id``/``conversation_id`` from the context without checking that its
``chat_id`` is the chat being sent to. ``_hfc_recall_plain_text_status_notice`` does check
(``tests/unit/test_issue326_boundaries.py``), the policy door does not.

No network, no listener: the policy fetch and the event POST are monkeypatched on the same seams
the runtime uses.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from hermes_feishu_card import hook_runtime as runtime

TARGET = "oc_target"
FOREIGN = {
    "chat_id": "oc_other",
    "profile_id": "secondary",
    "profile_invalid": False,
    "message_id": "om_other",
    "conversation_id": "oc_other",
    "thread_id": "",
}
MATCHING = {
    "chat_id": TARGET,
    "profile_id": "secondary",
    "profile_invalid": False,
    "message_id": "om_target",
    "conversation_id": TARGET,
    "thread_id": "",
}


def _locals_for(context: dict | None, chat_id: str = TARGET) -> dict:
    token = runtime._HFC_FEISHU_DELIVERY_CONTEXT.set(context) if context is not None else None
    try:
        return runtime._hfc_direct_policy_locals(chat_id)
    finally:
        if token is not None:
            runtime._HFC_FEISHU_DELIVERY_CONTEXT.reset(token)


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    runtime.reset_runtime_state()
    # The policy only has one answer in these tests: the sidecar is unreachable unless a test
    # patches the fetch itself.
    monkeypatch.setattr(
        runtime,
        "_post_json_ordered_response",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("no event may reach a sidecar in this module")
        ),
    )


# --- native disposition ---------------------------------------------------


async def test_policy_denial_declines_the_notice_card_as_native(monkeypatch):
    """The door reports ``delivery_disposition=native`` and posts nothing at all."""
    async def deny(*_args, **_kwargs) -> bool:
        return False

    monkeypatch.setattr(runtime, "_hfc_direct_card_allowed_async", deny)
    result = await runtime._hfc_send_system_notice_card(
        SimpleNamespace(), chat_id=TARGET, content="⏳ Working — 5s"
    )

    assert getattr(result, "success", False) is False
    assert getattr(result, "error", "") == "delivery_disposition=native"


def test_unreachable_policy_endpoint_fails_closed_to_native(monkeypatch):
    """A policy lookup that raises must not authorize a card (fail closed, not fail open)."""
    def explode(*_args, **_kwargs):
        raise ConnectionRefusedError("test isolation: no policy endpoint")

    monkeypatch.setattr(runtime, "_fetch_delivery_policy_sync", explode)

    result = asyncio.run(runtime._hfc_direct_card_allowed_async(TARGET))

    assert result is False


def test_invalid_profile_context_never_reaches_the_policy():
    """An invalid profile is a hard stop in the gate, before any fetch or card decision."""
    gate = runtime._policy_gate_sync(
        runtime.load_runtime_config(),
        {"platform": "feishu", "chat_id": TARGET, "_hfc_profile_invalid": True},
        "system.notice",
    )

    assert gate.card is False


# --- delivery context -----------------------------------------------------


def test_foreign_platform_installs_no_delivery_context():
    context = runtime._hfc_delivery_context_from_event(
        SimpleNamespace(source=SimpleNamespace(platform="slack", chat_id=TARGET))
    )

    assert context is None


def test_missing_chat_identity_installs_no_delivery_context():
    context = runtime._hfc_delivery_context_from_event(
        SimpleNamespace(source=SimpleNamespace(platform="feishu", chat_id=""))
    )

    assert context is None


def test_matching_context_keeps_its_profile():
    """Positive control: the guard must not strip a context that belongs to this chat."""
    locals_ = _locals_for(MATCHING)

    assert locals_["chat_id"] == TARGET
    assert locals_["profile_id"] == "secondary"
    assert locals_["_hfc_profile_invalid"] is False
    assert locals_["conversation_id"] == TARGET


def test_no_context_asks_the_default_profile():
    locals_ = _locals_for(None)

    assert locals_["chat_id"] == TARGET
    assert locals_["profile_id"] == ""
    assert locals_["_hfc_profile_invalid"] is False
    assert locals_["conversation_id"] == TARGET


@pytest.mark.xfail(
    strict=True,
    reason=(
        "_hfc_direct_policy_locals copies profile_id/message_id/conversation_id from the delivery "
        "context without checking context['chat_id'] == the chat being sent to, so a foreign "
        "context can drive another chat's policy decision (e.g. a chat pinned native could get a "
        "card decision made for the foreign profile). Add the chat-identity check (mark the "
        "context invalid, like the recall path does) and delete this marker."
    ),
)
def test_foreign_delivery_context_never_lends_its_profile_to_another_chat():
    locals_ = _locals_for(FOREIGN)

    assert locals_["chat_id"] == TARGET
    assert locals_["profile_id"] in {"", "default"}, locals_
    assert locals_["_hfc_profile_invalid"] is True
    assert locals_["message_id"] == ""
    assert locals_["conversation_id"] == TARGET


# --- helpers --------------------------------------------------------------

_ORIGINAL_ALLOWED = runtime._hfc_direct_card_allowed_async


async def _async_false(*_args, **_kwargs) -> bool:
    return False
