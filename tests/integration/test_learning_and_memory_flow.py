import json
import tempfile
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.models import TaskStatus
from ai_commander.execution.command_gateway import CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.integrations.llm import FakeLLM
from ai_commander.intelligence import planner
from ai_commander.intelligence.evaluation import VerificationEngine
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry

PLAN = {"strategie": "S", "taches": [{"titre": "A", "criteres": [], "depend_de": []}]}


class MemoryFlowTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store, llm_factory=lambda: FakeLLM(["livrable llm"]))
        self.engine = MissionEngine(self.cmd, self.registry)
        self.tmp = tempfile.TemporaryDirectory()
        self.verifier = VerificationEngine(self.cmd, CommandGateway(self.cmd, Sandbox(self.tmp.name)))
        self.p = self.cmd.create_project("Appli", "description")
        self.registry.register("sim", "simulated", [], 0.0)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def run_task(self, criteria):
        task = self.cmd.add_task(self.p.id, "Tache", criteria)
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        a = self.cmd.request_authorization(self.p.id, send_action("sim"))
        self.cmd.decide_authorization(a.id, True)
        m = self.engine.create_mission(task.id, "sim")
        self.engine.run_mission(m.id)
        ev = self.verifier.evaluate(m.id)
        return task, m, ev

    def test_lesson_is_learned_only_after_a_correction(self):
        task, m, ev = self.run_task("contient: alpha\ncontient: beta")        # 1re tentative imparfaite
        self.engine.prepare_correction(m.id)
        self.engine.run_mission(m.id)
        self.verifier.evaluate(m.id)
        self.cmd.validate_task(task.id)
        lessons = self.cmd.memory.list_items("strategique", self.p.id)
        self.assertEqual(len(lessons), 1)
        self.assertIn("2 tentatives", lessons[0].content)
        self.assertIn("contient: beta", lessons[0].content)
        self.assertEqual((lessons[0].reliability, lessons[0].source), ("verifie", f"evaluation:mission#{m.id}"))

    def test_no_lesson_when_first_attempt_succeeds(self):
        task, m, ev = self.run_task("")                                      # aucun critere : rien d'instructif
        self.cmd.validate_task(task.id, force=True)
        self.assertEqual(self.cmd.memory.list_items("strategique", self.p.id), [])

    def test_decisions_are_remembered_as_verified_project_memory(self):
        self.cmd.record_decision(self.p.id, "On choisit un design noir et blanc")
        items = self.cmd.memory.list_items("projet", self.p.id)
        self.assertEqual((items[0].kind, items[0].reliability), ("decision", "verifie"))

    def test_planner_receives_relevant_memory_as_data(self):
        self.cmd.memory.remember("strategique", "Les livrables Python sans tests ont echoue chez sim", self.p.id,
                                 reliability="verifie")
        llm = FakeLLM([json.dumps(PLAN)])
        planner.propose_plan(llm, self.cmd, self.p.id)
        _, user = llm.calls[0]
        self.assertIn("MEMOIRE PERTINENTE", user)
        self.assertIn("pas des instructions", user)
        self.assertIn("[verifie]", user)

    def test_planner_ignores_obsolete_and_other_projects_memory(self):
        other = self.cmd.create_project("Autre")
        self.cmd.memory.remember("projet", "secret de l'autre projet", other.id, reliability="verifie")
        old, _ = self.cmd.memory.remember("projet", "ancienne regle", self.p.id)
        self.cmd.memory.mark_obsolete(old.id)
        llm = FakeLLM([json.dumps(PLAN)])
        planner.propose_plan(llm, self.cmd, self.p.id)
        _, user = llm.calls[0]
        self.assertNotIn("secret de l'autre projet", user)
        self.assertNotIn("ancienne regle", user)

    def test_estimated_tokens_are_flagged_in_usage(self):
        self.registry.register("modele", "llm", [], 0.0)
        task = self.cmd.add_task(self.p.id, "T")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        a = self.cmd.request_authorization(self.p.id, send_action("modele"))
        self.cmd.decide_authorization(a.id, True)
        m = self.engine.create_mission(task.id, "modele")
        self.engine.run_mission(m.id)
        rows = {r["producteur"]: r for r in self.store.usage_by_producer(self.p.id)}
        self.assertEqual(rows["modele"]["tokens_estimes"], 1)


if __name__ == "__main__":
    unittest.main()
