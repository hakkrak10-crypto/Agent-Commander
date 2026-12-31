"""Mission clip IA 10 s v0.12 : brief, routage, refus gere, verification."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ai_commander.production.clip import (
    ClipBrief, alternatives_apres_refus, choisir_producteur, conclure,
    deposer_mission, verifier_clip)

BRIEF = ClipBrief(sujet="petit robot bleu qui salue, fond clair")


def _sonde_ok(_path):
    return {"valide": True, "duree_s": 10.04, "dimensions": [1080, 1920],
            "codec_video": "h264", "pistes_audio": 0}


class TestClip(unittest.TestCase):
    def test_brief_10s_vertical_interdits(self):
        self.assertEqual(BRIEF.duree_cible_s, 10.0)
        self.assertEqual(BRIEF.dimensions, (1080, 1920))
        self.assertIn("flou", BRIEF.interdits)
        self.assertIn("ECHEC.md", BRIEF.texte_mission())

    def test_choix_muse_tentative_unique_blocage_connu(self):
        choix = choisir_producteur()
        self.assertEqual(choix["producteur"], "muse")
        self.assertTrue(choix["tentative_unique"])
        self.assertIn("BLOQUEE", choix["raison"])

    def test_routage_sans_muse_vers_alternatives(self):
        choix = choisir_producteur(tenter_muse=False)
        self.assertEqual(choix["producteur"], "google_flow")
        choix = choisir_producteur(["wan_kaggle", "gemini", "kiro"],
                                   tenter_muse=False)
        self.assertEqual(choix["producteur"], "wan_kaggle")
        self.assertIn("oui explicite", choix["condition"])
        with self.assertRaises(ValueError):
            choisir_producteur(["gemini", "kiro"], tenter_muse=False)

    def test_mission_deposee(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = deposer_mission(BRIEF, tmp, 1, choisir_producteur())
            self.assertIn("10 secondes", (work / "MISSION.md").read_text())
            self.assertEqual(json.loads((work / "brief.json").read_text())
                             ["duree_cible_s"], 10.0)

    def test_refus_producteur_gere_sans_mensonge(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = deposer_mission(BRIEF, tmp, 2, choisir_producteur())
            (work / "ECHEC.md").write_text(
                "Video generation isn't available in your country or region.")
            (work / "DONE").write_text("")
            resultat = conclure(work, BRIEF, producteur="muse")
            self.assertEqual(resultat["statut"], "refus_producteur")
            self.assertFalse(resultat["producteur_disponible"])
            self.assertIn("isn't available", resultat["message_exact"])
            noms = [a["producteur"] for a in resultat["alternatives"]]
            self.assertEqual(noms, ["google_flow", "wan_kaggle"])
            self.assertFalse((work / "clip.mp4").exists())  # rien d'invente
            self.assertIn("refus_producteur",
                          (work / "journal.jsonl").read_text())

    def test_verdict_accepte_sonde(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            clip.write_bytes(b"\0" * 100_000)
            verdict = verifier_clip(clip, BRIEF, sonde_fn=_sonde_ok)
            self.assertTrue(verdict["accepte"], verdict["raisons"])

    def test_verdict_refuse_duree_dimensions_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            clip.write_bytes(b"\0" * 100_000)
            sonde = lambda p: {"valide": True, "duree_s": 4.0,
                               "dimensions": [720, 1280],
                               "codec_video": "h264", "pistes_audio": 1}
            verdict = verifier_clip(clip, BRIEF, sonde_fn=sonde)
            self.assertFalse(verdict["accepte"])
            texte = " ".join(verdict["raisons"])
            self.assertIn("duree", texte)
            self.assertIn("dimensions", texte)
            self.assertIn("audio inattendue", texte)

    def test_en_attente_sans_livrable(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = deposer_mission(BRIEF, tmp, 3)
            self.assertEqual(conclure(work, BRIEF)["statut"], "en_attente")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "ffmpeg/ffprobe absents")
    def test_clip_synthetique_reel_10s(self):
        # Clip de TEST synthetique (ffmpeg), jamais une generation IA :
        # prouve le controle duree/dimensions par ffprobe reel.
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc2=s=1080x1920:r=30:d=10",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)],
                check=True, timeout=120)
            verdict = verifier_clip(clip, BRIEF)
            self.assertTrue(verdict["accepte"], verdict["raisons"])
            self.assertAlmostEqual(verdict["details"]["duree_s"], 10.0, delta=0.5)
            self.assertEqual(verdict["details"]["dimensions"], [1080, 1920])
            self.assertEqual(verdict["details"]["pistes_audio"], 0)


if __name__ == "__main__":
    unittest.main()
