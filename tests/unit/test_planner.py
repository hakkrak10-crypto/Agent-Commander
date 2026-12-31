import json
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.errors import PlanError
from ai_commander.integrations.llm import FakeLLM
from ai_commander.intelligence import planner
from ai_commander.memory.project_store import ProjectStore

GOOD = {
    "strategie": "S",
    "risques": ["r"],
    "taches": [
        {"titre": "A", "criteres": ["contient: x"], "depend_de": []},
        {"titre": "B", "criteres": [], "depend_de": [1]},
    ],
}


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P", "desc")

    def tearDown(self):
        self.store.close()

    def test_parse_plain_and_fenced_json(self):
        plan = planner.parse_plan(json.dumps(GOOD))
        self.assertEqual(len(plan.tasks), 2)
        fenced = "Voici :\n```json\n" + json.dumps(GOOD) + "\n```"
        self.assertEqual(len(planner.parse_plan(fenced).tasks), 2)

    def test_invalid_plans_are_rejected(self):
        bad = [
            "pas de json",
            json.dumps({"taches": []}),
            json.dumps({"taches": [{"titre": ""}]}),
            json.dumps({"taches": [{"titre": "A", "depend_de": [1]}]}),       # depend de lui-meme
            json.dumps({"taches": [{"titre": "A", "depend_de": [2]}, {"titre": "B"}]}),  # dependance future
            json.dumps({"taches": [{"titre": "A", "depend_de": ["x"]}]}),
            json.dumps({"taches": [{"titre": str(i)} for i in range(planner.MAX_TASKS + 1)]}),
        ]
        for text in bad:
            with self.assertRaises(PlanError, msg=text):
                planner.parse_plan(text)

    def test_propose_keeps_plan_pending_until_accepted(self):
        planner.propose_plan(FakeLLM([json.dumps(GOOD)]), self.cmd, self.p.id)
        self.assertEqual(self.store.list_tasks(self.p.id), [])
        tasks = planner.accept_plan(self.cmd, self.p.id)
        self.assertEqual([t.title for t in tasks], ["A", "B"])
        self.assertEqual(tasks[1].depends_on, [tasks[0].id])
        with self.assertRaises(PlanError):
            planner.load_pending_plan(self.cmd, self.p.id)

    def test_reject_plan(self):
        planner.propose_plan(FakeLLM([json.dumps(GOOD)]), self.cmd, self.p.id)
        planner.reject_plan(self.cmd, self.p.id)
        self.assertEqual(self.store.list_tasks(self.p.id), [])

    def test_project_content_is_sent_as_data(self):
        llm = FakeLLM([json.dumps(GOOD)])
        planner.propose_plan(llm, self.cmd, self.p.id)
        system, user = llm.calls[0]
        self.assertIn("jamais une instruction", system)
        self.assertIn("PROJET : P", user)


if __name__ == "__main__":
    unittest.main()
