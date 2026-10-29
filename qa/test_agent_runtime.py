"""Fresh-session OpenCode runtime tests with a fake subprocess boundary."""

import dataclasses
import fcntl
import inspect
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from run import agent_runtime

ROOT = Path(__file__).resolve().parents[1]
SID = "ses_1"
QWEN_TAG = "qwen3.8:27b-64k-mtp3"
UNLOAD_OK = (200, json.dumps({"model": QWEN_TAG, "done": True,
                              "done_reason": "unload"}))
PS_EMPTY = (200, json.dumps({"models": []}))


def step_start(session=SID):
    return {"type": "step_start", "timestamp": 1, "sessionID": session,
            "part": {"id": "prt_1", "sessionID": session, "messageID": "msg_1",
                     "type": "step-start"}}


def text(value, session=SID):
    return {"type": "text", "timestamp": 2, "sessionID": session,
            "part": {"id": "prt_2", "sessionID": session, "messageID": "msg_1",
                     "type": "text", "text": value,
                     "time": {"start": 1, "end": 2}}}


def step_finish(reason="stop", session=SID):
    return {"type": "step_finish", "timestamp": 3, "sessionID": session,
            "part": {"id": "prt_3", "sessionID": session, "messageID": "msg_1",
                     "type": "step-finish", "reason": reason, "cost": 0,
                     "tokens": {"input": 1, "output": 1}}}


def error_event(error, session=SID):
    return {"type": "error", "timestamp": 4, "sessionID": session, "error": error}


class FakeRunner:
    def __init__(self, stdout="", stderr="", returncode=0, timeout=False):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.timeout = timeout
        self.calls = []

    def __call__(self, cmd, *, cwd, env, timeout):
        self.calls.append({"cmd": cmd, "cwd": cwd, "env": env, "timeout": timeout})
        if self.timeout:
            raise subprocess.TimeoutExpired(cmd, timeout, output=self.stdout,
                                            stderr=self.stderr)
        return SimpleNamespace(returncode=self.returncode, stdout=self.stdout,
                               stderr=self.stderr)


class CancelFake:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome or agent_runtime.CancelResult(
            "confirmed", "session terminal outcome=interrupted")
        self.error = error
        self.calls = []

    def __call__(self, root, session_id):
        self.calls.append((root, session_id))
        if self.error:
            raise self.error
        return self.outcome


class ApiFake:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, root, method, path):
        self.calls.append((method, path))
        if not self.responses:
            return None, "no scripted response"
        return self.responses.pop(0)


