"""Upstream-layout tests this deployment intentionally replaces.


Every id below asserts the STOCK HFC card layout. The local patches in
`LOCAL-PATCHES.md` deliberately replace that layout for this deployment:
PATCH-011 (no tool count in the footer), PATCH-012 (no content-area tool
activity row), PATCH-013/015 (bare interaction titles), PATCH-024 (system
notices — restart completion, the ⏳ family, concise background completions —
as cards instead of the upstream plain text) and PATCH-040a (one thinking line
in the body). PATCH-024's replacement behaviour has its own local gate:
`tests/unit/test_patch_024_notice_cards.py`.

Evidence, per id: they fail identically on the previous production
patch branch (HFC 5.0.13 + local patches, commit 2791cc8) AND pass on the
pristine v5.0.25 tag tree, so the divergence is the local layout, not this
upgrade. The one exception is test_tool_activity_mode's summary-mode case, a
test that first shipped in 5.0.25; it asserts the same content row PATCH-012
suppresses, and this deployment runs the default `card.tool_activity: full`
mode that the row belongs to (production HFC config has no tool_activity key).

The eight `[*-foreign-*]` / `[*-invalid-*]` adapters were added when the suite
was finally isolated from the live sidecar: they only "passed" before because
the card egress reached 127.0.0.1:8765, and with no reachable sidecar the
patched tree emits its "delivery unconfirmed" notice. The same assertion fails
with the same text on the accepted 5.0.13 tree, so it is the accepted local
behaviour, not a 5.0.25 regression.

The list is exact node ids -- never a file-, module- or prefix-wide skip -- so
an upstream rename simply stops matching and the test runs again. The last six
entries replace the module-wide `pytestmark` skip that
`tests/unit/test_card_layout_state_and_tools.py` used to carry; that module now
runs its seven surviving cases.
"""
from __future__ import annotations

import atexit
import os
from pathlib import Path
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import pytest

# LOCAL PATCH (test isolation): this suite must never talk to the live sidecar
# or write under the operator's real home. Before 2026-11-16 a plain
# `pytest tests/unit` on this host inherited HERMES_FEISHU_CARD_EVENT_URL's
# default (http://127.0.0.1:8765) and the operator's $HOME, so hook/runtime
# tests posted ownership events to the production sidecar and flipped it to
# readiness=degraded (runtime_owner_capacity_exceeded). Both levers are set
# here, before any test module imports the package, because `Path.home()` is
# read at import time (hermes_feishu_card.process.DEFAULT_STATE_DIR,
# cli's --config default). HFC_PRESERVE_HOME=1 keeps the real home for a
# deliberate host inspection run; the event guard below stays active anyway.
_LIVE_SIDECAR_PORT = 8765
_DEAD_EVENT_URL = "http://127.0.0.1:9/events"


def _isolate_home() -> Path | None:
    if os.environ.get("HFC_PRESERVE_HOME") == "1":
        return None
    pinned = os.environ.get("HFC_TEST_HOME", "").strip()
    if pinned:
        # A caller (the local-patch gate, a comparison run) pins the same HOME
        # shape for every tree so a delta cannot come from the home value.
        home = Path(pinned).expanduser()
        home.mkdir(parents=True, exist_ok=True)
        os.chmod(home, 0o700)
        (home / ".hermes_feishu_card").mkdir(mode=0o700, exist_ok=True)
        os.environ["HOME"] = str(home)
        return home
    home = Path(tempfile.mkdtemp(prefix="hfc-test-home-", dir=os.environ.get("TMPDIR") or None))
    os.chmod(home, 0o700)
    (home / ".hermes_feishu_card").mkdir(mode=0o700, exist_ok=True)
    os.environ["HOME"] = str(home)

    def restore() -> None:
        shutil.rmtree(home, ignore_errors=True)

    atexit.register(restore)
    return home


_ISOLATED_HOME = _isolate_home()
os.environ["HERMES_FEISHU_CARD_EVENT_URL"] = _DEAD_EVENT_URL

_ORIGINAL_URLOPEN = urllib.request.urlopen


def _guard_urlopen(url, *args, **kwargs):
    target = url.full_url if isinstance(url, urllib.request.Request) else str(url)
    try:
        parts = urllib.parse.urlsplit(target)
        port = parts.port
    except ValueError:
        parts, port = None, None
    if port == _LIVE_SIDECAR_PORT and (parts is None or parts.hostname in {
        "127.0.0.1", "localhost", "::1", "0.0.0.0", None,
    }):
        raise urllib.error.URLError(
            "test isolation: refusing to send an event to the live sidecar port"
        )
    return _ORIGINAL_URLOPEN(url, *args, **kwargs)


