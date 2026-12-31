import tempfile
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.models import MissionStatus, TaskStatus, ValidationStatus
from ai_commander.execution.command_gateway import ACTION_RUN, CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.intelligence.evaluation import VerificationEngine, extract_code
from ai_commander.memory.project_store import ProjectStore


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.tmp = tempfile.TemporaryDirectory()
        self.gateway = CommandGateway(self.cmd, Sandbox(self.tmp.name, timeout=5))
        self.verifier = VerificationEngine(self.cmd, self.gateway)
        self.p = self.cmd.create_project("P")
        self.store.add_producer("prod", "simulated", [], 0.0)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def mission_with(self, criteria, content, claimed=True):
        task = self.cmd.add_task(self.p.id, "T", criteria)
        mid = self.store.create_mission(self.p.id, task.id, 1, "brief")
        self.store.add_deliverable(mid, 1, content, claimed)
        return task, mid

    def test_all_automatic_checks_pass(self):
        task, mid = self.mission_with("contient: alpha\nmin_mots: 2", "alpha beta")
        ev = self.verifier.evaluate(mid)
        self.assertEqual(ev.status, ValidationStatus.CONTROLES_REUSSIS)
        self.assertEqual(self.store.get_task(task.id).status, TaskStatus.A_VERIFIER)

    def test_failure_is_reported_and_claim_not_trusted(self):
        task, mid = self.mission_with("contient: alpha", "rien", claimed=True)
        ev = self.verifier.evaluate(mid)
        self.assertEqual(ev.status, ValidationStatus.ECHEC)
        self.assertIn("NON confirme", ev.report["coherence"])
        self.assertEqual(self.store.get_task(task.id).status, TaskStatus.A_CORRIGER)
        self.assertEqual(self.store.get_mission(mid).status, MissionStatus.A_CORRIGER)

    def test_human_criterion_gives_partial_review(self):
        _, mid = self.mission_with("contient: alpha\nTon agreable pour des enfants", "alpha")
        ev = self.verifier.evaluate(mid)
        self.assertEqual(ev.status, ValidationStatus.EXAMEN_PARTIEL)
        self.assertEqual(ev.report["jugement_humain"], ["Ton agreable pour des enfants"])

    def test_only_human_criteria_is_not_verifiable(self):
        _, mid = self.mission_with("Beau design", "x")
        self.assertEqual(self.verifier.evaluate(mid).status, ValidationStatus.NON_VERIFIABLE)

    def test_no_criteria_is_not_verifiable(self):
        _, mid = self.mission_with("", "x")
        self.assertEqual(self.verifier.evaluate(mid).status, ValidationStatus.NON_VERIFIABLE)

    def test_execution_needs_permission(self):
        _, mid = self.mission_with("executer_ok", "print('ok')")
        ev = self.verifier.evaluate(mid)
        self.assertEqual(ev.status, ValidationStatus.NON_VERIFIABLE)
        self.assertIn("non accordee", ev.report["controles"][1]["observation"])

    def test_execution_with_permission(self):
        a = self.cmd.request_authorization(self.p.id, ACTION_RUN)
        self.cmd.decide_authorization(a.id, True)
        _, ok_mid = self.mission_with("executer_ok", "print('ok')")
        self.assertEqual(self.verifier.evaluate(ok_mid).status, ValidationStatus.CONTROLES_REUSSIS)
        _, bad_mid = self.mission_with("executer_ok", "raise SystemExit(3)")
        self.assertEqual(self.verifier.evaluate(bad_mid).status, ValidationStatus.ECHEC)

    def test_python_syntax_check_and_fenced_code(self):
        self.assertEqual(extract_code("texte\n```python\nprint(1)\n```\nfin"), "print(1)\n")
        _, mid = self.mission_with("python_valide", "```python\nprint(1)\n```")
        self.assertEqual(self.verifier.evaluate(mid).status, ValidationStatus.CONTROLES_REUSSIS)
        _, bad = self.mission_with("python_valide", "def (:")
        self.assertEqual(self.verifier.evaluate(bad).status, ValidationStatus.ECHEC)


if __name__ == "__main__":
    unittest.main()
