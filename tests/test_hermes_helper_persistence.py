import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from office_life.bus import LifeBus
from office_life.journal import Journal
from office_life.sources import Sources
import office_life


class HelperPersistenceTests(unittest.TestCase):
    def test_helper_task_survives_office_bus_restart(self):
        now = time.time()
        clock = lambda: now
        with tempfile.TemporaryDirectory() as folder:
            journal = Journal(folder, tz_name=lambda: "UTC", clock=clock)
            first = LifeBus(clock=clock, journal=journal)
            first.publish({
                "type": "helper.task", "agent": "sandi", "provider": "hermes",
                "taskId": "subagent-1", "taskKey": "20261129-hermes-persistence-001",
                "role": "researcher", "status": "running", "title": "Research Hermes events",
                "tool": "web_search", "progress": "running · 2 tool calls", "toolUseCount": 2, "at": int(now * 1000),
            })
            first.publish({
                "type": "helper.task", "agent": "sandi", "provider": "hermes",
                "taskId": "subagent-1", "taskKey": "20261129-hermes-persistence-001",
                "role": "researcher", "status": "completed", "title": "Research Hermes events",
                "tool": "web_search", "progress": "completed · 3 tool calls", "toolUseCount": 3,
                "result": "Confirmed the provider event contract.", "at": int(now * 1000) + 1,
            })
            restarted = LifeBus(clock=clock, journal=journal)
            task = restarted.open_state()["helperTasks"]["sandi"][0]
            self.assertEqual("researcher", task["role"])
            self.assertEqual("completed", task["status"])
            self.assertEqual("web_search", task["tool"])
            self.assertEqual("20261129-hermes-persistence-001", task["taskKey"])
            self.assertEqual("Confirmed the provider event contract.", task["result"])

    def test_layer_task_is_published_as_a_helper_task(self):
        now = time.time()
        ctx = office_life.Context()
        ctx.bus = LifeBus(clock=lambda: now)
        seen = []
        ctx.bus.add_event_listener(lambda event: seen.append(dict(event)))
        source = Sources(ctx, clock=lambda: now)
        source._task("sandi", "hermes", {
            "taskId": "subagent-2",
            "task": {
                "id": "subagent-2", "runtime": "subagent", "status": "running",
                "roleId": "builder_executor", "taskKey": "20261129-hermes-builder-001",
                "title": "Inspect API", "lastToolName": "read_file", "progressSummary": "Checking routes",
            },
        }, int(now * 1000), None)
        source._task("sandi", "hermes", {
            "taskId": "subagent-2",
            "task": {
                "id": "subagent-2", "runtime": "subagent", "status": "completed",
                "roleId": "builder_executor", "taskKey": "20261129-hermes-builder-001",
                "title": "Inspect API", "lastToolName": "read_file", "toolUseCount": 4,
                "terminalSummary": "Found the route registration point.",
            },
        }, int(now * 1000) + 1, None)
        tasks = [event for event in seen if event["type"] == "helper.task"]
        task = tasks[-1]
        self.assertEqual(("builder_executor", "completed", "read_file"),
                         (task["role"], task["status"], task["tool"]))
        self.assertEqual("20261129-hermes-builder-001", task["taskKey"])
        self.assertEqual("Found the route registration point.", task["result"])


if __name__ == "__main__":
    unittest.main()
