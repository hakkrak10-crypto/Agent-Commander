import unittest

from ai_commander.core.models import ValidationStatus
from ai_commander.intelligence.resource_intelligence import producer_report
from ai_commander.memory.project_store import ProjectStore


class ResourceTests(unittest.TestCase):
    def test_report_uses_observed_results_and_labels_evidence(self):
        store = ProjectStore(":memory:")
        pid = store.create_project("P")
        a = store.add_producer("a", "simulated", ["code"], 1.0)
        b = store.add_producer("b", "simulated", ["redaction"], 0.2)
        task = store.add_task(pid, "T", "", [])
        for status, cost in [(ValidationStatus.CONTROLES_REUSSIS, 2.0), (ValidationStatus.ECHEC, 2.0),
                             (ValidationStatus.VALIDE_UTILISATEUR, 2.0)]:
            m = store.create_mission(pid, task, a, "b")
            d = store.add_deliverable(m, 1, "x", True)
            store.add_evaluation(d, status, {})
            store.add_usage(pid, a, m, cost, False)
        rows = {r["producteur"]: r for r in producer_report(store)}
        self.assertEqual(rows["a"]["tentatives"], 3)
        self.assertEqual(rows["a"]["reussites"], 2)
        self.assertEqual(rows["a"]["echecs"], 1)
        self.assertAlmostEqual(rows["a"]["cout_par_reussite"], 3.0)
        self.assertEqual(rows["a"]["preuve"], "observee")
        self.assertEqual(rows["b"]["preuve"], "inconnue")
        self.assertIsNone(rows["b"]["cout_par_reussite"])
        self.assertEqual([r["producteur"] for r in producer_report(store, "redaction")], ["b"])
        store.close()


if __name__ == "__main__":
    unittest.main()
