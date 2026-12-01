"""PATCH-024 replacement gate: system notices reach Feishu as cards, not English text.

Replacement coverage for the nodes `tests/conftest.py::LAYOUT_DIVERGENCE` skips under
"PATCH-024 ...". Those nodes assert the upstream plain-text contract (⏳ heartbeat as text, a
`plain_text` restart line, concise background lines with a recall timer), so they can never pass
on a tree that carries the patch. This module asserts the LOCAL contract instead, at the same
doors the gateway uses, and renders the card the user actually sees.

Doors exercised — each one is a real call made by Hermes at runtime:

* ``FeishuAdapter.send`` pre-hook :func:`hook_runtime._hfc_send_with_native_command_result_card`
  — every fixed system line the gateway hands to the adapter (restart completion, the ⏳ family,
  concise background-process lines).
* :func:`hook_runtime.handle_status_from_hermes_locals` — the status-callback door PATCH-016 used
  to short-circuit (PATCH-016 is retired: compaction is a card notice now).
* :func:`notice_producers.notice_for_send` — the plain-text + recall-timer producer, which must
  leave exactly these lines to the card path and keep drain/shutdown behaviour untouched.

Payloads come from the runtime's own builder (``build_event``) and cards from the sidecar's own
renderer (``CardSession.apply`` + ``render.render_card``), so a regression in the card shape or
the notice scope fails here, not only a wording change.

Deliberate difference from pristine v5.0.25 (measured with an out-of-tree probe, both trees, same
interpreter): upstream classifies ⏳ heartbeat, the ♻️ online line and the concise background
lines as NOT system notices at all (they leave as plain text), the restart completion declares
``plain_text``, and the compaction *done* line is not classified. This deployment turns all of
those into cards; the assertions below pin that, and ``test_upstream_plain_text_contract_is_gone``
keeps the divergence explicit.

Isolation: no network at all. The event endpoint is monkeypatched on the same seam the runtime
uses, and the recall scheduler is captured — nothing here can reach a live sidecar.
"""
from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest

from hermes_feishu_card import hook_runtime, notice_producers
from hermes_feishu_card import render as render_module
from hermes_feishu_card.events import SidecarEvent
from hermes_feishu_card.session import CardSession

# HFC 5.0.32 carries Hermes v0.23.4's notice-ownership contract: a classified notice only
# becomes a card when a KNOWN producer sent it (``notice_producers.adapter_card_notice_source``
# matches the caller frame's module and function). The tests therefore send through a shim that
# stands in the real producer's frame, exactly as the gateway does.
_PRODUCER_FRAMES = {
    "heartbeat": ("gateway.run_turn_progress", "_send_status_text"),
    "gateway-restart": ("gateway.run_notifications_restart", "_deliver_restart_notification"),
    "background-process": ("gateway.run_notifications", "_send_watcher_message"),
}
_PRODUCER_SHIM = '''
async def {name}(adapter, chat_id, content, metadata=None, platform_name=None,
                 thread_id=None, message_text=None, source=None):
    """{doc}: one send through the wrapped adapter, exactly as the gateway does."""
    return await _hfc_send(adapter, chat_id, content, metadata=metadata)
'''
_PATCHER = None

HEARTBEAT_1 = "⏳ Working — 12s · running: terminal"
HEARTBEAT_2 = "⏳ Working — 26s · running: read_file"
HEARTBEAT_ZH = "⏳ 正在执行终端"
RESTARTED = "♻ Gateway restarted successfully. Your session continues."
ONLINE = "♻️ Gateway online — Hermes is back and ready."
RESTART_WAIT = "⏳ Gateway is restarting and is not accepting new work right now."
COMPACT_START = "Compacting context — summarizing earlier conversation so I can continue..."
COMPACT_DONE = "✓ Context compaction complete — continuing turn..."
CONCISE_OK = "✅ Background task finished — `pytest -q` (10s)"
CONCISE_OK_ZH = "✅ 后台任务已完成 — `pytest -q` (10s)"
CONCISE_FAIL = (
    "❌ Background task failed — `pytest -q` (10s). Last output:\n```\nboom\n```"
)
ANCHOR = "om_anchor"


