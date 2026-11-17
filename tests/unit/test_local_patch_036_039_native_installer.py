"""Retirement gates for PATCH-036 / PATCH-039 on 5.0.25's native installer.

Both patches were retired because 5.0.25 resolves the same seams natively. A retirement is only
safe when the replacement is exercised on the real call path, so these cases drive the installer's
own functions (never a copy of their logic):

* PATCH-036 (status callback anchor): ``patcher._find_turn_runner_status_binding_method`` binds to
  the live ``agent.status_callback = ctx._status_callback_sync`` handoff, including the v0.22.6+
  hop through ``run_sync -> _run_sync_scoped``. The rendered hook must be singular, compile, and
  round-trip through ``remove_patch``; a dead method, a second binding, or a same-named stub must
  be refused so doctor reports the anchor missing instead of hooking the wrong function.
* PATCH-039 (background base): ``gateway/run_background.py`` is an owned decomposed target and a
  routable patch target. The behavioural half (base-tuple acceptance, shadow proof, extension
  manifest, install/restore) is already driven end to end by
  ``tests/unit/test_decomposed_patcher.py::test_background_*`` and
  ``::test_mixin_status_accepts_known_run_sync_scoped_seam``; those nodes are the regression gate
  and are listed here so a future upgrade maps patch -> test without guessing.

No network, no live checkout: the excerpts are verbatim shapes of the upstream layouts.
"""
from __future__ import annotations

import ast
import textwrap

from hermes_feishu_card.install import patcher, source_layout

# Verbatim shape of the v0.22.6+/v0.23 gateway turn runner: the callback lives in a mixin method
# that receives ``agent`` and binds the turn context; run_sync reaches it through the extracted
# ``_run_sync_scoped`` body.
SCOPED_TURN_RUNNER = textwrap.dedent(
    '''
    class TurnRunner:
        def __init__(self, runner, ctx):
            self._runner, self._ctx = runner, ctx

        def _notice_callback_sync(self, event_type, message):
            return None

        def _wire_turn_agent_callbacks(self, agent, turn_route, reasoning_config,
                                       stream_delta_cb, interim_assistant_cb, want_interim_messages):
            ctx = self._ctx
            agent.status_callback, agent.notice_callback = ctx._status_callback_sync, (
                self._local_notice_callback_sync if local_viewer_turn(self) else self._notice_callback_sync)

        def run_sync(self):
            return self._run_sync_scoped()

        def _run_sync_scoped(self):
            ctx = self._ctx
            agent = self._runner.agent
            self._wire_turn_agent_callbacks(agent, None, None, None, None, True)
    '''
)

# The same runner with no extraction: run_sync calls the wiring method directly.
DIRECT_TURN_RUNNER = SCOPED_TURN_RUNNER.replace(
    "    def run_sync(self):\n"
    "        return self._run_sync_scoped()\n\n"
    "    def _run_sync_scoped(self):\n"
    "        ctx = self._ctx\n"
    "        agent = self._runner.agent\n"
    "        self._wire_turn_agent_callbacks(agent, None, None, None, None, True)\n",
    "    def run_sync(self):\n"
    "        ctx = self._ctx\n"
    "        agent = self._runner.agent\n"
    "        self._wire_turn_agent_callbacks(agent, None, None, None, None, True)\n",
    1,
)


def _binding_node(source: str):
    return patcher._find_turn_runner_status_binding_node(ast.parse(source))


def _render(source: str) -> str:
    return patcher.apply_gateway_fragment(source, "gateway/run_turn_runner.py")


# --- PATCH-036: the status anchor -----------------------------------------


def test_status_anchor_binds_the_split_run_sync_scoped_seam():
    assert _binding_node(SCOPED_TURN_RUNNER) is not None


