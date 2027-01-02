"""v0.14 : `commander thumbnail` et `commander clip` branchent la production sur la CLI.

Ce qui compte : le producteur est choisi dans le registre des capacites reelles,
la mission est deposee dans son dossier, le livrable est attendu puis verifie,
et une absence de livrable n'est jamais presentee comme un succes.
"""
import io
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from ai_commander.core.errors import StopActive
from ai_commander.production import clip, thumbnail
from ai_commander.production.runner import (
    attendre_marqueur, executer_clip, executer_thumbnail, prochain_numero)

BRIEF_T = thumbnail.ThumbnailBrief(sujet="Lucia GTA 6", titre="LUCIA IS REAL!?",
                                   logos=["PlaceGame"])
BRIEF_C = clip.ClipBrief(sujet="petit robot bleu qui salue, fond clair")


def _image(path: Path, size=(1080, 1920)) -> Path:
    from PIL import Image
    img = Image.new("RGB", size, (20, 120, 200))
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 7):
            img.putpixel((x, y), (x % 255, y % 255, 128))
    img.save(path)
    return path


def _ocr_ok(_path):
    return [{"texte": "LUCIA IS REAL!?", "confiance": 0.99, "x": 0, "y": 0},
            {"texte": "PlaceGame", "confiance": 0.95, "x": 0, "y": 1800}]


def _sonde_ok(_path):
    return {"valide": True, "duree_s": 10.04, "dimensions": [1080, 1920],
            "codec_video": "h264", "pistes_audio": 0}


