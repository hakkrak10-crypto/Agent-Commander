import unittest

from ai_commander.core.models import TaskStatus, ValidationStatus
from ai_commander.interfaces.cli.demo import run_demo


class DemoTests(unittest.TestCase):
    def test_full_chain_runs_and_ends_validated(self):
        lines = []
        commander = run_demo(out=lines.append)
        try:
            tasks = commander.store.list_tasks(1)
            self.assertEqual([t.status for t in tasks], [TaskStatus.VALIDEE, TaskStatus.VALIDEE])
            text = "\n".join(lines)
            self.assertIn("echec", text)                  # la 1re tentative echoue
            self.assertIn("controles_reussis", text)      # la correction reussit
            self.assertIn("NON confirme", text)           # l'annonce du producteur n'est pas crue
            self.assertGreater(commander.total_spent(1), 0)
            for mission in commander.store.list_missions(1):
                self.assertEqual(mission.attempt, 2)
                ev = commander.store.latest_evaluation_for_mission(mission.id)
                self.assertEqual(ev.status, ValidationStatus.VALIDE_UTILISATEUR)
        finally:
            commander.store.close()


if __name__ == "__main__":
    unittest.main()
