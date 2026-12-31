import unittest

from ai_commander.core.commander import Commander
from ai_commander.core.models import MissionStatus, TaskStatus
from ai_commander.intelligence.reporting import build_bilan, render_bilan
from ai_commander.memory.project_store import ProjectStore


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("Projet")
        self.store.add_producer("prod", "simulated", [], 0.0)

    def tearDown(self):
        self.store.close()

    def test_empty_project(self):
        b = build_bilan(self.cmd, self.p.id)
        self.assertEqual(b["etat"], "non demarre (aucune tache)")

    def test_states_are_distinguished_and_never_certified(self):
        t1 = self.cmd.add_task(self.p.id, "Faite")
        t2 = self.cmd.add_task(self.p.id, "A juger", "Ton agreable")
        t3 = self.cmd.add_task(self.p.id, "Pas commencee", depends_on=[t1.id])
        self.cmd.set_task_status(t1.id, TaskStatus.VALIDEE)
        m = self.store.create_mission(self.p.id, t2.id, 1, "b")
        self.store.update_mission(m, status=MissionStatus.A_VERIFIER, attempt=1)
        d = self.store.add_deliverable(m, 1, "x", True)
        from ai_commander.core.models import ValidationStatus
        self.store.add_evaluation(d, ValidationStatus.EXAMEN_PARTIEL, {"jugement_humain": ["Ton agreable"], "controles": []})
        self.cmd.set_task_status(t2.id, TaskStatus.A_VERIFIER)
        b = build_bilan(self.cmd, self.p.id)
        by_id = {t["id"]: t for t in b["taches"]}
        self.assertIn("termine", by_id[t1.id]["reste"])
        self.assertIn("ta validation", by_id[t2.id]["reste"])
        self.assertIn("Ton agreable", by_id[t2.id]["reste"])
        self.assertEqual(by_id[t2.id]["controle"], "examen_partiel")
        self.assertIn("prete a lancer", by_id[t3.id]["reste"])
        self.assertEqual(b["compteurs"], {"valide": 1, "a_valider": 1, "en_cours": 0, "bloque": 0, "non_demarre": 1})
        text = render_bilan(b)
        self.assertNotIn("certifi", text.lower())
        self.assertIn("seule ta validation", text)

    def test_everything_validated_is_realised(self):
        t = self.cmd.add_task(self.p.id, "T")
        self.cmd.set_task_status(t.id, TaskStatus.VALIDEE)
        self.assertIn("realise", build_bilan(self.cmd, self.p.id)["etat"])

    def test_impossible_conditions_are_reported(self):
        t = self.cmd.add_task(self.p.id, "Bloquee")
        t2 = self.cmd.add_task(self.p.id, "Depend", depends_on=[t.id])
        self.cmd.set_task_status(t.id, TaskStatus.BLOQUEE)
        self.cmd.set_budget(self.p.id, 1.0)
        self.store.add_usage(self.p.id, 1, None, 1.0, False)
        b = build_bilan(self.cmd, self.p.id)
        self.assertEqual(b["etat"], "impossible dans les conditions actuelles")
        joined = " ".join(b["impossible"])
        self.assertIn("Budget epuise", joined)
        self.assertIn(f"Tache #{t2.id} ne peut pas demarrer", joined)

    def test_attention_points(self):
        self.cmd.add_task(self.p.id, "T")
        self.cmd.request_authorization(self.p.id, "executer_commande")
        self.cmd.set_stopped(True)
        self.store.set_setting(f"plan:{self.p.id}", "{}")
        self.cmd.set_budget(self.p.id, 10)
        self.store.add_usage(self.p.id, 1, None, 8.5, False)
        points = " | ".join(build_bilan(self.cmd, self.p.id)["blocages"])
        for expected in ("Arret d'urgence", "plan propose", "Autorisation en attente", "Budget consomme a 85"):
            self.assertIn(expected, points)

    def test_short_style_lists_next_actions(self):
        self.cmd.add_task(self.p.id, "T")
        text = render_bilan(build_bilan(self.cmd, self.p.id), short=True)
        self.assertIn("Prochaines actions", text)
        self.assertNotIn("controle automatique", text)


if __name__ == "__main__":
    unittest.main()