class _Adapter:
    """Stands in for the Feishu adapter the patch wraps; records native text sends."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def _hfc_original_send(self, chat_id, content, reply_to=None, metadata=None):
        self.sent.append((chat_id, content))
        return SimpleNamespace(success=True, message_id="om_text", retryable=False)


class _Sidecar:
    """The sidecar event endpoint, reduced to the rules that decide what the user sees.

    ``server.py`` (the `session is None and event == "system.notice" and not independent`
    branch) answers `applied: False` for a session-scoped notice with no turn card, and the
    adapter then retries it as an independent card. ``turn_card`` models the other case: a turn
    card exists, so the notice is applied to it. ``down`` models an unreachable sidecar.
    """

    def __init__(self, *, turn_card: bool = False, down: bool = False) -> None:
        self.turn_card = turn_card
        self.down = down
        self.payloads: list[dict] = []

    async def post(self, url: str, payload: dict, timeout) -> dict:
        if self.down:
            raise ConnectionRefusedError("test isolation: no sidecar on this endpoint")
        self.payloads.append(payload)
        if payload.get("event") != "system.notice":
            return {"ok": True, "applied": True, "delivery": {"outcome": "accepted"}}
        independent = str(payload["data"].get("notice_scope") or "") == "independent"
        if not independent and not self.turn_card:
            return {"ok": True, "applied": False}
        return {"ok": True, "applied": True, "delivery": {"outcome": "accepted"}}


@pytest.fixture()
def gate(monkeypatch):
    """Wire the runtime's outbound seams to an in-process sidecar. Returns a factory."""

    def build(*, turn_card: bool = False, down: bool = False, card_allowed: bool = True):
        sidecar = _Sidecar(turn_card=turn_card, down=down)
        recalls: list[dict] = []
        monkeypatch.setattr(hook_runtime, "_post_json_ordered_response", sidecar.post)

        async def allow(chat_id, **_kwargs):
            return card_allowed

        async def record_recall(message_id, **kwargs):
            recalls.append({"message_id": message_id, **kwargs})
            return True

        monkeypatch.setattr(hook_runtime, "_hfc_direct_card_allowed_async", allow)
        monkeypatch.setattr(hook_runtime, "schedule_message_recall_async", record_recall)
        token = hook_runtime._HFC_FEISHU_NOTICE_CONTEXT.set(
            {
                "chat_id": "oc_test",
                "message_id": ANCHOR,
                "conversation_id": "oc_test",
                "thread_id": "",
                "profile_id": "default",
            }
        )
        return SimpleNamespace(
            sidecar=sidecar, recalls=recalls, token=token, teardown=_teardown(token)
        )

    return build


def _teardown(token):
    def run() -> None:
        hook_runtime._HFC_FEISHU_NOTICE_CONTEXT.reset(token)

    return run


def _open_turn_card(chat_id: str = "oc_test", anchor: str = ANCHOR) -> CardSession:
    """Create the turn card the gateway would already have open before the notice.

    Built through ``build_event`` on purpose: the runtime's per-turn sequence counter is what
    lets a later notice apply to this card, so faking a sequence here would test a fiction.
    Call this BEFORE sending the notice.
    """
    payload = hook_runtime.build_event(
        "message.started",
        {
            "source": SimpleNamespace(platform="feishu", chat_id=chat_id, message_id=anchor),
            "chat_id": chat_id,
            "message_id": anchor,
            "conversation_id": chat_id,
        },
    )
    assert payload is not None
    session = CardSession(conversation_id=chat_id, message_id=anchor, chat_id=chat_id)
    assert session.apply(SidecarEvent.from_dict(payload)) is True
    return session


