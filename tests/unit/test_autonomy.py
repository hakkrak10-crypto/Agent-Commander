import tempfile
import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.errors import PermissionDenied, StopActive
from ai_commander.core.models import MissionStatus, TaskStatus
from ai_commander.execution.command_gateway import ACTION_RUN, CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.intelligence.evaluation import VerificationEngine
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.contracts import MissionResult
from ai_commander.producers.registry import ProducerRegistry


class NeverGood:
    def send(self, request):
        return MissionResult(content="rien d'utile", claimed_success=True)


class AutonomyTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store)
        self.engine = MissionEngine(self.cmd, self.registry, max_attempts=3)
        self.tmp = tempfile.TemporaryDirectory()
        self.verifier = VerificationEngine(self.cmd, CommandGateway(self.cmd, Sandbox(self.tmp.name)))
        self.p = self.cmd.create_project("P")
        self.registry.register("sim", "simulated", ["redaction"], est_cost=0.5)
        self.task = self.cmd.add_task(self.p.id, "T", "contient: alpha\ncontient: beta")
        self.cmd.set_task_status(self.task.id, TaskStatus.PRETE)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    # ---- modes et autorisations permanentes
    def test_default_mode_is_assisted_and_grants_are_ignored(self):
        self.assertEqual(self.cmd.get_mode(self.p.id), "assiste")
        self.cmd.add_grant(self.p.id, "envoyer_mission:*")
        self.assertFalse(self.cmd.is_allowed(self.p.id, send_action("sim")))
        with self.assertRaises(PermissionDenied):
            self.cmd.require_permission(self.p.id, send_action("sim"))

    def test_authorized_mode_uses_grants_with_limits_and_trace(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, "envoyer_mission:sim", max_uses=2)
        for _ in range(2):
            self.cmd.require_permission(self.p.id, send_action("sim"))
        with self.assertRaises(PermissionDenied):
            self.cmd.require_permission(self.p.id, send_action("sim"))
        kinds = [e["kind"] for e in self.store.list_events(self.p.id)]
        self.assertEqual(kinds.count("autorisation_permanente_utilisee"), 2)

    def test_wildcard_grant_and_revocation(self):
        self.cmd.set_mode(self.p.id, "autorise")
        g = self.cmd.add_grant(self.p.id, "envoyer_mission:*")
        self.assertTrue(self.cmd.is_allowed(self.p.id, "envoyer_mission:autre"))
        self.assertFalse(self.cmd.is_allowed(self.p.id, ACTION_RUN))
        self.cmd.revoke_grant(g.id)
        self.assertFalse(self.cmd.is_allowed(self.p.id, "envoyer_mission:autre"))

    def test_explicit_denial_beats_standing_grant(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, ACTION_RUN)
        a = self.cmd.request_authorization(self.p.id, ACTION_RUN)
        self.cmd.decide_authorization(a.id, approve=False)
        self.assertFalse(self.cmd.is_allowed(self.p.id, ACTION_RUN))

    def test_back_to_assisted_disables_grants(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, ACTION_RUN)
        self.assertTrue(self.cmd.is_allowed(self.p.id, ACTION_RUN))
        self.cmd.set_mode(self.p.id, "assiste")
        self.assertFalse(self.cmd.is_allowed(self.p.id, ACTION_RUN))

    def test_invalid_mode_and_grants_rejected(self):
        with self.assertRaises(ValueError):
            self.cmd.set_mode(self.p.id, "libre")
        for bad in ("", "a b"):
            with self.assertRaises(ValueError):
                self.cmd.add_grant(self.p.id, bad)
        with self.assertRaises(ValueError):
            self.cmd.add_grant(self.p.id, "x", max_uses=0)

    # ---- autopilot
    def test_autopilot_refused_in_assisted_mode(self):
        with self.assertRaises(PermissionDenied):
            self.engine.autopilot(self.task.id, "sim", self.verifier)

    def test_autopilot_corrects_then_stops_at_human_validation(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, "envoyer_mission:sim")
        report = self.engine.autopilot(self.task.id, "sim", self.verifier)
        self.assertEqual(report["etat"], "pret_a_valider")
        self.assertEqual(report["tentatives"], 2)                      # 1re tentative imparfaite, puis correction
        self.assertEqual(self.store.get_task(self.task.id).status, TaskStatus.A_VERIFIER)   # JAMAIS validee seule
        self.assertNotEqual(self.store.get_task(self.task.id).status, TaskStatus.VALIDEE)

    def test_autopilot_stops_when_permission_is_missing(self):
        self.cmd.set_mode(self.p.id, "autorise")
        report = self.engine.autopilot(self.task.id, "sim", self.verifier)
        self.assertEqual(report["etat"], "arret")
        self.assertIn("non autorisee", report["raison"])
        self.assertEqual(self.store.list_deliverables(report["mission_id"]), [])

    def test_autopilot_stops_on_budget(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, "envoyer_mission:*")
        self.cmd.set_budget(self.p.id, 0.6)                             # un seul appel a 0.5 passe, pas le second
        report = self.engine.autopilot(self.task.id, "sim", self.verifier)
        self.assertEqual(report["etat"], "arret")
        self.assertIn("Budget", report["raison"])

    def test_autopilot_respects_grant_use_limit(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, "envoyer_mission:sim", max_uses=1)
        report = self.engine.autopilot(self.task.id, "sim", self.verifier)
        self.assertEqual(report["etat"], "arret")
        self.assertEqual(report["tentatives"], 1)

    def test_autopilot_stops_at_attempt_limit_and_records_lesson(self):
        engine = MissionEngine(self.cmd, self.registry, max_attempts=2)
        self.registry.set_adapter("sim", NeverGood())
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.add_grant(self.p.id, "envoyer_mission:sim")
        report = engine.autopilot(self.task.id, "sim", self.verifier)
        self.assertEqual(report["etat"], "arret")
        self.assertEqual(self.store.get_mission(report["mission_id"]).status, MissionStatus.BLOQUEE)
        lessons = self.cmd.memory.list_items("strategique", self.p.id)
        self.assertEqual(len(lessons), 1)
        self.assertIn("bloquee", lessons[0].content)

    def test_autopilot_respects_emergency_stop(self):
        self.cmd.set_mode(self.p.id, "autorise")
        self.cmd.set_stopped(True)
        with self.assertRaises(StopActive):
            self.engine.autopilot(self.task.id, "sim", self.verifier)

    def test_autopilot_requires_prete_or_a_corriger(self):
        self.cmd.set_mode(self.p.id, "autorise")
        t2 = self.cmd.add_task(self.p.id, "T2")
        with self.assertRaises(ValueError):
            self.engine.autopilot(t2.id, "sim", self.verifier)


if __name__ == "__main__":
    unittest.main()
