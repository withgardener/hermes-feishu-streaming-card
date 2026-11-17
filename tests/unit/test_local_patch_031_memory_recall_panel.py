"""PATCH-031 gate: a memory-recall notice belongs inside the 思考过程 panel.

The user's decision (LOCAL-PATCHES.md PATCH-031, HFC 5.0.2): when a turn produces nothing but a
memory-recall notice, that notice must be folded into the collapsible 思考过程 panel instead of
being laid out in the card body. Other notices (compaction, skill loading) keep their independent
placement — only ``memory-recall`` folds.

Measured on this tree (HFC 5.0.25, both the candidate and the pristine tag): the notice is
*routed* correctly — ``handle_status_from_hermes_locals`` classifies it, and it lands in the turn
card's timeline — but ``render._render_timeline_elements`` only opens the panel when the timeline
holds a reasoning/tool/subagent entry (``_TIMELINE_WORK_KINDS``), so a recall-only timeline renders
the notice standalone. The two ``xfail(strict=True)`` cases below carry that contract: they fail
while the fold is missing, and a strict xpass forces this marker to be removed once it is
restored (see LOCAL-PATCHES.md — the render half of PATCH-031 was lost in the 5.0.2 → 5.0.12 port
and is absent from the installed 5.0.13 package as well).

Everything is driven through the runtime's own event builder (``build_event``) and the sidecar's
own renderer (``CardSession.apply`` + ``render_card``); no network, no listener.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from hermes_feishu_card import hook_runtime
from hermes_feishu_card import render as render_module
from hermes_feishu_card.events import SidecarEvent
from hermes_feishu_card.session import CardSession

CHAT = "oc_recall"
ANCHOR = "om_recall_anchor"
RECALL = "🧠 Holographic — recalled 7 memories"
RECALL_RELEVANT = "🧠 OpenViking — recalled relevant memory"
COMPACTION = "正在总结较早的对话，完成后会继续当前任务。"


def _source() -> SimpleNamespace:
    return SimpleNamespace(platform="feishu", chat_id=CHAT, message_id=ANCHOR)


def _started() -> CardSession:
    session = CardSession(conversation_id=CHAT, message_id=ANCHOR, chat_id=CHAT)
    payload = hook_runtime.build_event(
        "message.started",
        {
            "source": _source(),
            "chat_id": CHAT,
            "message_id": ANCHOR,
            "conversation_id": CHAT,
        },
    )
    assert payload is not None
    assert session.apply(SidecarEvent.from_dict(payload)) is True
    return session


def _notice(
    local_vars_extra: dict | None = None,
    *,
    title: str,
    kind: str,
    content: str,
    notice_id: str,
) -> dict:
    payload = hook_runtime.build_event(
        "system.notice",
        {
            "source": _source(),
            "chat_id": CHAT,
            "message_id": ANCHOR,
            "conversation_id": CHAT,
            "_hfc_notice_title": title,
            "_hfc_notice_level": "info",
            "_hfc_notice_kind": kind,
            "_hfc_notice_id": notice_id,
            "_hfc_notice_scope": "session",
            "_hfc_notice_terminal": False,
            "_hfc_notice_create_session": False,
            "display_status": "in_progress",
            "content": content,
            **(local_vars_extra or {}),
        },
    )
    assert payload is not None, "the runtime refused to build the notice payload"
    return payload


def _recall(session: CardSession, content: str = RECALL) -> dict:
    payload = _notice(
        title="记忆召回", kind="memory-recall", content=content, notice_id="memory-recall"
    )
    assert session.apply(SidecarEvent.from_dict(payload)) is True
    return payload


def _compaction(session: CardSession) -> dict:
    payload = _notice(
        title="正在压缩上下文",
        kind="context-compaction",
        content=COMPACTION,
        notice_id="context-compaction",
    )
    assert session.apply(SidecarEvent.from_dict(payload)) is True
    return payload


def _tool(session: CardSession) -> None:
    payload = hook_runtime.build_event(
        "tool.updated",
        {
            "source": _source(),
            "chat_id": CHAT,
            "message_id": ANCHOR,
            "conversation_id": CHAT,
            "tool_id": "t1",
            "name": "terminal",
            "status": "running",
            "detail": "ls",
        },
    )
    assert payload is not None
    assert session.apply(SidecarEvent.from_dict(payload)) is True


def _elements(card: dict) -> list[dict]:
    return list(card.get("body", {}).get("elements") or [])


def _panel(card: dict) -> dict | None:
    for element in _elements(card):
        if element.get("element_id") == "auxiliary_timeline":
            return element
    return None


def _outside_panel(card: dict) -> str:
    """Card text that is NOT inside the collapsible panel."""
    return json.dumps(
        [element for element in _elements(card) if element.get("element_id") != "auxiliary_timeline"],
        ensure_ascii=False,
    )


def test_the_recall_notice_is_classified_and_stays_session_scoped():
    """The routing half of PATCH-031 (PATCH-027's door) — must hold independently of the fold.

    A recall line is a session-scoped, non-terminal notice carrying the original wording, so the
    sidecar can attach it to the turn card. If this breaks, the fold below has nothing to fold.
    """
    emitted: list[dict] = []

    def fake_emit(local_vars, event_name="message.started", **_kwargs):
        payload = hook_runtime.build_event(event_name, local_vars)
        assert payload is not None
        emitted.append(payload)
        return True

    import hermes_feishu_card.hook_runtime as runtime

    original = runtime.emit_from_hermes_locals_threadsafe
    runtime.emit_from_hermes_locals_threadsafe = fake_emit
    try:
        handled = hook_runtime.handle_status_from_hermes_locals(
            {
                "source": _source(),
                "chat_id": CHAT,
                "message_id": ANCHOR,
                "conversation_id": CHAT,
            },
            event_type="lifecycle",
            message=RECALL,
        )
    finally:
        runtime.emit_from_hermes_locals_threadsafe = original

    assert handled is True
    assert len(emitted) == 1
    assert emitted[0]["event"] == "system.notice"
    data = emitted[0]["data"]
    assert data["title"] == "记忆召回"
    assert data["notice_kind"] == "memory-recall"
    assert data["notice_scope"] == "session"
    assert data["notice_terminal"] is False
    assert data["create_session"] is False
    assert data["content"] == RECALL


def test_recall_wording_variants_reach_the_same_notice():
    """The classifier's anchored templates: one memory, many memories, "relevant memory"."""
    for message in (RECALL, "🧠 Holographic — recalled 1 memory", RECALL_RELEVANT,
                    "🧠 Holographic — recalled 12 memories"):
        notice = hook_runtime._hfc_classify_status_callback_notice("lifecycle", message)
        assert notice is not None, message
        assert notice["notice_kind"] == "memory-recall", message


@pytest.mark.xfail(
    strict=True,
    reason=(
        "PATCH-031 render half missing: render.py opens the 思考过程 panel only when the timeline "
        "holds a reasoning/tool/subagent entry, so a recall-only turn renders the notice in the "
        "card body. Restore the fold (TimelineEntry.notice_kind + session pass-through + "
        "render panel condition) and delete this marker."
    ),
)
def test_recall_only_turn_folds_into_the_thinking_panel():
    """User contract: a recall-only turn shows the panel, with the notice inside it."""
    session = _started()
    _recall(session)
    card = render_module.render_card(session)

    panel = _panel(card)
    assert panel is not None, "a memory-recall-only turn must still offer the 思考过程 panel"
    assert "记忆召回" in json.dumps(panel, ensure_ascii=False)
    assert "记忆召回" not in _outside_panel(card), (
        "the recall notice must not also sit in the card body"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "PATCH-031 render half missing: with no work entries the panel is never opened, so a "
        "recall+compaction turn renders both notices in the card body and the recall cannot be "
        "folded. Delete this marker together with the fold's restoration."
    ),
)
def test_recall_opens_the_panel_and_the_compaction_notice_is_not_duplicated():
    """Mixed notices: the recall lands in the panel and the compaction notice appears once."""
    session = _started()
    _recall(session)
    _compaction(session)
    card = render_module.render_card(session)

    panel = _panel(card)
    assert panel is not None
    assert "记忆召回" in json.dumps(panel, ensure_ascii=False)
    # Once a panel exists every timeline notice is rendered inside it; what must not happen is a
    # second copy in the body.
    assert json.dumps(card, ensure_ascii=False).count("正在压缩上下文") == 1


def test_a_compaction_notice_alone_opens_no_panel():
    """Negative control: a non-recall notice must not create a panel named for thinking/tools."""
    session = _started()
    _compaction(session)
    card = render_module.render_card(session)

    assert _panel(card) is None
    assert "正在压缩上下文" in _outside_panel(card)


def test_recall_with_tool_work_shares_the_single_panel():
    """Existing behaviour that must survive the fold: work entries already open one panel."""
    session = _started()
    _recall(session)
    _tool(session)
    card = render_module.render_card(session)

    panel = _panel(card)
    assert panel is not None
    assert len([e for e in _elements(card) if e.get("element_id") == "auxiliary_timeline"]) == 1
    assert "记忆召回" in json.dumps(panel, ensure_ascii=False)
    assert "记忆召回" not in _outside_panel(card)