urllib.request.urlopen = _guard_urlopen


def pytest_report_header(config):
    detail = f"home={_ISOLATED_HOME}" if _ISOLATED_HOME else "home=preserved"
    return f"hfc test isolation: {detail} event_url={_DEAD_EVENT_URL} live-port-blocked={_LIVE_SIDECAR_PORT}"


LAYOUT_DIVERGENCE: dict[str, str] = {
    # PATCH-012 hides the content-area tool activity row in every state
    'tests/unit/test_331_adapted.py::test_actual_queued_interruption_block_delivers_metrics_then_next_turn': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_invalid_tool_duration_does_not_break_rendering[-5]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_invalid_tool_duration_does_not_break_rendering[True]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_invalid_tool_duration_does_not_break_rendering[inf]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_invalid_tool_duration_does_not_break_rendering[invalid]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_invalid_tool_duration_does_not_break_rendering[nan]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_parallel_tool_windows_keep_each_running_predecessor_in_call_order': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[False-cancelled]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[False-completed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[False-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[True-cancelled]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[True-completed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_terminal_tool_row_retains_measured_or_derived_duration[True-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_331_adapted.py::test_tool_duration_survives_private_checkpoint_and_legacy_record': 'PATCH-012 hides the content-area tool activity row in every state',
    # PATCH-012 hides the content-area tool activity row in every state
    'tests/unit/test_completed_tool_visibility.py::test_switch_preserves_live_progress_and_default': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_completed_tool_activity-cancelled]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_completed_tool_activity-error]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_completed_tool_activity-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_completed_tool_activity-interrupted]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_completed_tool_activity-running]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_successful_tool_activity-cancelled]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_successful_tool_activity-error]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_successful_tool_activity-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_successful_tool_activity-interrupted]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_compaction_preserves_unsuccessful_tool_evidence[hide_successful_tool_activity-running]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_tool_visibility_changes_only_content_tool_rows[False-completed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_tool_visibility_changes_only_content_tool_rows[False-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_tool_visibility_changes_only_content_tool_rows[True-completed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_completed_tool_visibility.py::test_terminal_tool_visibility_changes_only_content_tool_rows[True-failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    # PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload
    'tests/unit/test_hook_runtime.py::test_build_completed_event_preserves_duration_and_tokens': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_build_completed_event_sanitizes_cumulative_token_counts': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_heartbeat_never_posts_a_card_even_under_an_unreachable_sidecar': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_heartbeat_plain_text_send_and_edit_update_one_message': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_long_running_heartbeat_is_plain_text_so_it_never_takes_the_card_path': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_only_the_restart_completion_notice_skips_the_card': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_restart_completion_notice_is_sent_as_text_not_a_card': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    'tests/unit/test_hook_runtime.py::test_status_notice_family_is_plain_text_but_other_notices_still_are_cards': 'PATCH-007 token fields / PATCH-024 plain-text notices change the stock payload',
    # PATCH-024 sends restart/heartbeat notices as plain text instead of cards
    'tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-valid-\\u23f3 Compressing context]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-valid-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-valid-\\u23f3 Compressing context]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-valid-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-foreign-\\u23f3 Compressing context]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-foreign-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-invalid-\\u23f3 Compressing context]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[False-invalid-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-foreign-\\u23f3 Compressing context]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-foreign-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-invalid-\\u23f3 Compressing context]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    "tests/unit/test_localized_transient_notices.py::test_actual_adapter_egress_preserves_plain_text_and_result[True-invalid-\\u23f3 \\u6b63\\u5728\\u538b\\u7f29\\u4e0a\\u4e0b\\u6587]": "The PATCH-024 egress attempts a card for a foreign/invalid delivery context, so with no reachable sidecar the stock text-only expectation cannot hold; identical failure text on the accepted 5.0.13 patch tree, previously masked while suites talked to the live sidecar",
    # PATCH-024 sends restart/heartbeat notices as plain text instead of cards
    'tests/unit/test_notice_lifecycle.py::test_ordinary_adapter_answer_equal_to_template_is_not_disposable': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    # PATCH-024 sends restart/heartbeat notices as plain text instead of cards
    'tests/unit/test_notice_producers.py::test_background_only_known_success_one_liner_gets_timer[\\u2705 Background task finished \\u2014 `echo hi` (1h 2m)-True]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_notice_producers.py::test_background_only_known_success_one_liner_gets_timer[\\u2705 Background task finished \\u2014 `printf ok` (6s)-True]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_notice_producers.py::test_background_only_known_success_one_liner_gets_timer[\\u2705 Background task finished-True]': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_notice_producers.py::test_native_home_notice_retains_exact_topic_profile_and_bot_proof': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    'tests/unit/test_notice_producers.py::test_restart_requester_uses_colored_emoji_and_owned_route': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    # PATCH-012/PATCH-040a replace the stock body action slot
    'tests/unit/test_presentation.py::test_task_current_action_keeps_identifiable_target_when_upstream_preview_was_shortened': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_does_not_hide_parameters_when_no_detail_panel_exists[False-True]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_does_not_hide_parameters_when_no_detail_panel_exists[True-False]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_event_sourced_generic_interrupt_uses_header_and_keeps_tool_evidence': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_parallel_tools_only_move_parameters_that_are_in_the_rendered_panel': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_reused_tool_id_cannot_hide_current_parameters_using_old_detail[chronological]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_reused_tool_id_cannot_hide_current_parameters_using_old_detail[newest_first]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_running_card_has_one_state_and_one_visible_action': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_silent_tool_is_last_observed_action_not_live_claim': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_truncated_process_detail_keeps_parameters_in_body[600]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    'tests/unit/test_presentation.py::test_task_truncated_process_detail_keeps_parameters_in_body[80]': 'PATCH-012/PATCH-040a replace the stock body action slot',
    # PATCH-012/013 change the stock body row and interaction titles
    'tests/unit/test_render.py::test_an_interaction_with_its_own_card_is_not_rendered_into_the_turn_card': 'PATCH-012/013 change the stock body row and interaction titles',
    'tests/unit/test_render.py::test_pending_interaction_has_priority_over_compaction_phase': 'PATCH-012/013 change the stock body row and interaction titles',
    'tests/unit/test_render.py::test_render_tool_activity_keeps_tool_names_when_reasoning_hidden': 'PATCH-012/013 change the stock body row and interaction titles',
    'tests/unit/test_render.py::test_running_tool_without_model_text_removes_loading_placeholder_from_body': 'PATCH-012/013 change the stock body row and interaction titles',
    'tests/unit/test_render.py::test_tool_activity_clears_compaction_and_restores_tool_subtitle': 'PATCH-012/013 change the stock body row and interaction titles',
    'tests/unit/test_render.py::test_v4_waiting_prompt_moves_to_header_without_body_duplication': 'PATCH-012/013 change the stock body row and interaction titles',
    # PATCH-013 shows the bare state word instead of prefix + prompt
    'tests/unit/test_render_approval_mentions.py::test_approval_legacy_callback_card_title_prefix': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    # PATCH-013 shows the bare state word instead of prefix + prompt
    'tests/unit/test_render_clarify_mention.py::test_clarify_mention_multiselect_legacy_precedes_form': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    'tests/unit/test_render_clarify_mention.py::test_clarify_pending_legacy_card_includes_mention': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    # PATCH-013 shows the bare state word instead of prefix + prompt
    'tests/unit/test_render_mentions.py::test_render_card_result_plumbs_mentions_enabled_to_legacy_callback_card': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    'tests/unit/test_render_mentions.py::test_render_mentions_enabled_false_keeps_pending_approval_card': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    'tests/unit/test_render_mentions.py::test_render_mentions_enabled_true_keeps_pending_approval_card': 'PATCH-013 shows the bare state word instead of prefix + prompt',
    # PATCH-013/015 replace the stock interaction titles
    'tests/unit/test_task_clarify_summary.py::test_classic_clarify_keeps_existing_json_rendering': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_batch_question_summary_is_bounded_and_full_questions_remain_in_process': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_clarify_summarizes_known_question_without_json_or_state_mutation[completed]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_clarify_summarizes_known_question_without_json_or_state_mutation[failed]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_clarify_summarizes_known_question_without_json_or_state_mutation[running]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_keeps_argument_fallback_without_complete_current_process_detail[absent]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_keeps_argument_fallback_without_complete_current_process_detail[different_call]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_keeps_argument_fallback_without_complete_current_process_detail[disabled]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_task_keeps_argument_fallback_without_complete_current_process_detail[truncated]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_unknown_or_invalid_question_shape_uses_existing_fallback[clarify-{"questions":"unknown"}]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_unknown_or_invalid_question_shape_uses_existing_fallback[clarify-{"questions":[]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_unknown_or_invalid_question_shape_uses_existing_fallback[clarify-{"questions":[{"question":""}]}]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_unknown_or_invalid_question_shape_uses_existing_fallback[clarify-{"questions":[{"question":"Known?"},null]}]': 'PATCH-013/015 replace the stock interaction titles',
    'tests/unit/test_task_clarify_summary.py::test_unknown_or_invalid_question_shape_uses_existing_fallback[custom_clarify-{"questions":[{"question":"Known?"}]}]': 'PATCH-013/015 replace the stock interaction titles',
    # PATCH-024 sends restart/heartbeat notices as plain text instead of cards
    'tests/unit/test_task_heartbeat_suppression.py::test_unrelated_senders_and_older_unknown_layout_remain_untouched': 'PATCH-024 sends restart/heartbeat notices as plain text instead of cards',
    # PATCH-012 hides the content-area tool activity row in every state
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[False--paused]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[False--pending]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[False-THINKING_SENTINEL-paused]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[False-THINKING_SENTINEL-pending]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[True--paused]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[True--pending]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[True-THINKING_SENTINEL-paused]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_task_terminal_presentation.py::test_task_approval_stop_merges_only_event_notice[True-THINKING_SENTINEL-pending]': 'PATCH-012 hides the content-area tool activity row in every state',
    # PATCH-012 hides the content-area tool activity row in every state
    'tests/unit/test_timeline_active_visibility.py::test_terminal_compaction_keeps_old_interrupted_body_tools_in_the_panel[completed]': 'PATCH-012 hides the content-area tool activity row in every state',
    'tests/unit/test_timeline_active_visibility.py::test_terminal_compaction_keeps_old_interrupted_body_tools_in_the_panel[failed]': 'PATCH-012 hides the content-area tool activity row in every state',
    # PATCH-012 hides the content-area tool activity row in every state (new 5.0.25 summary-mode test; this deployment uses the default full mode)
    'tests/unit/test_tool_activity_mode.py::test_summary_keeps_only_generic_progress': 'PATCH-012 hides the content-area tool activity row in every state (new 5.0.25 summary-mode test; this deployment uses the default full mode)',
    # PATCH-012 removes the content tool row: these are the six cases of
    # test_card_layout_state_and_tools.py whose WHOLE subject is that row. Each one was measured
    # under the patched layout (it fails on the row lookup, not on anything else) and passes on the
    # pristine v5.0.25 tag. The remaining seven cases of that module run unmodified: five passed
    # under the patched layout as-is, and two assert the patched contract directly (no content tool
    # row; footer without 「工具 #N」). Measured evidence: 13/13 pass on pristine, 5 pass + 2 adapted
    # pass + 6 exact skips on the candidate.
    'tests/unit/test_card_layout_state_and_tools.py::test_content_tool_row_carries_a_long_command_whole_even_though_the_header_caps_it': "PATCH-012 removes the content tool row — this case's subject is that row's tool-detail budget (the long command kept whole), which no longer renders",
    'tests/unit/test_card_layout_state_and_tools.py::test_tool_row_shows_state_name_ordinal_and_elapsed_time': "PATCH-012 removes the content tool row — this case's subject is the row's tag/status pill/name/#N/detail composition",
    'tests/unit/test_card_layout_state_and_tools.py::test_tool_ordinal_counts_each_call_and_survives_status_updates': "PATCH-012 removes the content tool rows — the subject is one rendered row per call in start order (the session counters it also checks stay covered by the header's 「工具 #N」 case)",
    'tests/unit/test_card_layout_state_and_tools.py::test_finished_card_keeps_one_tool_row_as_evidence_of_what_ran': "PATCH-012 removes the content tool row — the subject is the single row a finished card keeps as evidence",
    'tests/unit/test_card_layout_state_and_tools.py::test_verb_only_tool_line_is_dropped_from_the_row': "PATCH-012 removes the content tool row — the subject is which phrases the row keeps or drops",
    'tests/unit/test_card_layout_state_and_tools.py::test_failed_tool_is_tagged_red': "PATCH-012 removes the content tool row — the subject is the row's red 失败 status tag",
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        reason = LAYOUT_DIVERGENCE.get(item.nodeid)
        if reason is not None:
            item.add_marker(pytest.mark.skip(reason=reason))