def _rendered_card(payload: dict, *, session: CardSession | None = None) -> dict:
    """Render what the sidecar would send for this payload — the card the user sees."""
    if session is None:
        session = CardSession(
            conversation_id=payload["conversation_id"],
            message_id=payload["message_id"],
            chat_id=payload["chat_id"],
        )
    assert session.apply(SidecarEvent.from_dict(payload)) is True
    return render_module.render_card(session)


def _KIND_BY_TEXT(text: str) -> str | None:
    """The notice kind the runtime classifies this pinned line as."""
    notice = hook_runtime._hfc_classify_system_notice(text)
    return notice["notice_kind"] if notice else None


async def _send(adapter, text: str, *, kind: str | None = None):
    """Send one system line through the producer frame the gateway would use.

    Without a producer frame HFC 5.0.32's ownership gate (Hermes v0.23.4) downgrades the
    line to plain text — that contract is upstream's and is exercised by
    ``test_unowned_heartbeat_text_stays_plain``.
    """
    global _PATCHER
    frame = _PRODUCER_FRAMES.get(kind or "")
    if frame is None:
        return await hook_runtime._hfc_send_with_native_command_result_card(
            adapter, "oc_test", text
        )
    module_name, name = frame
    package, _sep, _tail = module_name.partition(".")
    root = sys.modules.get(package)
    if root is None:
        root = ModuleType(package)
        sys.modules[package] = root
    module = ModuleType(module_name)
    module.__dict__["__package__"] = package
    sys.modules[module_name] = module
    if _PATCHER is not None:
        _PATCHER.setitem(sys.modules, module_name, module)
        _PATCHER.setattr(root, _tail, module, raising=False)
    module.__dict__["_hfc_send"] = hook_runtime._hfc_send_with_native_command_result_card
    exec(compile(_PRODUCER_SHIM.format(name=name, doc=module_name), "<producer>", "exec"),
         module.__dict__)
    producer = module.__dict__[name]
    return await producer(
        adapter, "oc_test", text, metadata=None,
        platform_name="feishu", thread_id="", message_text=text, source=None,
    )


async def test_heartbeat_becomes_one_standalone_card_per_anchor(gate):
    """⏳ Working is a 「运行中」 notice card, and the same anchor keeps one card id.

    The heartbeat must stay one editable card per turn anchor (``notice_scope:
    independent``): core's in-place edits then update that card, and the sidecar's heartbeat
    recall can withdraw it. Two different tick texts on the same anchor must not stack two cards.
    """
    wiring = gate()
    try:
        adapter = _Adapter()
        first = await _send(adapter, HEARTBEAT_1, kind="heartbeat")
        second = await _send(adapter, HEARTBEAT_2, kind="heartbeat")

        assert first.success is True and second.success is True
        assert adapter.sent == [], "the heartbeat must never take the plain-text path"
        assert len(wiring.sidecar.payloads) == 2
        payloads = wiring.sidecar.payloads
        for payload in payloads:
            assert payload["event"] == "system.notice"
            assert payload["data"]["title"] == "运行中"
            assert payload["data"]["level"] == "info"
            assert payload["data"]["notice_kind"] == "heartbeat"
            assert payload["data"]["notice_scope"] == "independent"
            assert payload["data"]["delivery_kind"] == "notice"
            assert payload["data"]["notice_terminal"] is False
        # Stable per (chat, anchor): a later tick edits the same card instead of adding one.
        assert payloads[0]["message_id"] == payloads[1]["message_id"]
        # ...and the body carries this tick's wording, not a frozen copy.
        assert payloads[1]["data"]["content"] == HEARTBEAT_2

        card = _rendered_card(payloads[1])
        assert card["header"]["title"]["content"] == "运行中"
        assert card["header"]["template"] == "blue"
        body = {item.get("element_id"): item for item in card["body"]["elements"]}
        assert body["main_content"]["content"] == HEARTBEAT_2
    finally:
        wiring.teardown()


