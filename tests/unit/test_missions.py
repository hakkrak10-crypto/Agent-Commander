import tempfile
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.errors import BudgetExceeded, MissionLimitError, PermissionDenied, ProducerError, StopActive
from ai_commander.core.models import MissionStatus, TaskStatus
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.contracts import MissionResult
from ai_commander.producers.registry import ProducerRegistry


class Boom:
    def send(self, request):
        raise RuntimeError("panne")


class MissionTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store)
        self.engine = MissionEngine(self.cmd, self.registry, max_attempts=2)
        self.p = self.cmd.create_project("P")
        self.registry.register("sim", "simulated", ["redaction"], est_cost=1.0)
        self.task = self.cmd.add_task(self.p.id, "T", "contient: alpha\ncontient: beta")
        self.cmd.set_task_status(self.task.id, TaskStatus.PRETE)

    def tearDown(self):
        self.store.close()

    def allow(self):
        a = self.cmd.request_authorization(self.p.id, send_action("sim"))
        self.cmd.decide_authorization(a.id, True)

    def test_mission_requires_ready_task(self):
        t2 = self.cmd.add_task(self.p.id, "T2")
        with self.assertRaises(ValueError):
            self.engine.create_mission(t2.id, "sim")

    def test_run_without_permission_is_denied(self):
        m = self.engine.create_mission(self.task.id, "sim")
        with self.assertRaises(PermissionDenied):
            self.engine.run_mission(m.id)
        self.assertEqual(self.store.list_deliverables(m.id), [])

    def test_run_collects_unverified_deliverable_and_cost(self):
        self.allow()
        m = self.engine.create_mission(self.task.id, "sim")
        d = self.engine.run_mission(m.id)
        self.assertEqual(d.version, 1)
        self.assertEqual(self.store.get_mission(m.id).status, MissionStatus.RESULTAT_RECU)
        self.assertEqual(self.store.get_task(self.task.id).status, TaskStatus.RESULTAT_RECU)
        self.assertEqual(self.cmd.total_spent(self.p.id), 1.0)

    def test_budget_is_enforced(self):
        self.allow()
        self.cmd.set_budget(self.p.id, 0.5)
        m = self.engine.create_mission(self.task.id, "sim")
        with self.assertRaises(BudgetExceeded):
            self.engine.run_mission(m.id)
        self.assertEqual(self.cmd.total_spent(self.p.id), 0)

    def test_emergency_stop_blocks_missions(self):
        self.allow()
        m = self.engine.create_mission(self.task.id, "sim")
        self.cmd.set_stopped(True)
        with self.assertRaises(StopActive):
            self.engine.run_mission(m.id)

    def test_attempt_limit(self):
        self.allow()
        m = self.engine.create_mission(self.task.id, "sim")
        self.store.update_mission(m.id, attempt=2)
        with self.assertRaises(MissionLimitError):
            self.engine.run_mission(m.id)
        self.assertEqual(self.store.get_mission(m.id).status, MissionStatus.BLOQUEE)

    def test_producer_error_is_traced(self):
        self.allow()
        self.registry.set_adapter("sim", Boom())
        m = self.engine.create_mission(self.task.id, "sim")
        with self.assertRaises(ProducerError):
            self.engine.run_mission(m.id)
        self.assertEqual(self.store.get_mission(m.id).status, MissionStatus.ERREUR)
        kinds = [e["kind"] for e in self.store.list_events(self.p.id)]
        self.assertIn("mission_erreur", kinds)

    def test_unknown_producer_kind_and_duplicates(self):
        with self.assertRaises(ProducerError):
            self.registry.register("x", "inconnu", [])
        with self.assertRaises(ProducerError):
            self.registry.register("sim", "simulated", [])

    def test_real_cost_overrides_estimate(self):
        class Paid:
            def send(self, request):
                return MissionResult(content="ok", cost=2.5, tokens_in=10, tokens_out=20)
        self.allow()
        self.registry.set_adapter("sim", Paid())
        m = self.engine.create_mission(self.task.id, "sim")
        self.engine.run_mission(m.id)
        self.assertEqual(self.cmd.total_spent(self.p.id), 2.5)


if __name__ == "__main__":
    unittest.main()
