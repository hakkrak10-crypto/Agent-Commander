import os
import tempfile
import unittest

from ai_commander.core.commander import Commander, DependencyError, PermissionDenied
from ai_commander.core.errors import BudgetExceeded, StopActive
from ai_commander.core.models import TaskStatus
from ai_commander.memory.project_store import ProjectStore


class CommanderTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.project = self.cmd.create_project("Demo", "Projet de test")

    def tearDown(self):
        self.store.close()

    def test_project_keeps_objectives_and_constraints(self):
        self.cmd.add_objective(self.project.id, "Objectif A")
        self.cmd.add_constraint(self.project.id, "Budget limite")
        s = self.cmd.summary(self.project.id)
        self.assertEqual(s["objectifs"], ["Objectif A"])
        self.assertEqual(s["contraintes"], ["Budget limite"])

    def test_project_survives_reopening(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.db")
            store1 = ProjectStore(path)
            p = Commander(store1).create_project("Persistant")
            Commander(store1).add_objective(p.id, "Ne pas perdre le contexte")
            Commander(store1).set_budget(p.id, 5.5)
            store1.close()
            store2 = ProjectStore(path)
            s = Commander(store2).summary(p.id)
            store2.close()
            self.assertEqual(s["projet"].name, "Persistant")
            self.assertEqual(s["objectifs"], ["Ne pas perdre le contexte"])
            self.assertEqual(s["budget"], 5.5)

    def test_dependent_task_cannot_start_before_prerequisite_is_validated(self):
        t1 = self.cmd.add_task(self.project.id, "Exigences")
        t2 = self.cmd.add_task(self.project.id, "Ecrans", depends_on=[t1.id])
        with self.assertRaises(DependencyError):
            self.cmd.set_task_status(t2.id, TaskStatus.PRETE)
        self.cmd.set_task_status(t1.id, TaskStatus.VALIDEE)
        self.assertEqual(self.cmd.set_task_status(t2.id, TaskStatus.PRETE).status, TaskStatus.PRETE)

    def test_ready_tasks(self):
        t1 = self.cmd.add_task(self.project.id, "A")
        t2 = self.cmd.add_task(self.project.id, "B", depends_on=[t1.id])
        self.assertEqual([t.id for t in self.cmd.ready_tasks(self.project.id)], [t1.id])
        self.cmd.set_task_status(t1.id, TaskStatus.VALIDEE)
        self.assertEqual([t.id for t in self.cmd.ready_tasks(self.project.id)], [t2.id])

    def test_invalid_dependency_rejected(self):
        with self.assertRaises(ValueError):
            self.cmd.add_task(self.project.id, "X", depends_on=[999])

    def test_actions_denied_by_default(self):
        with self.assertRaises(PermissionDenied):
            self.cmd.require_permission(self.project.id, "envoyer_mission")

    def test_pending_authorization_does_not_allow(self):
        self.cmd.request_authorization(self.project.id, "envoyer_mission")
        self.assertFalse(self.cmd.is_allowed(self.project.id, "envoyer_mission"))

    def test_approve_then_deny_latest_decision_wins(self):
        a1 = self.cmd.request_authorization(self.project.id, "publier")
        self.cmd.decide_authorization(a1.id, approve=True)
        self.assertTrue(self.cmd.is_allowed(self.project.id, "publier"))
        a2 = self.cmd.request_authorization(self.project.id, "publier")
        self.cmd.decide_authorization(a2.id, approve=False)
        self.assertFalse(self.cmd.is_allowed(self.project.id, "publier"))

    def test_authorization_cannot_be_decided_twice(self):
        a = self.cmd.request_authorization(self.project.id, "x")
        self.cmd.decide_authorization(a.id, approve=True)
        with self.assertRaises(ValueError):
            self.cmd.decide_authorization(a.id, approve=False)

    def test_events_are_logged(self):
        self.cmd.add_task(self.project.id, "Tache")
        kinds = [e["kind"] for e in self.store.list_events(self.project.id)]
        self.assertIn("projet_cree", kinds)
        self.assertIn("tache_creee", kinds)

    def test_negative_budget_rejected(self):
        with self.assertRaises(ValueError):
            self.cmd.set_budget(self.project.id, -1)

    def test_emergency_stop_toggle(self):
        self.cmd.ensure_running()
        self.cmd.set_stopped(True)
        with self.assertRaises(StopActive):
            self.cmd.ensure_running()
        self.cmd.set_stopped(False)
        self.cmd.ensure_running()

    def test_validate_requires_a_verifier_unless_forced(self):
        t = self.cmd.add_task(self.project.id, "T")
        with self.assertRaises(ValueError):
            self.cmd.validate_task(t.id)
        self.assertEqual(self.cmd.validate_task(t.id, force=True).status, TaskStatus.VALIDEE)


if __name__ == "__main__":
    unittest.main()