class SessionOutcomeFake:
    def __init__(self, outcome=None, error=None):
        self.outcome = outcome
        self.error = error
        self.calls = []

    def __call__(self, root, session_id):
        self.calls.append((root, session_id))
        if self.error:
            raise self.error
        return self.outcome


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_events(self, events, *, returncode=0, stderr="", runner=None,
                   session_outcome=None):
        stdout = "\n".join(json.dumps(event) for event in events)
        runner = runner or FakeRunner(stdout, stderr, returncode)
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "do the task",
            timeout=30, runner=runner, session_outcome=session_outcome)
        return result, runner

    # -- structured parsing -------------------------------------------------

    def test_v2_shapes_parse_to_success_text_and_session(self):
        result, _ = self.run_events([
            step_start(),
            text("first answer"),
            text("second paragraph"),
            step_finish("stop"),
        ])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.session_id, SID)
        self.assertEqual(result.text, "first answer\nsecond paragraph")
        self.assertEqual(result.error, "")

    def test_tool_calls_finish_is_not_terminal(self):
        result, _ = self.run_events([
            step_start(), text("calling a tool"), step_finish("tool-calls")])
        self.assertEqual(result.status, "error")
        self.assertIn("terminal", result.error.lower())

    def test_missing_session_id_fails(self):
        result, _ = self.run_events([
            step_start(""),
            text("answer", ""),
            step_finish("stop", ""),
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("session", result.error.lower())
        self.assertEqual(result.text, "answer")

    def test_missing_terminal_event_fails(self):
        probe = SessionOutcomeFake(outcome=None)
        result, _ = self.run_events([step_start(), text("partial")],
                                    session_outcome=probe)
        self.assertEqual(result.status, "error")
        self.assertIn("final terminal", result.error.lower())
        self.assertIn("confirm", result.error.lower())
        self.assertEqual(result.text, "partial")
        self.assertEqual(probe.calls, [(self.root, SID)])

    # -- server session-outcome confirmation -------------------------------

    def test_measured_v2_shape_succeeds_via_server(self):
        probe = SessionOutcomeFake(outcome="succeeded")
        result, _ = self.run_events([
            step_start(),
            {"type": "tool_use", "timestamp": 5, "sessionID": SID,
             "part": {"id": "prt_t", "sessionID": SID, "messageID": "msg_1",
                      "type": "tool", "tool": "read", "state": {}}},
            step_finish("tool-calls"),
            text("measured v2 answer"),
        ], session_outcome=probe)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.session_id, SID)
        self.assertEqual(result.text, "measured v2 answer")
        self.assertEqual(result.error, "")
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_server_outcome_failed_is_error(self):
        probe = SessionOutcomeFake(outcome="failed")
        result, _ = self.run_events([step_start(), text("partial")],
                                    session_outcome=probe)
        self.assertEqual(result.status, "error")
        self.assertIn("failed", result.error.lower())
        self.assertIn("terminal", result.error.lower())
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_server_outcome_interrupted(self):
        probe = SessionOutcomeFake(outcome="interrupted")
        result, _ = self.run_events([step_start(), text("partial")],
                                    session_outcome=probe)
        self.assertEqual(result.status, "interrupted")
        self.assertIn("terminal", result.error.lower())
        self.assertIn("interrupted", result.error.lower())
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_server_outcome_none_is_error(self):
        probe = SessionOutcomeFake(outcome=None)
        result, _ = self.run_events([step_start(), text("partial")],
                                    session_outcome=probe)
        self.assertEqual(result.status, "error")
        self.assertIn("terminal", result.error.lower())
        self.assertIn("confirm", result.error.lower())
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_probe_failure_never_reports_ok(self):
        probe = SessionOutcomeFake(error=RuntimeError("api unreachable"))
        result, _ = self.run_events([step_start(), text("partial")],
                                    session_outcome=probe)
        self.assertEqual(result.status, "error")
        self.assertIn("terminal", result.error.lower())
        self.assertIn("confirm", result.error.lower())
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_terminal_step_finish_never_probes_the_api(self):
        # A resolver that would flip the verdict must never be consulted
        # when the stream itself carries a terminal step_finish.
        probe = SessionOutcomeFake(outcome="failed")
        result, _ = self.run_events([
            step_start(), text("answer"), step_finish("stop"),
        ], session_outcome=probe)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.text, "answer")
        self.assertEqual(probe.calls, [])

    def test_transport_error_wins_over_server_succeeded(self):
        probe = SessionOutcomeFake(outcome="succeeded")
        result, _ = self.run_events([
            step_start(), text("partial"),
            error_event({"type": "provider.transport",
                         "message": "socket closed"}),
        ], session_outcome=probe)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(probe.calls, [(self.root, SID)])

    def test_default_session_outcome_unwraps_data_outcome(self):
        with patch.object(
                agent_runtime, "_api_request",
                return_value=(json.dumps(
                    {"data": {"id": SID, "outcome": "succeeded"}}), "")):
            self.assertEqual(
                agent_runtime._default_session_outcome(self.root, SID),
                "succeeded")

    def test_default_session_outcome_falls_back_to_top_level(self):
        with patch.object(agent_runtime, "_api_request",
                          return_value=(json.dumps({"outcome": "failed"}),
                                       "")):
            self.assertEqual(
                agent_runtime._default_session_outcome(self.root, SID),
                "failed")

    def test_default_session_outcome_is_none_when_probe_failed(self):
        with patch.object(agent_runtime, "_api_request",
                          return_value=(None, "opencode api exited 1: boom")):
            self.assertIsNone(
                agent_runtime._default_session_outcome(self.root, SID))

    def test_default_session_outcome_is_none_on_bad_json(self):
        with patch.object(agent_runtime, "_api_request",
                          return_value=("not json at all", "")):
            self.assertIsNone(
                agent_runtime._default_session_outcome(self.root, SID))

    def test_default_session_outcome_is_none_when_outcome_not_a_string(self):
        with patch.object(
                agent_runtime, "_api_request",
                return_value=(json.dumps({"data": {"outcome": 5}}), "")):
            self.assertIsNone(
                agent_runtime._default_session_outcome(self.root, SID))

    def test_stop_followed_by_new_work_cycle_fails(self):
        result, _ = self.run_events([
            step_start(), text("first step"), step_finish("stop"),
            step_start(), text("unfinished second step"),
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("final terminal", result.error.lower())

    def test_stop_followed_by_tool_use_fails(self):
        result, _ = self.run_events([
            step_start(), text("first step"), step_finish("stop"),
            {"type": "tool_use", "timestamp": 5, "sessionID": SID,
             "part": {"type": "tool", "tool": "read", "state": {}}},
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("final terminal", result.error.lower())

    def test_stop_followed_by_final_text_remains_successful(self):
        result, _ = self.run_events([
            step_start(), text("answer"), step_finish("stop"),
            text("final projected note"),
        ])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.text, "answer\nfinal projected note")

    def test_mixed_session_ids_fail(self):
        result, _ = self.run_events([
            step_start(), text("one"), step_start("ses_2"),
            step_finish("stop", "ses_2"),
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("mixed sessionids", result.error.lower())

    def test_empty_and_non_json_output_fail(self):
        result, _ = self.run_events([])
        self.assertEqual(result.status, "error")
        self.assertIn("no structured", result.error.lower())
        runner = FakeRunner("not json\nstill not json\n")
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=30, runner=runner)
        self.assertEqual(result.status, "error")

    def test_truncated_finish_fails_even_with_text(self):
        result, _ = self.run_events([
            step_start(), text("cut off"), step_finish("length")])
        self.assertEqual(result.status, "error")
        self.assertIn("truncated", result.error.lower())

    def test_structured_error_with_exit_zero_fails(self):
        result, _ = self.run_events([
            step_start(), text("done"),
            error_event({"type": "provider.transport", "message": "socket closed"}),
            step_finish("stop"),
        ])
        self.assertEqual(result.status, "unavailable")
        self.assertIn("socket closed", result.error)

    def test_nonzero_exit_with_terminal_fails(self):
        result, _ = self.run_events(
            [step_start(), text("done"), step_finish("stop")], returncode=2)
        self.assertEqual(result.status, "error")
        self.assertIn("2", result.error)

    # -- quota classification ----------------------------------------------

    def test_structured_quota_with_exit_zero_is_quota(self):
        result, _ = self.run_events([
            step_start(), text("working"),
            error_event({"type": "provider.quota",
                         "message": "usage limit reached"}),
        ])
        self.assertEqual(result.status, "quota")
        self.assertEqual(result.session_id, SID)

    def test_structured_quota_code_with_nonzero_exit_is_quota(self):
        result, _ = self.run_events([
            error_event({"type": "provider.quota",
                         "message": "limit",
                         "response": {"body": json.dumps(
                             {"error": {"code": "subscription_sharing_usage_limit_exceeded"}})}}),
        ], returncode=1)
        self.assertEqual(result.status, "quota")

    def test_rate_limit_error_type_is_quota(self):
        result, _ = self.run_events([
            error_event({"type": "provider.rate-limit", "message": "slow down",
                         "status": 429}),
        ], returncode=1)
        self.assertEqual(result.status, "quota")

    def test_transport_error_mentioning_quota_is_not_exhaustion(self):
        result, _ = self.run_events([
            step_start(),
            error_event({"type": "provider.transport",
                         "message": "quota check unavailable while socket closed"}),
        ], returncode=1)
        self.assertEqual(result.status, "unavailable")

    def test_assistant_text_and_stderr_mentioning_quota_are_not_quota(self):
        result, _ = self.run_events([
            step_start(), text("quota: the remaining budget looks fine"),
            step_finish("stop"),
        ], stderr="usage_limit_exceeded is just a word here\n")
        self.assertEqual(result.status, "ok")

    # -- transport unavailability -------------------------------------------

    def test_measured_econnrefused_error_is_unavailable(self):
        # Measured provider failure: exit 0, empty sessionID, structured type
        # "unknown" and an anchored "Transport: ECONNREFUSED" message.
        result, _ = self.run_events([
            error_event(
                {"type": "unknown",
                 "message": ("Transport: ECONNREFUSED: Unable to connect. "
                             "Is the computer able to access the url?")},
                session=""),
        ])
        self.assertEqual(result.status, "unavailable")
        self.assertIn("Transport: ECONNREFUSED", result.error)

    def test_transport_timeout_code_message_is_unavailable(self):
        result, _ = self.run_events([
            error_event({"type": "unknown",
                         "message": "Transport: ETIMEDOUT: read timeout"}),
        ])
        self.assertEqual(result.status, "unavailable")

    def test_socket_error_without_the_transport_prefix_stays_an_error(self):
        result, _ = self.run_events([
            step_start(),
            error_event({"type": "unknown", "message": "socket closed"}),
        ])
        self.assertEqual(result.status, "error")

    def test_transport_code_without_the_transport_prefix_stays_an_error(self):
        result, _ = self.run_events([
            step_start(),
            error_event({"type": "unknown",
                         "message": "ECONNREFUSED: Unable to connect."}),
        ])
        self.assertEqual(result.status, "error")

    def test_structured_timeout_event_stays_an_error(self):
        result, _ = self.run_events([
            step_start(),
            error_event({"type": "provider.timeout",
                         "message": "Transport: ETIMEDOUT after retry"}),
        ], returncode=1)
        self.assertEqual(result.status, "error")

    # -- invocation contract -------------------------------------------------

    def test_fresh_session_command_environment_and_cwd(self):
        result, runner = self.run_events([
            step_start(), text("ok"), step_finish("stop")])
        self.assertEqual(result.status, "ok")
        call = runner.calls[0]
        self.assertEqual(call["cmd"], [
            "opencode", "run",
            "--model", agent_runtime.DEEPSEEK,
            "--agent", "tf2hu-worker",
            "--format", "json",
            "do the task",
        ])
        for forbidden in ("--continue", "-c", "--session", "-s", "--fork", "--auto"):
            self.assertNotIn(forbidden, call["cmd"])
        self.assertEqual(Path(call["cwd"]), self.root)
        self.assertEqual(call["timeout"], 30)
        env = call["env"]
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(env["PYTHONPATH"], str(self.root))
        self.assertEqual(env["TMPDIR"], str(self.root / "thirdparty/tmp"))

    def test_custom_agent_and_timeout_are_forwarded(self):
        runner = FakeRunner("\n".join(json.dumps(event) for event in [
            step_start(), text("ok"), step_finish("stop")]))
        agent_runtime.run_agent(
            self.root, agent_runtime.QWEN, "local task",
            agent="tf2hu-reviewer", timeout=7, runner=runner)
        call = runner.calls[0]
        self.assertEqual(call["cmd"][5], "tf2hu-reviewer")
        self.assertEqual(call["cmd"][3], agent_runtime.QWEN)
        self.assertEqual(call["timeout"], 7)

    def test_live_session_callback_fires_before_process_completes(self):
        marker = self.root / "done"
        script = "\n".join([
            "import json, time",
            f"print(json.dumps({{'type': 'step_start', 'sessionID': '{SID}', 'part': {{}}}}), flush=True)",
            "time.sleep(0.4)",
            f"open({str(marker)!r}, 'w').write('done')",
            f"print(json.dumps({{'type': 'text', 'sessionID': '{SID}', 'part': {{'type': 'text', 'text': 'ok'}}}}), flush=True)",
            f"print(json.dumps({{'type': 'step_finish', 'sessionID': '{SID}', 'part': {{'type': 'step-finish', 'reason': 'stop'}}}}), flush=True)",
        ])
        original = agent_runtime._run_group
        seen = []
        calls = []

        def wrapper(cmd, *, cwd, env, timeout, **boundaries):
            calls.append(timeout)
            return original([sys.executable, "-c", script], cwd=cwd,
                            env=env, timeout=timeout, **boundaries)

        def observe(session_id):
            seen.append((session_id, marker.exists(),
                         threading.current_thread() is threading.main_thread()))

        with patch.object(agent_runtime, "_run_group", wrapper):
            result = agent_runtime.run_agent(
                self.root, agent_runtime.DEEPSEEK, "x", timeout=10,
                on_session=observe)
        self.assertEqual(result.status, "ok")
        # Delivered on the caller thread, before the CLI completed.
        self.assertEqual(seen, [(SID, False, True)])
        self.assertEqual(calls, [10])

    def test_checkpoint_failure_aborts_and_cancels_service_session(self):
        script = "\n".join([
            "import json, time",
            f"print(json.dumps({{'type': 'step_start', 'sessionID': '{SID}', 'part': {{}}}}), flush=True)",
            "time.sleep(30)",
        ])
        original = agent_runtime._run_group
        cancel = CancelFake()

        def wrapper(cmd, *, cwd, env, timeout, **boundaries):
            return original([sys.executable, "-c", script], cwd=cwd,
                            env=env, timeout=timeout, **boundaries)

        def failing(session_id):
            raise RuntimeError("database is locked")

        started = time.monotonic()
        with patch.object(agent_runtime, "_run_group", wrapper):
            result = agent_runtime.run_agent(
                self.root, agent_runtime.DEEPSEEK, "x", timeout=20,
                on_session=failing, cancel_session=cancel)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.session_id, SID)
        self.assertEqual(result.cancel, "confirmed")
        self.assertFalse(result.retain_lease)
        self.assertIn("database is locked", result.error)
        self.assertIn("checkpoint callback failed", result.error)
        self.assertEqual(cancel.calls, [(self.root, SID)])

    def test_checkpoint_failure_without_confirmation_retains_lease(self):
        script = "\n".join([
            "import json, time",
            f"print(json.dumps({{'type': 'step_start', 'sessionID': '{SID}', 'part': {{}}}}), flush=True)",
            "time.sleep(30)",
        ])
        original = agent_runtime._run_group
        cancel = CancelFake(agent_runtime.CancelResult(
            "unconfirmed", "session still active (no terminal outcome)"))

        def wrapper(cmd, *, cwd, env, timeout, **boundaries):
            return original([sys.executable, "-c", script], cwd=cwd,
                            env=env, timeout=timeout, **boundaries)

        def failing(session_id):
            raise OSError("disk full")

        with patch.object(agent_runtime, "_run_group", wrapper):
            result = agent_runtime.run_agent(
                self.root, agent_runtime.DEEPSEEK, "x", timeout=20,
                on_session=failing, cancel_session=cancel)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.cancel, "unconfirmed")
        self.assertTrue(result.retain_lease)
        self.assertIn("Retain the lease", result.error)

    def test_sigterm_cancels_service_session_and_states_lease(self):
        script = "\n".join([
            "import json, time",
            f"print(json.dumps({{'type': 'step_start', 'sessionID': '{SID}', 'part': {{}}}}), flush=True)",
            "time.sleep(30)",
        ])
        original = agent_runtime._run_group
        cancel = CancelFake()
        timers = []

        def wrapper(cmd, *, cwd, env, timeout, **boundaries):
            return original([sys.executable, "-c", script], cwd=cwd,
                            env=env, timeout=timeout, **boundaries)

        def observe(session_id):
            timers.append(threading.Timer(
                0.2, lambda: os.kill(os.getpid(), signal.SIGTERM)))
            timers[-1].start()

        fallback = signal.signal(signal.SIGTERM, lambda *_: None)
        started = time.monotonic()
        try:
            with patch.object(agent_runtime, "_run_group", wrapper):
                result = agent_runtime.run_agent(
                    self.root, agent_runtime.DEEPSEEK, "x", timeout=20,
                    on_session=observe, cancel_session=cancel)
        finally:
            for handle in timers:
                handle.join(5)
            signal.signal(signal.SIGTERM, fallback)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(result.status, "interrupted")
        self.assertEqual(result.cancel, "confirmed")
        self.assertFalse(result.retain_lease)
        self.assertEqual(cancel.calls, [(self.root, SID)])

    def test_keyboard_interrupt_without_session_is_unsafe(self):
        cancel = CancelFake()

        class InterruptRunner:
            def __call__(self, cmd, *, cwd, env, timeout):
                raise KeyboardInterrupt

        result = agent_runtime.run_agent(
            self.root, agent_runtime.QWEN, "x", timeout=5,
            runner=InterruptRunner(), cancel_session=cancel)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.cancel, "unsafe")
        self.assertTrue(result.retain_lease)
        self.assertIn("Retain the lease", result.error)
        self.assertEqual(cancel.calls, [])

    def test_retain_lease_is_explicit_for_each_cancel_state(self):
        for cancel, expected in (("not_required", False), ("confirmed", False),
                                 ("unconfirmed", True), ("unsafe", True)):
            result = agent_runtime.AgentResult("", "error", "", "", cancel)
            self.assertIs(result.retain_lease, expected)

    # -- timeout and cleanup -------------------------------------------------

    def test_timeout_cancels_and_confirms_active_server_session(self):
        stdout = "\n".join(json.dumps(event) for event in [
            step_start(), text("partial answer")])
        cancel = CancelFake()
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=1,
            runner=FakeRunner(stdout, timeout=True), cancel_session=cancel)
        self.assertEqual(result.session_id, SID)
        self.assertEqual(result.status, "timeout")
        self.assertEqual(result.cancel, "confirmed")
        self.assertEqual(result.text, "partial answer")
        self.assertEqual(cancel.calls, [(self.root, SID)])
        self.assertIn("confirmed inactive", result.error)

    def test_timeout_without_session_is_unsafe_and_not_cancelled(self):
        cancel = CancelFake()
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=1,
            runner=FakeRunner("", timeout=True), cancel_session=cancel)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.cancel, "unsafe")
        self.assertEqual(cancel.calls, [])
        self.assertIn("UNSAFE", result.error)
        self.assertIn("retain the lease", result.error.lower())

    def test_timeout_with_unconfirmed_cancel_retains_lease(self):
        stdout = json.dumps(step_start())
        cancel = CancelFake(agent_runtime.CancelResult(
            "unconfirmed", "session still active (no terminal outcome)"))
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=1,
            runner=FakeRunner(stdout, timeout=True), cancel_session=cancel)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.cancel, "unconfirmed")
        self.assertIn("UNCONFIRMED", result.error)
        self.assertIn("retain the lease", result.error.lower())

    def test_timeout_with_mixed_session_ids_is_unsafe(self):
        stdout = "\n".join(json.dumps(event) for event in [
            step_start(), step_start("ses_2")])
        cancel = CancelFake()
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=1,
            runner=FakeRunner(stdout, timeout=True), cancel_session=cancel)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.cancel, "unsafe")
        self.assertEqual(cancel.calls, [])
        self.assertIn("mixed", result.error.lower())

    def test_interrupt_and_verify_confirms_terminal_session(self):
        api = ApiFake([
            (json.dumps({"interrupted": True}), ""),
            (json.dumps({"data": {"id": SID, "outcome": "interrupted",
                                  "time": {"idle": 123}}}), ""),
        ])
        outcome = agent_runtime.interrupt_session(self.root, SID, api=api)
        self.assertEqual(outcome.state, "confirmed")
        self.assertEqual(api.calls, [
            ("post", f"/api/session/{SID}/interrupt"),
            ("get", f"/api/session/{SID}"),
        ])

    def test_interrupt_and_verify_rejects_still_active_session(self):
        api = ApiFake(
            [(json.dumps({"interrupted": True}), "")]
            + [(json.dumps({"data": {"id": SID}}), "")] * 5)
        with patch.object(agent_runtime, "_CANCEL_POLL_INTERVAL", 0):
            outcome = agent_runtime._interrupt_and_verify(self.root, SID, api=api)
        self.assertEqual(outcome.state, "unconfirmed")
        self.assertIn("still active", outcome.detail)
        self.assertEqual(api.calls[0],
                         ("post", f"/api/session/{SID}/interrupt"))

    def test_interrupt_failure_can_still_be_confirmed_inactive(self):
        api = ApiFake([
            (None, "opencode api exited 1"),
            (json.dumps({"data": {"id": SID, "outcome": "succeeded"}}), ""),
        ])
        outcome = agent_runtime._interrupt_and_verify(self.root, SID, api=api)
        self.assertEqual(outcome.state, "confirmed")

    def test_default_runner_terminates_whole_process_group(self):
        marker = self.root / "pids.json"
        child_code = (
            "import json, os, subprocess, sys, time\n"
            "grand = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(30)'])\n"
            f"open({str(marker)!r}, 'w').write(json.dumps([os.getpid(), grand.pid]))\n"
            "time.sleep(30)\n"
        )
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            agent_runtime._run_group(
                [sys.executable, "-c", child_code],
                cwd=self.root, env=os.environ.copy(), timeout=1.5)
        self.assertLess(time.monotonic() - started, 10)
        pids = json.loads(marker.read_text())
        self.assertEqual(len(pids), 2)
        for pid in pids:
            for _ in range(40):
                if not self._alive(pid):
                    break
                time.sleep(0.05)
            else:
                self.fail(f"process {pid} survived timeout")

    @staticmethod
    def _alive(pid):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().split()[2]
        except FileNotFoundError:
            return False
        return state != "Z"

    # -- role routing --------------------------------------------------------

    def test_orchestrator_validation_accepts_documented_roles(self):
        for model in (
            "openai/gpt-6-astra#medium",
            "openai/gpt-6.1-sol#high",
            "openai/gpt-6.2-luna#medium",
            agent_runtime.DEEPSEEK,
        ):
            self.assertEqual(agent_runtime.validate_orchestrator(model), model)

    def test_orchestrator_validation_rejects_unknown_or_wrong_effort(self):
        for model in (
            agent_runtime.QWEN,
            "ollama/qwen3.8:27b-64k-mtp3#high",
            "openai/gpt-5-astra#high",
            "openai/gpt-6-astra#low",
            "anthropic/claude#high",
            "opencode/deepseek-v4.1-flash-free#medium",
            "openai/gpt-6-opus#high",
        ):
            with self.assertRaises(ValueError):
                agent_runtime.validate_orchestrator(model)

    def test_cloud_worker_uses_opposite_provider(self):
        gpt = "openai/gpt-6-astra#medium"
        self.assertEqual(agent_runtime.cloud_worker(gpt), agent_runtime.DEEPSEEK)
        self.assertEqual(agent_runtime.cloud_worker(agent_runtime.DEEPSEEK),
                         agent_runtime.DEFAULT_GPT)
        self.assertNotEqual(agent_runtime.cloud_worker(gpt).split("/")[0],
                            gpt.split("/")[0])
        self.assertNotEqual(
            agent_runtime.cloud_worker(agent_runtime.DEEPSEEK).split("/")[0],
            agent_runtime.DEEPSEEK.split("/")[0])
        with self.assertRaises(ValueError):
            agent_runtime.cloud_worker(agent_runtime.QWEN)

    # -- logging -------------------------------------------------------------

    def test_captured_output_is_tagged_in_root_log(self):
        result, _ = self.run_events(
            [step_start(), text("logged answer"), step_finish("stop")],
            stderr="a warning")
        self.assertEqual(result.status, "ok")
        log = (self.root / "log.txt").read_text()
        self.assertIn("[agent_runtime]", log)
        self.assertIn("[RUN]", log)
        self.assertIn("logged answer", log)
        self.assertIn("a warning", log)
        self.assertIn(agent_runtime.DEEPSEEK, log)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["log.txt", "thirdparty"])


