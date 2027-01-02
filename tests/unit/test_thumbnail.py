"""Mission thumbnail v0.11 : brief, choix producteur, verification, correction."""
import json
import tempfile
import unittest
from pathlib import Path

from ai_commander.production.thumbnail import (
    ThumbnailBrief, choisir_producteur, conclure, deposer_mission,
    verifier_thumbnail)


def _image(path: Path, size=(1080, 1920)):
    from PIL import Image
    img = Image.new("RGB", size, (20, 120, 200))
    # bruit leger pour depasser la taille minimale
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 7):
            img.putpixel((x, y), (x % 255, y % 255, 128))
    img.save(path)
    return path


def _ocr_ok(_path):
    return [{"texte": "LUCIA IS REAL!?", "confiance": 0.99, "x": 0, "y": 0},
            {"texte": "PlaceGame", "confiance": 0.95, "x": 0, "y": 1800},
            {"texte": "GRAND THEFT AUTO VI", "confiance": 0.9, "x": 700, "y": 0}]


BRIEF = ThumbnailBrief(sujet="Lucia GTA 6", titre="LUCIA IS REAL!?",
                       logos=["PlaceGame", "Grand Theft Auto VI"])


class TestThumbnail(unittest.TestCase):
    def test_choix_producteur_capacite_reelle(self):
        choix = choisir_producteur()
        self.assertEqual(choix["producteur"], "muse")
        with self.assertRaises(ValueError):  # gemini quota 0, kiro code seulement
            choisir_producteur(["gemini", "kiro"])

    def test_brief_dimensions_et_interdits(self):
        self.assertEqual(BRIEF.dimensions, (1080, 1920))
        self.assertEqual(ThumbnailBrief("s", "T", "horizontal").dimensions, (1280, 720))
        self.assertIn("rectangle noir", " ".join(BRIEF.interdits))

    def test_mission_deposee(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = deposer_mission(BRIEF, tmp, 1)
            self.assertIn("LUCIA IS REAL!?", (work / "MISSION.md").read_text())
            self.assertEqual(json.loads((work / "brief.json").read_text())["titre"],
                             "LUCIA IS REAL!?")

    def test_verdict_accepte(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = _image(Path(tmp) / "thumbnail.png")
            verdict = verifier_thumbnail(img, BRIEF, ocr_fn=_ocr_ok)
            self.assertTrue(verdict["accepte"], verdict["raisons"])
            self.assertEqual(verdict["details"]["dimensions"], [1080, 1920])

    def test_verdict_refuse_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = _image(Path(tmp) / "thumbnail.png", size=(720, 1280))
            verdict = verifier_thumbnail(img, BRIEF, ocr_fn=_ocr_ok)
            self.assertFalse(verdict["accepte"])
            self.assertTrue(any("dimensions" in r for r in verdict["raisons"]))

    def test_verdict_refuse_titre_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = _image(Path(tmp) / "thumbnail.png")
            verdict = verifier_thumbnail(
                img, BRIEF, ocr_fn=lambda p: [{"texte": "PlaceGame", "confiance": 1,
                                               "x": 0, "y": 0}])
            self.assertFalse(verdict["accepte"])
            self.assertTrue(any("titre" in r for r in verdict["raisons"]))

    def test_refus_produit_correction_journalisee(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = deposer_mission(BRIEF, tmp, 2)
            _image(work / "thumbnail.png", size=(100, 100))
            verdict = conclure(work, BRIEF, ocr_fn=_ocr_ok)
            self.assertFalse(verdict["accepte"])
            self.assertTrue((work / "CORRECTION.md").is_file())
            journal = (work / "journal.jsonl").read_text()
            self.assertIn("correction_demandee", journal)

    def test_logos_ocr_tolerant_titre_strict(self):
        # Cas reel du 2026-12-24 : OCR lit "Place Game" et "arand theft auto"
        with tempfile.TemporaryDirectory() as tmp:
            img = _image(Path(tmp) / "thumbnail.png")
            def ocr(p):
                return [{"texte": "arand theft LUCIA auto Is REAL!? Place Game",
                         "confiance": 0.9, "x": 0, "y": 0}]
            verdict = verifier_thumbnail(img, BRIEF, ocr_fn=ocr)
            self.assertTrue(verdict["accepte"], verdict["raisons"])

    def test_sans_ocr_non_verifie_pas_invente(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = _image(Path(tmp) / "thumbnail.png")
            verdict = verifier_thumbnail(img, BRIEF, ocr_fn=lambda p: [])
            self.assertTrue(verdict["accepte"])
            self.assertIsNone(verdict["details"]["titre_mots_manquants"])


if __name__ == "__main__":
    unittest.main()
