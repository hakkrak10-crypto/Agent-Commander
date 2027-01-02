"""Prix non configures : un avertissement unique, puis blocage jusqu'a approbation explicite.

Decision de l'utilisateur (2 janvier 2027) : aucune action facturee ne demarre sur un cout
inconnu, et l'avertissement ne se repete pas a chaque tache.
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from ai_commander.config import settings
from ai_commander.core.commander import COST_ACTION, COST_APPROVAL_HOURS, Commander
from ai_commander.core.errors import CostUnknown, PermissionDenied
from ai_commander.core.models import AuthDecision, MissionStatus, TaskStatus
from ai_commander.integrations.llm import FakeLLM
from ai_commander.intelligence import planner
from ai_commander.intelligence.chat import ChatEngine
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry

PLAN = {"strategie": "s", "risques": [],
        "taches": [{"titre": "t", "criteres": ["contient: a"], "depend_de": []}]}


def tour(reponse: str = "ok") -> str:
    return json.dumps({"langue": "fr", "reponse": reponse, "action": None, "resume": ""})


class PriceSettingsTests(unittest.TestCase):
    def test_les_deux_prix_sont_necessaires(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PRICE_IN": "3", "AI_COMMANDER_PRICE_OUT": "0"}):
            self.assertFalse(settings.prices_configured())  # un cout partiel est un cout inconnu
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PRICE_IN": "3", "AI_COMMANDER_PRICE_OUT": "15"}):
            self.assertTrue(settings.prices_configured())
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PRICE_IN": "0", "AI_COMMANDER_PRICE_OUT": "0"}):
            self.assertFalse(settings.prices_configured())

    def test_duree_par_defaut_et_valeurs_invalides(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": ""}):
            self.assertEqual(settings.cost_approval_hours(), 24.0)
        for bad in ("0", "-3", "abc", "  "):
            with mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": bad}):
                self.assertEqual(settings.cost_approval_hours(), 24.0, bad)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": "6"}):
            self.assertEqual(settings.cost_approval_hours(), 6.0)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": "0.5"}):
            self.assertEqual(settings.cost_approval_hours(), 0.5)

    def test_cost_unknown_est_une_permission_refusee(self):
        # L'autopilot s'arrete proprement sur cette erreur au lieu de forcer.
        self.assertTrue(issubclass(CostUnknown, PermissionDenied))


class CostGateTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(
            self.store, llm_factory=lambda: FakeLLM(["livrable"], offline=False))
        self.engine = MissionEngine(self.cmd, self.registry)
        self.p = self.cmd.create_project("P")

    def tearDown(self):
        self.store.close()

    def warnings(self) -> list[dict]:
        return [e for e in self.store.list_events(self.p.id) if e["kind"] == "cout_inconnu_avertissement"]

    def pending(self) -> list:
        return [a for a in self.store.list_authorizations(self.p.id)
                if a.action == COST_ACTION and a.decision == AuthDecision.EN_ATTENTE]

    def chat(self, *reponses: str) -> ChatEngine:
        return ChatEngine(self.cmd, self.engine, FakeLLM(list(reponses), offline=False))

    def backdate(self, auth_id: int, hours: float) -> None:
        """Vieillit une decision d'autorisation (pour tester l'expiration)."""
        stamp = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
        self.store.conn.execute("UPDATE authorizations SET decided_at = ? WHERE id = ?",
                                (stamp, auth_id))
        self.store.conn.commit()

    def approvals(self) -> list:
        return [a for a in self.store.list_authorizations(self.p.id) if a.action == COST_ACTION]

    def expired_events(self) -> list[dict]:
        return [e for e in self.store.list_events(self.p.id) if e["kind"] == "cout_inconnu_expire"]

    def test_avertit_une_fois_puis_bloque_jusqu_a_approbation(self):
        llm = FakeLLM([tour("bonjour")], offline=False)
        chat = ChatEngine(self.cmd, self.engine, llm)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown) as first:
                chat.send(self.p.id, "bonjour")
            self.assertIn("ne se repete pas", str(first.exception))
            self.assertEqual(len(self.warnings()), 1)
            self.assertEqual(len(self.pending()), 1)

            with self.assertRaises(CostUnknown):
                chat.send(self.p.id, "encore")
            self.assertEqual(len(self.warnings()), 1)   # pas de repetition
            self.assertEqual(len(self.pending()), 1)    # une seule demande

            self.assertEqual(llm.calls, [])             # le modele n'a jamais ete appele
            self.assertEqual(self.cmd.total_spent(self.p.id), 0.0)
            self.assertEqual(self.store.list_chat_sessions(self.p.id), [])

        auth = self.pending()[0]
        self.cmd.decide_authorization(auth.id, True)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            reply = chat.send(self.p.id, "bonjour")
        self.assertEqual(reply.text, "bonjour")
        self.assertEqual(len(llm.calls), 1)

    def test_l_approbation_expire_apres_24_heures(self):
        self.assertEqual(COST_APPROVAL_HOURS, 24)
        chat = self.chat(tour("bonjour"), tour("bonjour"), tour("bonjour"))
        env = mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": "24"})
        env.start()
        self.addCleanup(env.stop)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                chat.send(self.p.id, "bonjour")
            self.cmd.decide_authorization(self.pending()[0].id, True)
            # 23 h : l'approbation tient encore
            self.backdate(self.approvals()[0].id, 23)
            reply = chat.send(self.p.id, "bonjour")
            self.assertEqual(reply.text, "bonjour")
            # 25 h : elle a expire, une nouvelle demande est faite et l'avertissement revient une fois
            self.backdate(self.approvals()[0].id, 25)
            with self.assertRaises(CostUnknown) as expired:
                chat.send(self.p.id, "bonjour")
            self.assertIn("expire", str(expired.exception))
            self.assertEqual(len(self.pending()), 1)
            self.assertEqual(len(self.approvals()), 2)
            self.assertEqual(len(self.expired_events()), 1)
            # on reapprouve la nouvelle demande : ca repart
            self.cmd.decide_authorization(self.pending()[0].id, True)
            self.assertEqual(chat.send(self.p.id, "bonjour").text, "bonjour")

    def test_la_duree_est_reglable_par_variable(self):
        chat = self.chat(tour("bonjour"), tour("bonjour"))
        env = mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": "48"})
        env.start()
        self.addCleanup(env.stop)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                chat.send(self.p.id, "bonjour")
            self.cmd.decide_authorization(self.pending()[0].id, True)
            self.backdate(self.approvals()[0].id, 25)      # 25 h : tient encore avec 48 h
            self.assertEqual(chat.send(self.p.id, "bonjour").text, "bonjour")

        env2 = mock.patch.dict(os.environ, {"AI_COMMANDER_COST_APPROVAL_HOURS": "2"})
        env2.start()
        self.addCleanup(env2.stop)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            self.backdate(self.approvals()[0].id, 3)       # 3 h : perimee avec 2 h
            with self.assertRaises(CostUnknown) as expired:
                chat.send(self.p.id, "bonjour")
        self.assertIn("(2 heures)", str(expired.exception))

    def test_un_refus_ne_se_perime_pas(self):
        chat = self.chat(tour("bonjour"))
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                chat.send(self.p.id, "bonjour")
            self.cmd.decide_authorization(self.pending()[0].id, False)
            self.backdate(self.approvals()[0].id, 72)
            with self.assertRaises(CostUnknown) as refused:
                chat.send(self.p.id, "bonjour")
        self.assertIn("refusee", str(refused.exception))
        self.assertEqual(len(self.approvals()), 1)   # aucune nouvelle demande
        self.assertEqual(len(self.warnings()), 1)    # et pas de nouvel avertissement

    def test_prix_configures_ne_bloquent_pas(self):
        chat = self.chat(tour("bonjour"))
        with mock.patch.object(settings, "prices_configured", return_value=True):
            reply = chat.send(self.p.id, "bonjour")
        self.assertEqual(reply.text, "bonjour")
        self.assertEqual(self.warnings(), [])
        self.assertEqual(self.pending(), [])
        self.assertEqual(len(self.store.usage_by_producer(self.p.id)), 1)

    def test_un_refus_bloque_sans_reavertir(self):
        chat = self.chat(tour("bonjour"))
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                chat.send(self.p.id, "bonjour")
            self.cmd.decide_authorization(self.pending()[0].id, False)
            with self.assertRaises(CostUnknown) as refused:
                chat.send(self.p.id, "bonjour")
        self.assertIn("refusee", str(refused.exception))
        self.assertEqual(len(self.warnings()), 1)

    def test_planification_bloquee_si_prix_absents(self):
        llm = FakeLLM([json.dumps(PLAN)], offline=False)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                planner.propose_plan(llm, self.cmd, self.p.id)
        self.assertEqual(llm.calls, [])  # aucun appel facture n'est parti
        self.assertIsNone(self.store.get_setting(f"plan:{self.p.id}"))

    def test_mission_llm_bloquee_si_prix_absents(self):
        self.registry.register("modele", "llm", ["redaction"], est_cost=0.0)
        task = self.cmd.add_task(self.p.id, "T", "contient: a")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        auth = self.cmd.request_authorization(self.p.id, send_action("modele"))
        self.cmd.decide_authorization(auth.id, True)
        mission = self.engine.create_mission(task.id, "modele")
        with mock.patch.object(settings, "prices_configured", return_value=False):
            with self.assertRaises(CostUnknown):
                self.engine.run_mission(mission.id)
        self.assertEqual(self.store.get_mission(mission.id).status, MissionStatus.PRETE)
        self.assertEqual(self.store.list_deliverables(mission.id), [])
        self.assertEqual(self.cmd.total_spent(self.p.id), 0.0)

    def test_mission_simulee_non_concernee(self):
        self.registry.register("sim", "simulated", ["redaction"], est_cost=0.5)
        task = self.cmd.add_task(self.p.id, "T", "contient: a")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        auth = self.cmd.request_authorization(self.p.id, send_action("sim"))
        self.cmd.decide_authorization(auth.id, True)
        mission = self.engine.create_mission(task.id, "sim")
        with mock.patch.object(settings, "prices_configured", return_value=False):
            deliverable = self.engine.run_mission(mission.id)  # cout declare : connu
        self.assertEqual(deliverable.version, 1)
        self.assertEqual(self.warnings(), [])

    def test_modele_factice_non_facture(self):
        # Le demonstrateur et les tests tournent sans prix : le cout est connu, il vaut 0.
        chat = ChatEngine(self.cmd, self.engine, FakeLLM([tour("bonjour")]))
        with mock.patch.object(settings, "prices_configured", return_value=False):
            reply = chat.send(self.p.id, "bonjour")
        self.assertEqual(reply.text, "bonjour")
        self.assertEqual(self.warnings(), [])


if __name__ == "__main__":
    unittest.main()
