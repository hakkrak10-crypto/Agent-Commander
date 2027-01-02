"""Le scenario du short, joue pour de vrai : base neuve, trois executions.

Le script est un livrable a part entiere : il est execute, pas relu. Ce test
verifie les trois promesses du mode d'emploi : la chaine va jusqu'au controle,
elle ne valide jamais a la place de l'utilisateur, et la relancer ne cree rien
en double.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
SCRIPT = RACINE / "scripts" / "scenario-short.sh"
MODULE = "ai_commander.interfaces.cli.main"


class ScenarioShortTests(unittest.TestCase):
    def setUp(self):
        self._dossier = tempfile.TemporaryDirectory()
        self.dossier = Path(self._dossier.name)
        self.base = self.dossier / "commander.db"
        self.env = dict(os.environ)
        self.env.update({
            "AI_COMMANDER_DB": str(self.base),
            "AI_COMMANDER_WORKSPACE": str(self.dossier / "workspace"),
            "COMMANDER": f"{sys.executable} -m {MODULE}",
            "PYTHON": sys.executable,
            "PYTHONPATH": str(RACINE / "src"),
        })
        # Le scenario simule ne doit jamais dependre d'une cle presente sur la machine.
        for nom in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
            self.env.pop(nom, None)

    def tearDown(self):
        self._dossier.cleanup()

    def scenario(self):
        return subprocess.run(["sh", str(SCRIPT)], cwd=str(RACINE), env=self.env,
                              capture_output=True, text=True, timeout=300)

    def commander(self, *arguments):
        return subprocess.run([sys.executable, "-m", MODULE, *arguments], cwd=str(RACINE),
                              env=self.env, capture_output=True, text=True, timeout=120)

    def compter(self, table):
        connexion = sqlite3.connect(self.base)
        try:
            return connexion.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        finally:
            connexion.close()

    def statuts(self):
        connexion = sqlite3.connect(self.base)
        try:
            return dict(connexion.execute("SELECT id, status FROM tasks").fetchall())
        finally:
            connexion.close()

    def test_chaine_complete_sans_validation_automatique(self):
        premier = self.scenario()
        self.assertEqual(premier.returncode, 0, premier.stderr)
        self.assertIn("echec", premier.stdout)            # la 1re tentative est refusee
        self.assertIn("examen_partiel", premier.stdout)   # la correction passe les controles
        self.assertIn("Jugement humain requis", premier.stdout)
        self.assertEqual(self.compter("projects"), 1)
        self.assertEqual(self.compter("tasks"), 3)
        self.assertEqual(self.compter("missions"), 1)
        self.assertEqual(self.compter("deliverables"), 2)
        statuts = self.statuts()
        self.assertEqual(statuts[1], "a_verifier")   # le script ne valide pas
        self.assertEqual(statuts[2], "a_preparer")
        self.assertEqual(statuts[3], "a_preparer")

    def test_relance_ne_duplique_rien_et_reprend_apres_la_validation(self):
        self.assertEqual(self.scenario().returncode, 0)

        second = self.scenario()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.compter("projects"), 1)
        self.assertEqual(self.compter("tasks"), 3)
        self.assertEqual(self.compter("missions"), 1)
        self.assertEqual(self.compter("deliverables"), 2)
        self.assertEqual(self.compter("producers"), 1)
        self.assertEqual(self.compter("authorizations"), 1)

        validation = self.commander("validate", "1")
        self.assertEqual(validation.returncode, 0, validation.stderr)
        troisieme = self.scenario()
        self.assertEqual(troisieme.returncode, 0, troisieme.stderr)
        self.assertEqual(self.compter("missions"), 3)
        statuts = self.statuts()
        self.assertEqual(statuts[1], "validee")
        self.assertEqual(statuts[2], "a_verifier")
        self.assertEqual(statuts[3], "a_verifier")


if __name__ == "__main__":
    unittest.main()