class AttenteTests(unittest.TestCase):
    def test_marqueur_deja_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "DONE").write_text("")
            self.assertTrue(attendre_marqueur(tmp, 5))

    def test_delai_zero_ne_fait_qu_un_constat(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(attendre_marqueur(tmp, 0))

    def test_le_marqueur_arrive_pendant_l_attente(self):
        with tempfile.TemporaryDirectory() as tmp:
            def livrer():
                time.sleep(0.05)
                (Path(tmp) / "DONE").write_text("")

            fil = threading.Thread(target=livrer)
            fil.start()
            self.assertTrue(attendre_marqueur(tmp, 5, interval=0.01))
            fil.join()

    def test_arret_d_urgence_interrompt_l_attente(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(StopActive):
                attendre_marqueur(tmp, 30, interval=0.01, should_stop=lambda: True)


class NumeroTests(unittest.TestCase):
    def test_numero_libre_sans_reutilisation(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(prochain_numero(tmp), 1)
            (Path(tmp) / "mission-3").mkdir()
            (Path(tmp) / "mission-1").mkdir()
            (Path(tmp) / "mission-x").mkdir()          # nom illisible : ignore
            (Path(tmp) / "autre").mkdir()
            self.assertEqual(prochain_numero(tmp), 4)


class ThumbnailRunnerTests(unittest.TestCase):
    def test_livrable_verifie_et_accepte(self):
        with tempfile.TemporaryDirectory() as tmp:
            def muse(work):
                _image(Path(work) / "thumbnail.png")
                (Path(work) / "DONE").write_text("")
                return True

            r = executer_thumbnail(BRIEF_T, work_root=tmp, attendre_fn=muse, ocr_fn=_ocr_ok)
            self.assertEqual(r["statut"], "accepte")
            self.assertEqual(r["producteur"]["producteur"], "muse")
            self.assertTrue((Path(r["dossier"]) / "MISSION.md").is_file())
            journal = (Path(r["dossier"]) / "journal.jsonl").read_text()
            self.assertIn("muse", journal)

    def test_livrable_hors_brief_refuse_avec_raisons(self):
        with tempfile.TemporaryDirectory() as tmp:
            def muse(work):
                _image(Path(work) / "thumbnail.png", size=(720, 1280))
                (Path(work) / "DONE").write_text("")
                return True

            r = executer_thumbnail(BRIEF_T, work_root=tmp, attendre_fn=muse, ocr_fn=_ocr_ok)
            self.assertEqual(r["statut"], "refuse")
            self.assertTrue(any("dimensions" in x for x in r["verdict"]["raisons"]))
            self.assertTrue((Path(r["dossier"]) / "CORRECTION.md").is_file())

    def test_titre_non_lu_refuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            def muse(work):
                _image(Path(work) / "thumbnail.png")
                (Path(work) / "DONE").write_text("")
                return True

            r = executer_thumbnail(
                BRIEF_T, work_root=tmp, attendre_fn=muse,
                ocr_fn=lambda p: [{"texte": "PlaceGame", "confiance": 1, "x": 0, "y": 0}])
            self.assertEqual(r["statut"], "refuse")
            self.assertTrue(any("titre" in x for x in r["verdict"]["raisons"]))

    def test_sans_livrable_aucun_verdict_invente(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = executer_thumbnail(BRIEF_T, work_root=tmp, attendre_fn=lambda work: False)
            self.assertEqual(r["statut"], "en_attente")
            self.assertNotIn("verdict", r)
            dossier = Path(r["dossier"])
            self.assertTrue((dossier / "MISSION.md").is_file())
            self.assertFalse((dossier / "CORRECTION.md").exists())

    def test_reprise_verifie_la_mission_existante(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = executer_thumbnail(BRIEF_T, work_root=tmp, attendre_fn=lambda w: False)
            dossier = Path(first["dossier"])
            _image(dossier / "thumbnail.png")
            (dossier / "DONE").write_text("")
            r = executer_thumbnail(BRIEF_T, work_root=tmp, mission_id=first["mission_id"],
                                   attendre_fn=lambda w: True, ocr_fn=_ocr_ok)
            self.assertEqual(r["statut"], "accepte")
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["mission-1"])

    def test_un_livrable_ancien_est_efface_au_depot(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "mission-1"
            work.mkdir()
            (work / "thumbnail.png").write_bytes(b"vieux livrable")
            (work / "DONE").write_text("")
            thumbnail.deposer_mission(BRIEF_T, tmp, 1, {"producteur": "muse"})
            self.assertFalse((work / "thumbnail.png").exists())
            self.assertFalse((work / "DONE").exists())

    def test_producteur_sans_capacite_image_refuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                executer_thumbnail(BRIEF_T, work_root=tmp, producteur="kiro",
                                   attendre_fn=lambda w: False)


class ClipRunnerTests(unittest.TestCase):
    def test_refus_producteur_gere_et_alternatives(self):
        with tempfile.TemporaryDirectory() as tmp:
            def muse(work):
                (Path(work) / "ECHEC.md").write_text(
                    "Video generation isn't available in your country or region.")
                (Path(work) / "DONE").write_text("")
                return True

            r = executer_clip(BRIEF_C, work_root=tmp, attendre_fn=muse)
            self.assertEqual(r["statut"], "refus_producteur")
            self.assertIn("isn't available", r["resultat"]["message_exact"])
            noms = [a["producteur"] for a in r["resultat"]["alternatives"]]
            self.assertEqual(noms, ["google_flow", "wan_kaggle"])

    def test_clip_livre_verifie(self):
        with tempfile.TemporaryDirectory() as tmp:
            def muse(work):
                (Path(work) / "clip.mp4").write_bytes(b"0" * 60_000)
                (Path(work) / "DONE").write_text("")
                return True

            r = executer_clip(BRIEF_C, work_root=tmp, attendre_fn=muse, sonde_fn=_sonde_ok)
            self.assertEqual(r["statut"], "accepte")

    def test_producteur_externe_recoit_un_brief_pret(self):
        with tempfile.TemporaryDirectory() as tmp:
            def jamais(work):
                raise AssertionError("un producteur sans API ne doit pas etre attendu")

            r = executer_clip(BRIEF_C, work_root=tmp, attendre_fn=jamais, tenter_muse=False)
            self.assertEqual(r["statut"], "brief_pret")
            self.assertEqual(r["producteur"]["producteur"], "google_flow")
            self.assertTrue((Path(r["dossier"]) / "MISSION.md").is_file())


class CliProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="production-")
        self.env = mock.patch.dict(os.environ, {
            "AI_COMMANDER_DB": f"{self.tmp}/t.db",
            "AI_COMMANDER_WORKSPACE": f"{self.tmp}/ws",
        })
        self.env.start()
        import ai_commander.interfaces.cli.main as cli
        self.cli = cli
        self.dossier = f"{self.tmp}/muse"

    def tearDown(self):
        self.env.stop()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_thumbnail_depose_et_dit_qu_il_attend(self):
        code, out, _ = self.run_cli("thumbnail", "Lucia GTA 6", "--titre", "LUCIA IS REAL!?",
                                    "--dossier", self.dossier, "--attendre", "0")
        self.assertEqual(code, 0)
        self.assertIn("Mission thumbnail #1", out)
        self.assertIn("muse", out)
        self.assertIn("en attente", out)
        self.assertTrue((Path(self.dossier) / "mission-1" / "MISSION.md").is_file())

    def test_thumbnail_reprise_rend_le_verdict(self):
        self.run_cli("thumbnail", "Lucia GTA 6", "--titre", "LUCIA IS REAL!?",
                     "--dossier", self.dossier, "--attendre", "0")
        work = Path(self.dossier) / "mission-1"
        _image(work / "thumbnail.png")
        (work / "DONE").write_text("")
        code, out, _ = self.run_cli("thumbnail", "Lucia GTA 6", "--dossier", self.dossier,
                                    "--mission", "1", "--attendre", "5")
        self.assertEqual(code, 0)
        self.assertIn("Verdict : accepte", out)

    def test_clip_sans_muse_donne_un_brief_pret(self):
        code, out, _ = self.run_cli("clip", "petit robot bleu", "--sans-muse",
                                    "--dossier", self.dossier, "--attendre", "0")
        self.assertEqual(code, 0)
        self.assertIn("google_flow", out)
        self.assertIn("brief est pret", out)

    def test_producteur_inconnu_erreur_propre(self):
        code, _, err = self.run_cli("thumbnail", "sujet", "--producteur", "gemini",
                                    "--dossier", self.dossier, "--attendre", "0")
        self.assertEqual(code, 1)
        self.assertIn("Aucun producteur image", err)

    def test_arret_d_urgence_bloque_la_mission(self):
        self.run_cli("project-create", "P")
        self.run_cli("stop")
        code, _, err = self.run_cli("thumbnail", "sujet", "--dossier", self.dossier,
                                    "--attendre", "0")
        self.assertEqual(code, 1)
        self.assertIn("arret", err.lower())


if __name__ == "__main__":
    unittest.main()