@pytest.mark.parametrize("text", [HEARTBEAT_ZH, "⏳ Working — 3s · running: terminal"])
async def test_heartbeat_family_is_classified_the_same_way(gate, text):
    wiring = gate()
    try:
        result = await _send(_Adapter(), text, kind=_KIND_BY_TEXT(text))
        assert result.success is True
        assert wiring.sidecar.payloads[0]["data"]["title"] == "运行中"
    finally:
        wiring.teardown()


async def test_restart_completion_rides_the_turn_card_and_never_sends_english_text(gate):
    """♻ restarted keeps the session card and turns the news into a Chinese notice entry."""
    wiring = gate(turn_card=True)
    try:
        session = _open_turn_card()
        adapter = _Adapter()
        result = await _send(adapter, RESTARTED, kind="gateway-restart")

        assert result.success is True
        assert adapter.sent == [], "the English restart line must not be sent as text"
        assert wiring.recalls == [], "no plain-text recall timer may be armed for a card"
        payload = wiring.sidecar.payloads[0]
        assert payload["data"]["title"] == "Gateway 重启完成"
        assert payload["data"]["level"] == "success"
        assert payload["data"]["notice_terminal"] is True
        assert payload["data"]["notice_scope"] == "session"

        card = _rendered_card(payload, session=session)
        rendered = str(card)
        assert "Gateway 重启完成" in rendered
        assert "restarted successfully" not in rendered
    finally:
        wiring.teardown()


@pytest.mark.parametrize("text", [ONLINE, "♻️ Gateway restarted successfully. Your session continues."])
async def test_restart_line_variants_share_the_one_card(gate, text):
    """The bare ♻ form, the ♻️ form and the home-channel online line are one card."""
    wiring = gate(turn_card=True)
    try:
        result = await _send(_Adapter(), text, kind=_KIND_BY_TEXT(text))
        assert result.success is True
        payload = wiring.sidecar.payloads[0]
        assert payload["data"]["title"] == "Gateway 重启完成"
        assert payload["data"]["notice_id"] == "gateway-restart-ready"
    finally:
        wiring.teardown()


async def test_restart_completion_without_a_turn_card_becomes_a_standalone_green_card(gate):
    """No turn card to attach to: the adapter retries as an independent card, still a card."""
    wiring = gate(turn_card=False)
    try:
        adapter = _Adapter()
        result = await _send(adapter, RESTARTED, kind="gateway-restart")

        assert result.success is True
        assert adapter.sent == []
        assert len(wiring.sidecar.payloads) == 2, "one session attempt, then the independent card"
        session_attempt, independent = wiring.sidecar.payloads
        assert session_attempt["data"]["notice_scope"] == "session"
        assert independent["data"]["notice_scope"] == "independent"
        assert independent["data"]["delivery_kind"] == "notice"

        card = _rendered_card(independent)
        assert card["header"]["title"]["content"] == "Gateway 重启完成"
        assert card["header"]["template"] == "green"
    finally:
        wiring.teardown()


async def test_restart_wait_notice_stays_the_orange_warning_card(gate):
    """Upstream behaviour this patch keeps: the "restarting" warning is a warning card."""
    wiring = gate(turn_card=True)
    try:
        session = _open_turn_card()
        adapter = _Adapter()
        result = await _send(adapter, RESTART_WAIT, kind="gateway-restart")

        assert result.success is True
        assert adapter.sent == []
        payload = wiring.sidecar.payloads[0]
        assert payload["data"]["title"] == "Gateway 正在重启"
        assert payload["data"]["level"] == "warning"

        card = _rendered_card(payload, session=session)
        assert "重启" in str(card)
    finally:
        wiring.teardown()


