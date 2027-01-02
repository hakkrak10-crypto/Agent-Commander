"""v0.10 : AI COMMANDER gere un outil externe de lecture (pdftotext)."""
import subprocess
import unittest
from pathlib import Path

from ai_commander.knowledge.external_tools import (
    ExternalTool, ToolRegistry, cross_check, decide_external,
    default_registry, run_pdftotext,
)
from ai_commander.knowledge.pdf_reader import PdfDocument, PdfPage

ORBIS = Path(__file__).resolve().parents[1] / "fixtures" / "ORBIS300_guide_test.pdf"


def fake_doc(pages_text, warnings=None):
    pages = []
    for i, text in enumerate(pages_text, 1):
        pages.append(PdfPage(number=i, text=text,
                             paragraphs=[text],
                             warnings=(warnings or {}).get(i, [])))
    return PdfDocument(path="faux.pdf", pages=pages)


class TestRegistry(unittest.TestCase):
    def test_decouverte_outil_present_ou_absent_propre(self):
        reg = default_registry()
        reg.register(ExternalTool("fantome", "outil-qui-nexiste-pas-xyz",
                                  "rien", "absent"))
        reg.discover()
        self.assertFalse(reg.tools["fantome"].available)
        # pdftotext peut etre present ou non selon la machine : dans les
        # deux cas l'etat est propre et journalise.
        self.assertIn("available", reg.tools["pdftotext"].__dict__)
        self.assertEqual(len(reg.journal), 2)


class TestDecision(unittest.TestCase):
    def test_page_difficile_declenche_deuxieme_avis(self):
        doc = fake_doc(["texte assez long pour passer le seuil de controle"],
                       warnings={1: ["contenu image non lu page 1"]})
        use, reason = decide_external(doc)
        self.assertTrue(use)
        self.assertIn("difficiles", reason)

    def test_lecture_propre_pas_dappel(self):
        doc = fake_doc(["un texte propre et suffisamment long pour le test"] * 2)
        use, _ = decide_external(doc)
        self.assertFalse(use)


class TestAppelGere(unittest.TestCase):
    def test_outil_absent_repli_sans_crash(self):
        reg = default_registry()  # pas de discover -> indisponible
        result = run_pdftotext(ORBIS, reg)
        self.assertFalse(result.ok)
        self.assertTrue(result.fallback)
        self.assertIn("repli", result.error)

    @unittest.skipUnless(ORBIS.is_file(), "fixture PDF absente (tests/fixtures)")
    def test_timeout_repli_sans_crash(self):
        reg = default_registry()
        reg.discover()
        if not reg.tools["pdftotext"].available:
            self.skipTest("pdftotext absent sur cette machine")

        def slow_runner(*a, **k):
            raise subprocess.TimeoutExpired(cmd="pdftotext", timeout=0.01)

        result = run_pdftotext(ORBIS, reg, timeout_s=0.01, runner=slow_runner)
        self.assertFalse(result.ok)
        self.assertTrue(result.fallback)
        self.assertIn("timeout", result.error)

    @unittest.skipUnless(ORBIS.is_file(), "fixture PDF absente (tests/fixtures)")
    def test_appel_reel_orbis(self):
        reg = default_registry()
        reg.discover()
        if not reg.tools["pdftotext"].available:
            self.skipTest("pdftotext absent sur cette machine")
        result = run_pdftotext(ORBIS, reg)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(result.pages), 7)
        self.assertIn("7430", "\n".join(result.pages))


class TestVerificationCroisee(unittest.TestCase):
    def test_concordance_et_desaccord(self):
        from ai_commander.knowledge.external_tools import ToolResult
        doc = fake_doc(["le routeur ecoute sur le port 7430 depuis la version"])
        ok = ToolResult("pdftotext", ok=True,
                        pages=["le routeur ecoute sur le port 7430 depuis la version"])
        self.assertIn("haute", cross_check(doc, ok)["verdict"])
        ko = ToolResult("pdftotext", ok=True,
                        pages=["recette de cuisine sans aucun rapport 9999"])
        self.assertIn("DESACCORD", cross_check(doc, ko)["verdict"])


if __name__ == "__main__":
    unittest.main()
