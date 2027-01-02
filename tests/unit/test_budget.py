"""v0.14 etape 2 : le budget se verifie AVANT de depenser, et le cout se lit par mission.

La regle existait au moment de l'envoi d'une mission ; elle manquait la ou
l'argent part vraiment d'abord : la planification et la discussion. Et le cout
d'une mission n'etait lisible nulle part.
"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from ai_commander.config import settings
from ai_commander.core.commander import Commander
from ai_commander.core.errors import BudgetExceeded
from ai_commander.core.models import TaskStatus
from ai_commander.integrations.llm import FakeLLM, cost_of, estimate_call_cost, estimate_cost
from ai_commander.intelligence import planner
from ai_commander.intelligence.chat import ChatEngine
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry

PLAN = {"strategie": "s", "risques": [],
        "taches": [{"titre": "t", "criteres": ["contient: a"], "depend_de": []}]}
PRIX = {"AI_COMMANDER_PRICE_IN": "3", "AI_COMMANDER_PRICE_OUT": "15"}


def tour(texte: str = "ok") -> str:
    return json.dumps({"langue": "fr", "reponse": texte, "action": None, "resume": ""},
                      ensure_ascii=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store)
        self.engine = MissionEngine(self.cmd, self.registry)
        self.p = self.cmd.create_project("P", "un projet de test")

    def tearDown(self):
        self.store.close()

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.store.list_events(self.p.id)]


class EstimationTests(unittest.TestCase):
    def test_estimation_par_les_prix_configure(self):
        with mock.patch.dict(os.environ, PRIX):
            self.assertAlmostEqual(estimate_cost(1_000_000, 0), 3.0)
            self.assertAlmostEqual(estimate_cost(0, 1_000_000), 15.0)
            # borne haute : la sortie compte le plafond demande, pas une sortie courte supposee
            court = estimate_call_cost("un prompt", 100)
            long = estimate_call_cost("un prompt", 3000)
            self.assertLess(court, long)

    def test_sans_prix_l_estimation_vaut_zero(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PRICE_IN": "0",
                                          "AI_COMMANDER_PRICE_OUT": "0"}):
            self.assertEqual(estimate_cost(10_000, 10_000), 0.0)
            self.assertEqual(cost_of(FakeLLM(["x"]).complete("s", "u")), 0.0)


class BudgetAvantPlanificationTests(Base):
    def test_planification_refusee_avant_l_appel(self):
        self.cmd.set_budget(self.p.id, 0.001)
        llm = FakeLLM([json.dumps(PLAN)], offline=False)
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            with self.assertRaises(BudgetExceeded):
                planner.propose_plan(llm, self.cmd, self.p.id)
        self.assertEqual(llm.calls, [])                       # le modele n'a jamais ete appele
        self.assertIsNone(self.store.get_setting(f"plan:{self.p.id}"))
        self.assertEqual(self.cmd.total_spent(self.p.id), 0.0)
        self.assertIn("budget_depasse", self.kinds())

    def test_planification_acceptee_dans_le_budget(self):
        self.cmd.set_budget(self.p.id, 10.0)
        llm = FakeLLM([json.dumps(PLAN)], offline=False)
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            plan = planner.propose_plan(llm, self.cmd, self.p.id)
        self.assertEqual(len(plan.tasks), 1)
        self.assertEqual(len(llm.calls), 1)
        self.assertGreater(self.cmd.total_spent(self.p.id), 0.0)

    def test_le_budget_compte_ce_qui_est_deja_depense(self):
        self.cmd.set_budget(self.p.id, 0.05)
        self.store.add_usage(self.p.id, None, None, 0.04, False, 0, 0)
        llm = FakeLLM([json.dumps(PLAN)], offline=False)
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            with self.assertRaises(BudgetExceeded) as refus:
                planner.propose_plan(llm, self.cmd, self.p.id)
        self.assertIn("0.0400", str(refus.exception))
        self.assertEqual(llm.calls, [])

    def test_sans_budget_aucune_verification(self):
        self.assertIsNone(self.store.get_project(self.p.id).budget)
        llm = FakeLLM([json.dumps(PLAN)], offline=False)
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            planner.propose_plan(llm, self.cmd, self.p.id)
        self.assertNotIn("budget_depasse", self.kinds())

    def test_modele_factice_non_facture_non_bloque(self):
        # Le demonstrateur et les tests tournent avec un modele factice : cout connu, zero.
        self.cmd.set_budget(self.p.id, 0.0)
        planner.propose_plan(FakeLLM([json.dumps(PLAN)]), self.cmd, self.p.id)
        self.assertNotIn("budget_depasse", self.kinds())


class BudgetAvantDiscussionTests(Base):
    def test_un_tour_refuse_avant_l_appel_et_sans_conversation_vide(self):
        self.cmd.set_budget(self.p.id, 0.001)
        llm = FakeLLM([tour("bonjour")], offline=False)
        chat = ChatEngine(self.cmd, self.engine, llm)
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            with self.assertRaises(BudgetExceeded):
                chat.send(self.p.id, "bonjour")
        self.assertEqual(llm.calls, [])
        self.assertEqual(self.store.list_chat_sessions(self.p.id), [])   # rien de cree

    def test_un_tour_passe_dans_le_budget(self):
        self.cmd.set_budget(self.p.id, 10.0)
        chat = ChatEngine(self.cmd, self.engine, FakeLLM([tour("bonjour")], offline=False))
        with mock.patch.object(settings, "prices_configured", return_value=True), \
                mock.patch.dict(os.environ, PRIX):
            self.assertEqual(chat.send(self.p.id, "bonjour").text, "bonjour")
        self.assertGreater(self.cmd.total_spent(self.p.id), 0.0)


class BudgetMissionTests(Base):
    def test_la_mission_verifie_le_budget_avec_le_cout_declare(self):
        self.registry.register("sim", "simulated", ["redaction"], est_cost=2.0)
        task = self.cmd.add_task(self.p.id, "T", "contient: a")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        auth = self.cmd.request_authorization(self.p.id, send_action("sim"))
        self.cmd.decide_authorization(auth.id, True)
        self.cmd.set_budget(self.p.id, 1.0)
        mission = self.engine.create_mission(task.id, "sim")
        with self.assertRaises(BudgetExceeded):
            self.engine.run_mission(mission.id)
        detail = [e["detail"] for e in self.store.list_events(self.p.id)
                  if e["kind"] == "budget_depasse"]
        self.assertTrue(any(f"mission #{mission.id}" in d for d in detail))
        self.assertEqual(self.cmd.total_spent(self.p.id), 0.0)


class CoutParMissionTests(Base):
    def test_cout_lisible_par_mission_et_hors_mission(self):
        self.registry.register("sim", "simulated", ["redaction"], est_cost=0.5)
        task = self.cmd.add_task(self.p.id, "T", "contient: a")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        auth = self.cmd.request_authorization(self.p.id, send_action("sim"))
        self.cmd.decide_authorization(auth.id, True)
        mission = self.engine.create_mission(task.id, "sim")
        self.engine.run_mission(mission.id)
        self.store.add_usage(self.p.id, None, None, 0.02, False, 100, 50)  # planification

        lignes = self.store.usage_by_mission(self.p.id)
        self.assertEqual(len(lignes), 2)
        mission_ligne = [x for x in lignes if x["mission_id"] == mission.id][0]
        self.assertEqual(mission_ligne["tache_id"], task.id)
        self.assertEqual(mission_ligne["producteur"], "sim")
        self.assertAlmostEqual(mission_ligne["cout"], 0.5)
        hors = [x for x in lignes if x["mission_id"] is None][0]
        self.assertAlmostEqual(hors["cout"], 0.02)
        self.assertEqual(hors["tokens_in"], 100)


class CoutCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cout-")
        self.db = f"{self.tmp}/t.db"
        self.env = mock.patch.dict(os.environ, {
            "AI_COMMANDER_DB": self.db, "AI_COMMANDER_WORKSPACE": f"{self.tmp}/ws"})
        self.env.start()
        import ai_commander.interfaces.cli.main as cli
        self.cli = cli

    def tearDown(self):
        self.env.stop()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_cost_affiche_le_cout_par_mission(self):
        self.run_cli("project-create", "P")
        store = ProjectStore(self.db)
        try:
            store.add_usage(1, None, None, 0.03, False, 10, 5)
        finally:
            store.close()
        code, out, _ = self.run_cli("cost", "1")
        self.assertEqual(code, 0)
        self.assertIn("Cout par mission :", out)
        self.assertIn("hors mission", out)
        self.assertIn("0.0300", out)


if __name__ == "__main__":
    unittest.main()