@pytest.mark.parametrize(
    "text,title,level,template,fragment",
    [
        (CONCISE_OK, "后台任务已完成", "success", "green", "`pytest -q` (10s)"),
        (CONCISE_OK_ZH, "后台任务已完成", "success", "green", "`pytest -q` (10s)"),
        (CONCISE_FAIL, "后台任务失败", "error", "red", "boom"),
    ],
)
async def test_concise_background_completion_is_its_own_card(
    gate, text, title, level, template, fragment
):
    """Each concise background-process completion is a separate card (never merged).

    The line arrives after its turn is over, so there is no turn card to fold it into: the
    adapter's session-scoped attempt is refused (`applied: false`) and the notice is retried
    as its own standalone card — that second payload is what the user sees.
    """
    wiring = gate()
    try:
        adapter = _Adapter()
        result = await _send(adapter, text, kind="background-process")

        assert result.success is True
        assert adapter.sent == []
        session_attempt, payload = wiring.sidecar.payloads
        assert session_attempt["data"]["notice_scope"] == "session"
        assert payload["data"]["notice_scope"] == "independent"
        assert payload["data"]["delivery_kind"] == "notice"
        assert payload["data"]["title"] == title
        assert payload["data"]["level"] == level
        assert payload["data"]["notice_kind"] == "background-process"
        assert payload["data"]["notice_terminal"] is True
        assert fragment in payload["data"]["content"]

        card = _rendered_card(payload)
        assert card["header"]["template"] == template
        assert card["header"]["title"]["content"] == title
        assert fragment in str(card)
    finally:
        wiring.teardown()


async def test_two_runs_of_the_same_command_do_not_share_a_card(gate):
    wiring = gate()
    try:
        await _send(_Adapter(), CONCISE_OK, kind="background-process")
        await _send(_Adapter(), CONCISE_OK, kind="background-process")
        ((_, first), (_, second)) = (
            (wiring.sidecar.payloads[0], wiring.sidecar.payloads[1]),
            (wiring.sidecar.payloads[2], wiring.sidecar.payloads[3]),
        )
        assert first["message_id"] != second["message_id"]
        assert first["data"]["notice_id"] != second["data"]["notice_id"]
    finally:
        wiring.teardown()


@pytest.mark.parametrize(
    "event_type,message,title",
    [
        ("context", COMPACT_START, "正在压缩上下文"),
        ("lifecycle", "🗜️ Compacting context — summarizing earlier conversation so I can continue...", "正在压缩上下文"),
        ("compacted", COMPACT_DONE, "上下文压缩完成"),
    ],
)
def test_compaction_status_callback_is_a_card_notice(monkeypatch, event_type, message, title):
    """The status-callback door: compaction becomes a notice on the card, not English text.

    PATCH-016 (retired) used to short-circuit this door for the "Compacting context" line;
    PATCH-024 lets it through, and the `✓ … compaction complete` line is classified too.
    """
    emitted: list[dict] = []

    def fake_emit(local_vars, event_name="message.started", **_kwargs):
        payload = hook_runtime.build_event(event_name, local_vars)
        assert payload is not None, "the status callback must build a real payload"
        emitted.append(payload)
        return True

    monkeypatch.setattr(hook_runtime, "emit_from_hermes_locals_threadsafe", fake_emit)

    handled = hook_runtime.handle_status_from_hermes_locals(
        {
            "source": SimpleNamespace(platform="feishu", chat_id="oc_test", message_id=ANCHOR),
            "chat_id": "oc_test",
            "message_id": ANCHOR,
            "conversation_id": "oc_test",
        },
        event_type=event_type,
        message=message,
    )

    assert handled is True
    assert len(emitted) == 1
    data = emitted[0]["data"]
    assert emitted[0]["event"] == "system.notice"
    assert data["title"] == title
    assert data["notice_kind"] == "context-compaction"
    # The card must be able to come into existence: this door is the turn's first event.
    assert data["create_session"] is True
    assert "Compacting context" not in data["content"]