def test_status_hook_lands_once_wraps_only_the_status_callback_and_reverses():
    rendered = _render(SCOPED_TURN_RUNNER)

    assert rendered.count(patcher.STATUS_PATCH_BEGIN) == 1
    assert "agent.status_callback = _hfc_status_callback_wrapper" in rendered
    # The notice callback is a different seam: it must not be taken over here.
    assert "agent.notice_callback = _hfc_status_callback_wrapper" not in rendered
    compile(rendered, "run_turn_runner.py", "exec")
    assert patcher.remove_patch(rendered) == SCOPED_TURN_RUNNER


def test_status_anchor_without_the_extraction_is_still_accepted():
    assert _binding_node(DIRECT_TURN_RUNNER) is not None
    rendered = _render(DIRECT_TURN_RUNNER)
    assert rendered.count(patcher.STATUS_PATCH_BEGIN) == 1
    assert patcher.remove_patch(rendered) == DIRECT_TURN_RUNNER


def test_status_anchor_is_refused_when_nothing_reaches_the_owning_method():
    dead = DIRECT_TURN_RUNNER.replace(
        "        self._wire_turn_agent_callbacks(agent, None, None, None, None, True)\n",
        "        return None\n",
        1,
    )

    assert _binding_node(dead) is None
    assert patcher.STATUS_PATCH_BEGIN not in _render(dead)


def test_status_anchor_is_refused_when_the_turn_context_binding_is_gone():
    # Same wiring method, but the turn context is never bound to a local ``ctx``.
    unbound = textwrap.dedent(
        '''
        class TurnRunner:
            def __init__(self, runner, ctx):
                self._runner, self._ctx = runner, ctx

            def _notice_callback_sync(self, event_type, message):
                return None

            def _wire_turn_agent_callbacks(self, agent, turn_route, reasoning_config,
                                           stream_delta_cb, interim_assistant_cb, want_interim_messages):
                agent.status_callback = self._ctx._status_callback_sync

            def run_sync(self):
                agent = self._runner.agent
                self._wire_turn_agent_callbacks(agent, None, None, None, None, True)
        '''
    )

    assert _binding_node(unbound) is None
    assert patcher.STATUS_PATCH_BEGIN not in _render(unbound)


def test_status_anchor_is_refused_when_two_methods_bind_the_callback():
    ambiguous = textwrap.dedent(
        '''
        class TurnRunner:
            def __init__(self, runner, ctx):
                self._runner, self._ctx = runner, ctx

            def _notice_callback_sync(self, event_type, message):
                return None

            def _other_wire(self, agent):
                ctx = self._ctx
                agent.status_callback, agent.notice_callback = ctx._status_callback_sync, (
                    self._notice_callback_sync)

            def _wire_turn_agent_callbacks(self, agent, turn_route, reasoning_config,
                                           stream_delta_cb, interim_assistant_cb, want_interim_messages):
                ctx = self._ctx
                agent.status_callback, agent.notice_callback = ctx._status_callback_sync, (
                    self._local_notice_callback_sync if local_viewer_turn(self) else self._notice_callback_sync)

            def run_sync(self):
                agent = self._runner.agent
                self._wire_turn_agent_callbacks(agent, None, None, None, None, True)
        '''
    )

    assert _binding_node(ambiguous) is None
    assert patcher.STATUS_PATCH_BEGIN not in _render(ambiguous)


# --- PATCH-039: the background base ---------------------------------------


def test_background_module_is_an_owned_and_routable_decomposed_target():
    """The native replacement for PATCH-039's target-set change."""
    assert "gateway/run_background.py" in source_layout.DECOMPOSED_SOURCE_TARGETS
    assert "gateway/run_background.py" in source_layout.DECOMPOSED_GATEWAY_TARGETS


def test_background_module_renders_as_a_no_op_patch_target():
    """A clean background module is accepted and left byte-identical (no hooks of its own)."""
    source = "class GatewayBackgroundMixin:\n    pass\n"

    rendered = patcher.apply_gateway_fragment(source, "gateway/run_background.py")

    assert rendered == source
    assert patcher.remove_patch(rendered) == source