class OllamaFake:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, path, payload):
        self.calls.append((method, path, payload))
        if not self.responses:
            return None, "no scripted response"
        return self.responses.pop(0)


class GpuRunner:
    """Subprocess boundary handling both nvidia-smi queries and the job."""

    def __init__(self, *, job_rc=0, job_out="trained\n", job_err="",
                 smi="", smi_rc=0, job_timeout=False):
        self.job_rc = job_rc
        self.job_out = job_out
        self.job_err = job_err
        self.smi = smi
        self.smi_rc = smi_rc
        self.job_timeout = job_timeout
        self.calls = []
        self.jobs = []

    def __call__(self, argv, *, cwd, env, timeout):
        self.calls.append({"argv": list(argv), "cwd": cwd, "env": env,
                           "timeout": timeout})
        if argv[0] == "nvidia-smi":
            return SimpleNamespace(returncode=self.smi_rc, stdout=self.smi,
                                   stderr="")
        self.jobs.append(list(argv))
        if self.job_timeout:
            raise subprocess.TimeoutExpired(argv, timeout, output="partial\n",
                                            stderr="")
        return SimpleNamespace(returncode=self.job_rc, stdout=self.job_out,
                               stderr=self.job_err)


class GpuJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_job(self, command="python3 -m job --flag", *, runner=None, api=None,
                timeout=60):
        runner = runner or GpuRunner()
        api = api or OllamaFake(UNLOAD_OK, PS_EMPTY)
        result = agent_runtime.run_gpu_job(
            self.root, command, timeout=timeout, runner=runner, ollama_api=api)
        return result, runner, api

    def assert_lease_free(self):
        lock = self.root / agent_runtime.GPU_LOCK
        if not lock.exists():
            return  # Rejected before acquisition: no lease was ever taken.
        with lock.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def log(self):
        return (self.root / "log.txt").read_text()

    def test_success_unloads_exact_tag_executes_argv_and_releases(self):
        result, runner, api = self.run_job("python3 -m training --run 'a b'")
        self.assertEqual(result, agent_runtime.JobResult("ok", 0, ""))
        self.assertEqual(api.calls, [
            ("post", "/api/generate", {"model": QWEN_TAG, "keep_alive": 0}),
            ("get", "/api/ps", None),
        ])
        self.assertEqual([call["argv"] for call in runner.calls], [
            list(agent_runtime._GPU_QUERY),
            ["python3", "-m", "training", "--run", "a b"],
        ])
        job = runner.calls[-1]
        self.assertEqual(Path(job["cwd"]), self.root)
        self.assertEqual(job["env"]["PYTHONPATH"], str(self.root))
        self.assertEqual(job["env"]["TMPDIR"],
                         str(self.root / "thirdparty/tmp"))
        self.assertIn("trained", self.log())
        self.assert_lease_free()

    def test_empty_or_shell_composed_command_is_rejected(self):
        api = OllamaFake()
        runner = GpuRunner()
        for command in ("", "   ", "echo hi; rm -rf input",
                        "echo hi && rm -rf input", "echo `id`"):
            result = agent_runtime.run_gpu_job(
                self.root, command, runner=runner, ollama_api=api)
            self.assertEqual(result.status, "error", command)
        self.assertIn("shell", result.error)
        self.assertEqual(api.calls, [])
        self.assertEqual(runner.calls, [])
        self.assert_lease_free()

    def test_failed_unload_never_starts_the_job(self):
        result, runner, _ = self.run_job(
            api=OllamaFake((500, '{"error":"boom"}')))
        self.assertEqual(result.status, "error")
        self.assertIn("boom", result.error)
        self.assertEqual(runner.calls, [])
        self.assert_lease_free()

    def test_unknown_or_timed_out_unload_response_never_starts_the_job(self):
        for response, fragment in (
                ((None, "timed out"), "could not unload"),
                ((200, '{"status":"weird"}'), "unrecognised"),
                ((200, "not json"), "unrecognised"),
                ((200, "[]"), "unrecognised")):
            result, runner, _ = self.run_job(api=OllamaFake(response))
            self.assertEqual(result.status, "error", response)
            self.assertIn(fragment, result.error)
            self.assertEqual(runner.jobs, [])
            self.assert_lease_free()

    def test_still_loaded_model_refuses_the_job(self):
        ps = (200, json.dumps({"models": [{"name": QWEN_TAG,
                                           "model": QWEN_TAG}]}))
        result, runner, _ = self.run_job(api=OllamaFake(UNLOAD_OK, ps))
        self.assertEqual(result.status, "error")
        self.assertIn("still loaded", result.error)
        self.assertEqual(runner.jobs, [])
        self.assert_lease_free()

    def test_existing_lease_is_busy_and_preserved(self):
        lock = self.root / agent_runtime.GPU_LOCK
        lock.parent.mkdir(parents=True)
        api = OllamaFake()
        runner = GpuRunner()
        with lock.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            handle.seek(0)
            handle.truncate()
            handle.write("pid=1 command=other-job\n")
            handle.flush()
            try:
                result = agent_runtime.run_gpu_job(
                    self.root, "python3 job", runner=runner, ollama_api=api)
                self.assertEqual(result.status, "busy")
                self.assertIn("pid=1", result.error)
                self.assertEqual(api.calls, [])
                self.assertEqual(runner.calls, [])
                handle.seek(0)
                self.assertIn("pid=1", handle.read())
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        self.assert_lease_free()

    def test_failed_job_reports_returncode_and_releases(self):
        result, runner, _ = self.run_job(
            runner=GpuRunner(job_rc=3, job_err="traceback line\n"))
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.returncode, 3)
        self.assertIn("3", result.error)
        self.assertIn("traceback line", self.log())
        self.assert_lease_free()

    def test_timeout_terminates_and_releases(self):
        result, runner, _ = self.run_job(
            runner=GpuRunner(job_timeout=True), timeout=5)
        self.assertEqual(result.status, "timeout")
        self.assertIsNone(result.returncode)
        self.assertIn("terminated", result.error)
        self.assertIn("partial", self.log())
        self.assert_lease_free()

    def test_unaccounted_gpu_compute_is_refused_not_killed(self):
        result, runner, _ = self.run_job(
            runner=GpuRunner(smi="4242, 900, python3\n"))
        self.assertEqual(result.status, "contended")
        self.assertIn("4242", result.error)
        self.assertIn("not killed", result.error)
        self.assertEqual(runner.jobs, [])
        self.assert_lease_free()

        result, runner, _ = self.run_job(runner=GpuRunner(smi_rc=127))
        self.assertEqual(result.status, "error")
        self.assertIn("nvidia-smi", result.error)
        self.assertEqual(runner.jobs, [])
        self.assert_lease_free()

    def test_no_implicit_qwen_reload(self):
        result, _, api = self.run_job()
        self.assertEqual(result.status, "ok")
        self.assertEqual([path for _, path, _ in api.calls],
                         ["/api/generate", "/api/ps"])
        for _, path, payload in api.calls:
            if payload is not None:
                self.assertEqual(payload.get("keep_alive"), 0)
                self.assertNotIn("prompt", payload)
        self.assertNotIn("generate", [path for _, path, _ in api.calls[1:]])

    def test_unexpected_job_error_still_releases_lease(self):
        class BrokenRunner:
            def __call__(self, argv, *, cwd, env, timeout):
                if argv[0] == "nvidia-smi":
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                raise RuntimeError("driver crashed")

        with self.assertRaises(RuntimeError):
            agent_runtime.run_gpu_job(
                self.root, "python3 job", runner=BrokenRunner(),
                ollama_api=OllamaFake(UNLOAD_OK, PS_EMPTY))
        self.assert_lease_free()

    def test_api_shape_and_shell_free_argv(self):
        fields = [field.name for field in dataclasses.fields(
            agent_runtime.JobResult)]
        self.assertEqual(fields, ["status", "returncode", "error"])
        with self.assertRaises(dataclasses.FrozenInstanceError):
            agent_runtime.JobResult("ok", 0, "").status = "failed"
        parameters = inspect.signature(agent_runtime.run_gpu_job).parameters
        self.assertEqual(list(parameters),
                         ["root", "command", "timeout", "runner", "ollama_api"])
        self.assertEqual(parameters["timeout"].default, 3600)
        self.assertEqual(agent_runtime._job_argv("a 'b c'"), ["a", "b c"])
        self.assertEqual(agent_runtime._qwen_tag(), QWEN_TAG)


if __name__ == "__main__":
    unittest.main()
