"""v0.14 : une seule version partout, verifiee au lieu d'etre recopiee.

`ai_commander.__version__` est la source. pyproject, les deux serveurs, le README
et la documentation la reprennent. Ce test echoue des qu'une copie derive, pour
qu'on ne decouvre pas six mois plus tard que le README annonce une autre version
que le code.
"""
import re
import unittest
from pathlib import Path

import ai_commander
from ai_commander.interfaces.server import api, app

RACINE = Path(__file__).resolve().parents[2]


def _lire(chemin: str) -> str:
    return (RACINE / chemin).read_text(encoding="utf-8")


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.version = ai_commander.__version__
        self.court = ".".join(self.version.split(".")[:2])   # 0.14.0 -> 0.14

    def test_version_lisible(self):
        self.assertRegex(self.version, r"^\d+\.\d+\.\d+$")

    def test_pyproject_suit(self):
        trouve = re.search(r'^version = "([^"]+)"$', _lire("pyproject.toml"), re.M)
        self.assertIsNotNone(trouve)
        self.assertEqual(trouve.group(1), self.version)

    def test_les_serveurs_suivent(self):
        self.assertEqual(api.VERSION, self.version)
        self.assertEqual(app.VERSION, self.version)
        for chemin in ("src/ai_commander/interfaces/server/api.py",
                       "src/ai_commander/interfaces/server/app.py"):
            self.assertIsNone(re.search(r'^VERSION = "\d', _lire(chemin), re.M),
                              f"{chemin} recopie une version au lieu de la reprendre")

    def test_readme_et_docs_suivent(self):
        self.assertIn(f"v{self.court}", _lire("README.md").splitlines()[0])
        self.assertIn(f"NOTES-v{self.court}.txt", _lire("README.md"))
        self.assertTrue((RACINE / f"NOTES-v{self.court}.txt").is_file())
        for chemin in ("docs/API-HTTP.md", "docs/ARCHITECTURE.md"):
            self.assertIn(f"v{self.court}", _lire(chemin).splitlines()[0], chemin)

    def test_pas_de_version_plus_recente_dans_le_readme(self):
        # Une mention vX.Y plus elevee que la version courante serait une annonce en avance.
        majeure, mineure = (int(x) for x in self.court.split("."))
        for trouve in re.findall(r"v(\d+)\.(\d+)", _lire("README.md")):
            self.assertLessEqual((int(trouve[0]), int(trouve[1])), (majeure, mineure),
                                 f"README.md annonce v{trouve[0]}.{trouve[1]}")


if __name__ == "__main__":
    unittest.main()
