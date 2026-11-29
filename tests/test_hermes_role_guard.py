import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "integrations" / "hermes-agent" / "virtual-office-guard" / "__init__.py"
spec = importlib.util.spec_from_file_location("virtual_office_guard", PLUGIN)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class FakeContext:
    def __init__(self):
        self.hooks = {}

    def register_hook(self, name, callback):
        self.hooks[name] = callback


class GuardTests(unittest.TestCase):
    def setUp(self):
        self._state_dir = tempfile.TemporaryDirectory()
        self._old_state = os.environ.get("HERMES_VO_GUARD_STATE")
        os.environ["HERMES_VO_GUARD_STATE"] = str(Path(self._state_dir.name) / "children.json")
        guard._CHILDREN.clear()
        self.ctx = FakeContext()
        guard.register(self.ctx)
        self.pre = self.ctx.hooks["pre_tool_call"]

    def tearDown(self):
        if self._old_state is None:
            os.environ.pop("HERMES_VO_GUARD_STATE", None)
        else:
            os.environ["HERMES_VO_GUARD_STATE"] = self._old_state
        self._state_dir.cleanup()

    def goal(self, role="builder_executor", task="20261129-hermes-guard-001"):
        return f"[[HERMES_ROLE:{role}]][[HERMES_TASK:{task}]] inspect"

    def test_child_role_binding_survives_plugin_process_restart(self):
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child",
                                         child_subagent_id="sa-1", child_goal=self.goal())
        guard._CHILDREN.clear()
        restarted = FakeContext()
        guard.register(restarted)
        blocked = restarted.hooks["pre_tool_call"](tool_name="terminal", args={}, session_id="child")
        self.assertEqual("block", blocked["action"])

    def test_parent_and_child_turns_receive_their_role_sop(self):
        parent_context = self.ctx.hooks["pre_llm_call"](session_id="parent")["context"]
        self.assertIn("Sandi", parent_context)
        self.assertIn("one child at a time", parent_context)
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child",
                                         child_subagent_id="sa-1", child_goal=self.goal())
        child_context = self.ctx.hooks["pre_llm_call"](session_id="child")["context"]
        self.assertIn("Raka", child_context)
        self.assertIn("must not write", child_context)

    def test_parent_must_dispatch_exactly_one_marked_child(self):
        self.assertEqual("block", self.pre(tool_name="delegate_task", args={"tasks": [{"goal": self.goal()}, {"goal": self.goal()}]}, session_id="parent")["action"])
        self.assertEqual("block", self.pre(tool_name="delegate_task", args={"goal": "unmarked"}, session_id="parent")["action"])
        self.assertIsNone(self.pre(tool_name="delegate_task", args={"goal": self.goal()}, session_id="parent"))

    def test_child_policy_uses_subagent_id_when_session_id_is_unavailable(self):
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id=None,
                                         child_subagent_id="sa-opaque", child_goal=self.goal())
        blocked = self.pre(tool_name="terminal", args={}, task_id="sa-opaque")
        self.assertEqual("block", blocked["action"])

    def test_raka_is_read_only_and_cannot_delegate(self):
        import os
        import tempfile
        old = os.environ.get("HERMES_VO_ALLOWED_ROOTS")
        try:
            with tempfile.TemporaryDirectory() as root:
                os.environ["HERMES_VO_ALLOWED_ROOTS"] = root
                self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child",
                                                 child_subagent_id="sa-1", child_goal=self.goal())
                self.assertIsNone(self.pre(tool_name="read_file", args={"path": str(Path(root) / "x")}, session_id="child", cwd=root))
                for tool in ("write_file", "patch", "terminal", "git_commit", "delegate_task", "unknown_tool"):
                    self.assertEqual("block", self.pre(tool_name=tool, args={}, session_id="child")["action"], tool)
        finally:
            if old is None:
                os.environ.pop("HERMES_VO_ALLOWED_ROOTS", None)
            else:
                os.environ["HERMES_VO_ALLOWED_ROOTS"] = old

    def test_susi_and_arka_keep_parent_tool_access_but_no_nested_delegation(self):
        for role in ("reviewer", "researcher"):
            child = "child-" + role
            self.ctx.hooks["subagent_start"](child_session_id=child, child_goal=self.goal(role))
            self.assertIsNone(self.pre(tool_name="read_file", args={}, session_id=child))
            self.assertEqual("block", self.pre(tool_name="delegate_task", args={"goal": self.goal()}, session_id=child)["action"])

    def test_active_child_blocks_a_second_dispatch_until_it_stops(self):
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child", child_goal=self.goal())
        blocked = self.pre(tool_name="delegate_task", args={"goal": self.goal("researcher")}, session_id="parent")
        self.assertEqual("block", blocked["action"])
        self.ctx.hooks["subagent_stop"](parent_session_id="parent", child_status="completed")
        self.assertIsNone(self.pre(tool_name="delegate_task", args={"goal": self.goal("researcher")}, session_id="parent"))

    def test_workspace_roots_are_required_and_restrict_rakas_file_reads(self):
        import os
        import tempfile
        old = os.environ.get("HERMES_VO_ALLOWED_ROOTS")
        try:
            os.environ.pop("HERMES_VO_ALLOWED_ROOTS", None)
            self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child-no-root", child_goal=self.goal())
            self.assertEqual("block", self.pre(tool_name="read_file", args={"path": "/tmp/file"}, session_id="child-no-root")["action"])
            with tempfile.TemporaryDirectory() as allowed, tempfile.TemporaryDirectory() as denied:
                os.environ["HERMES_VO_ALLOWED_ROOTS"] = allowed
                self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child", child_goal=self.goal())
                self.assertIsNone(self.pre(tool_name="read_file", args={"path": str(Path(allowed) / "notes.md")}, session_id="child", cwd=allowed))
                blocked = self.pre(tool_name="read_file", args={"path": str(Path(denied) / "secret.md")}, session_id="child", cwd=allowed)
                self.assertEqual("block", blocked["action"])
                relative = self.pre(tool_name="read_file", args={"path": "notes.md"}, session_id="child")
                self.assertEqual("block", relative["action"])
        finally:
            if old is None:
                os.environ.pop("HERMES_VO_ALLOWED_ROOTS", None)
            else:
                os.environ["HERMES_VO_ALLOWED_ROOTS"] = old

    def test_child_mapping_is_removed_on_stop(self):
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child", child_goal=self.goal())
        self.ctx.hooks["subagent_stop"](parent_session_id="parent", child_status="completed")
        self.assertIsNone(self.pre(tool_name="write_file", args={}, session_id="child"))

    def test_child_mapping_is_removed_when_its_session_ends(self):
        self.ctx.hooks["subagent_start"](parent_session_id="parent", child_session_id="child", child_goal=self.goal())
        self.ctx.hooks["on_session_end"](session_id="child")
        self.assertIsNone(self.pre(tool_name="write_file", args={}, session_id="child"))


if __name__ == "__main__":
    unittest.main()
