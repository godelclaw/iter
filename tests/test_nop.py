"""Exercise iter.py through the next request, without a model or API key."""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


class NopTest(unittest.TestCase):
    def run_turn(self, calls, tool=None, cap=10, at_limit=False):
        # Feed one user task or resume it just before a pause. The second poll is quiet.
        ui, model = Mock(), Mock(MODEL="test")
        ui.terminal_ui_active.return_value = True
        ui.poll_input.side_effect = ["", ""] if at_limit else ["Run the tests", "", ""]
        ui.failure.side_effect = AssertionError
        proposed = [SimpleNamespace(id=str(i), function=SimpleNamespace(name=name, arguments=args))
                    for i, (name, args) in enumerate(calls)]
        message = SimpleNamespace(content="", tool_calls=proposed)
        message.model_dump = lambda **_: dict(role="assistant", tool_calls=[
            dict(id=c.id, type="function", function=vars(c.function)) for c in message.tool_calls])
        reply = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        model.chat_completion.side_effect = [(reply, model.MODEL), KeyboardInterrupt]
        settings = dict(INIT_WAIT="0", DEFAULT_DELAY="0", SLOW_STEP_DELAY="0",
                        MAX_TOOLS="10", MAX_TOOL_CALLS=str(cap), MAX_FAST_STEPS="20")
        with tempfile.TemporaryDirectory() as work, patch.dict(sys.modules, tui=ui, utils=model), \
                patch.object(sys, "path", sys.path.copy()), patch.dict(os.environ, settings):
            previous = os.getcwd()
            try:
                os.chdir(work)
                Path("prompt.txt").write_text("Test")
                if at_limit:
                    Path("loop_state.json").write_text(json.dumps(dict(post_task_mode=False,
                        new_burst=False, autonomous_steps=19, pending_event_append=[[], False])))
                if tool:
                    Path("tools").mkdir()
                    Path("tools/nop.py").write_text(tool)
                runpy.run_path(str(ROOT / "iter.py"), run_name="__main__")
                state = json.loads(Path("loop_state.json").read_text())
            finally:
                os.chdir(previous)
        prompt = model.chat_completion.call_args.kwargs["messages"][-1]["content"]
        self.assertEqual(model.chat_completion.call_count, 2)
        self.assertEqual(ui.wait.call_count, int(at_limit or state["new_burst"]))
        self.assertIn("TASK COMPLETED" if state["new_burst"] else "CONTINUE THE CURRENT USER TASK", prompt)
        return state["new_burst"], [event.args[-1] for event in ui.tool_call.call_args_list]

    def test_failed_nop_keeps_the_task(self):
        standard = (ROOT / "tools/nop.py").read_text()
        failing = 'DESCRIPTION = "test"\ndef run():\n    raise RuntimeError("tests still failing")\n'
        for reason, tool, args in [("missing", None, "{}"), ("malformed", standard, "{"),
                                   ("nonobject", standard, "[]"), ("raised", failing, "{}")]:
            with self.subTest(reason=reason):
                self.assertEqual(self.run_turn([("nop", args)], tool), (False, [True]))

    def test_any_successful_retained_nop_starts_a_burst(self):
        tool = (ROOT / "tools/nop.py").read_text()
        good, bad = ("nop", '{"extra":1}'), ("nop", "{")
        self.assertEqual(self.run_turn([good, bad], tool), (True, [False, True]))
        self.assertEqual(self.run_turn([bad, good], tool), (True, [True, False]))
        self.assertEqual(self.run_turn([bad, good], tool, cap=1), (False, [True]))

    def test_pace_limit_still_pauses_after_a_failed_nop(self):
        self.assertEqual(self.run_turn([("nop", "{}")], at_limit=True), (False, [True]))

    def test_a_normal_return_is_independent_of_its_text(self):
        tool = 'DESCRIPTION = "test"\ndef run():\n    return "Tool execution failed: just text"\n'
        self.assertEqual(self.run_turn([("nop", "{}")], tool), (True, [False]))


if __name__ == "__main__":
    unittest.main()