def test_ordinary_answers_are_not_captured_by_the_notice_paths(monkeypatch):
    """Control: the classifier must not swallow a real reply that starts with an emoji.

    Scope note: PATCH-024 classifies the whole ⏳ family (the user's 「都改成卡片」 decision), so a
    reply that literally begins with ⏳ is intentionally shown as a 「运行中」 card with that text
    as its body — text preserved, presentation changed. The cases here are the ones the patch
    must NOT capture: a success line with a trailing explanation, and a success line followed by
    output, both of which are real answers.
    """
    emitted: list[dict] = []
    monkeypatch.setattr(
        hook_runtime,
        "emit_from_hermes_locals_threadsafe",
        lambda local_vars, event_name="message.started", **k: emitted.append(local_vars) or True,
    )
    for text in (
        "✅ Background task finished but needs attention",
        "✅ Background task finished\nFinal output:\nvaluable result",
    ):
        assert hook_runtime._hfc_classify_system_notice(text) is None
    assert (
        hook_runtime.handle_status_from_hermes_locals(
            {
                "source": SimpleNamespace(platform="feishu", chat_id="oc_test"),
                "chat_id": "oc_test",
            },
            event_type="lifecycle",
            message="✅ Background task finished but needs attention",
        )
        is False
    )
    assert emitted == []


async def test_notice_producers_leave_the_card_lines_to_the_card_path():
    """The plain-text producer must not claim restart/online/concise lines (nor arm a timer).

    Upstream, a live restart/watcher producer context is enough for `notice_for_send` to return
    a notice — which the send wrapper turns into plain text plus a recall timer. PATCH-024 narrows
    the producer so those lines reach the card path instead. Drain/shutdown warnings keep their
    upstream behaviour; this test only pins that the producer was narrowed, not disabled.
    """
    adapter = SimpleNamespace(_app_id="cli_fixture")
    runner = SimpleNamespace(adapters={"feishu": adapter}, _primary_profile_name="default")
    metadata = {"thread_id": ""}

    for text in (RESTARTED, ONLINE, CONCISE_OK):
        token = notice_producers._CONTEXT.set(
            {
                "producer": "watcher" if text is CONCISE_OK else "restart",
                "runner": runner,
                "chat": "oc_test",
                "thread": "",
                "text": text,
            }
        )
        try:
            assert notice_producers.notice_for_send(adapter, "oc_test", text, metadata) is None
        finally:
            notice_producers._CONTEXT.reset(token)


async def test_card_path_failure_falls_back_to_the_native_text(gate):
    """A chat pinned to native delivery must still get the notice, as text, exactly once."""
    wiring = gate(card_allowed=False)
    try:
        adapter = _Adapter()
        result = await _send(adapter, RESTARTED, kind="gateway-restart")

        assert result.success is True
        assert wiring.sidecar.payloads == [], "no card may be posted to a native chat"
        assert adapter.sent == [("oc_test", RESTARTED)]
    finally:
        wiring.teardown()


async def test_unreachable_sidecar_is_reported_as_uncertain_not_dropped(gate):
    """Sidecar down: the user is told delivery is unconfirmed instead of getting silence."""
    wiring = gate(down=True)
    try:
        adapter = _Adapter()
        result = await _send(adapter, HEARTBEAT_1, kind="heartbeat")

        assert result.success is True
        assert len(adapter.sent) == 1
        chat_id, text = adapter.sent[0]
        assert chat_id == "oc_test"
        assert text == hook_runtime._NOTICE_UNCERTAIN_WARNING
        assert "Working" not in text
    finally:
        wiring.teardown()


def test_upstream_plain_text_contract_is_gone():
    """Keep the divergence explicit: the upstream escape hatches must stay unusable here."""
    for text in (RESTARTED, ONLINE, HEARTBEAT_1, CONCISE_OK, CONCISE_FAIL):
        notice = hook_runtime._hfc_classify_system_notice(text)
        assert notice is not None, f"{text!r} must classify into a card notice"
        assert hook_runtime._hfc_notice_plain_text(notice) is None, (
            f"{text!r} must not declare a plain-text delivery"
        )
