"""API HTTP v0.13 : jeton, scopes, routes, file de validation, jobs.

Le serveur tourne sur une base temporaire, sans appel reseau : producteur
simule et aucune cle LLM. On verifie surtout ce qui protege l'utilisateur :
un jeton partout, aucun verbe qui desserre une permission, et une validation
qui exige d'avoir vu le livrable affiche.
"""
import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ai_commander.core.commander import Commander
from ai_commander.core.models import MissionStatus, TaskStatus, ValidationStatus
from ai_commander.integrations.llm import FakeLLM
from ai_commander.interfaces.server import serializers
from ai_commander.interfaces.server.api import Backend, MAX_BODY_BYTES, make_api_server
from ai_commander.interfaces.server.auth import TokenStore
from ai_commander.interfaces.server.jobs import JobStore
from ai_commander.memory.project_store import ProjectStore

RAPPORT = {
    "mission_id": 1,
    "livrable_version": 1,
    "controles": [
        {"critere": "Livrable non vide", "type": "auto", "resultat": "ok", "observation": "3 mots"},
        {"critere": "contient: bonjour", "type": "auto", "resultat": "ok", "observation": "present"},
        {"critere": "ton juste", "type": "humain", "resultat": "non_verifiable",
         "observation": "Jugement humain requis"},
    ],
    "coherence": "Annonce de succes coherente avec les controles effectues.",
    "jugement_humain": ["ton juste"],
}


class ApiTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "commander.db")
        self.workspace = str(Path(self.tmp.name) / "workspace")
        self.server = make_api_server(port=0, host="127.0.0.1", db_path=self.db,
                                      workspace=self.workspace,
                                      llm_factory=lambda: FakeLLM(lambda system, user: ""))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.tokens = TokenStore(self.db)
        self.tokens.ensure_schema()
        _, self.jeton = self.tokens.create("test", ["read", "run"])
        _, self.jeton_lecture = self.tokens.create("lecture", ["read"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.backend.stop()
        self.tmp.cleanup()

    # ---- outils
    def call(self, methode, chemin, corps=None, jeton="defaut", entetes=None):
        entetes = dict(entetes or {})
        if jeton == "defaut":
            jeton = self.jeton
        if jeton:
            entetes["Authorization"] = "Bearer " + jeton
        data = None
        if corps is not None:
            data = corps if isinstance(corps, bytes) else json.dumps(corps).encode()
            entetes.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(methode, chemin, body=data, headers=entetes)
        except (BrokenPipeError, ConnectionResetError):
            # Le serveur a refuse le corps (413) et ferme avant la fin de l'envoi :
            # la reponse est deja partie, on la lit au lieu de tomber sur une
            # course entre l'ecriture du client et la fermeture du serveur.
            pass
        reponse = conn.getresponse()
        brut = reponse.read()
        entetes_reponse = dict(reponse.getheaders())
        conn.close()
        try:
            charge = json.loads(brut) if brut else None
        except (json.JSONDecodeError, UnicodeDecodeError):
            charge = None
        return reponse.status, charge, brut, entetes_reponse

    def json(self, methode, chemin, corps=None, jeton="defaut", entetes=None):
        statut, charge, _, _ = self.call(methode, chemin, corps, jeton, entetes)
        return statut, charge

    def attendre_job(self, job_id, timeout=20.0):
        fin = time.time() + timeout
        while time.time() < fin:
            statut, charge = self.json("GET", f"/api/v1/jobs/{job_id}")
            self.assertEqual(statut, 200)
            if charge["job"]["statut"] in ("termine", "echec"):
                return charge["job"]
            time.sleep(0.1)
        self.fail("job non termine dans le delai")

    def semer_tache_a_valider(self, statut_evaluation=ValidationStatus.CONTROLES_REUSSIS,
                              statut_tache=TaskStatus.A_VERIFIER):
        """Etat realiste : livrable recu, evaluation faite, tache en attente de decision."""
        store = ProjectStore(self.db)
        try:
            commander = Commander(store)
            projet = commander.create_project("Projet test", "Un projet pour les tests")
            tache = commander.add_task(projet.id, "Ecrire une phrase", "contient: bonjour")
            commander.set_task_status(tache.id, TaskStatus.PRETE)
            producteur = store.add_producer("simule", "simulated", [], 0.0)
            mission = store.create_mission(projet.id, tache.id, producteur, "brief")
            store.update_mission(mission, status=MissionStatus.RESULTAT_RECU, attempt=1)
            livrable = store.add_deliverable(mission, 1, "bonjour tout le monde", True)
            evaluation = store.add_evaluation(livrable, statut_evaluation, dict(RAPPORT))
            store.set_task_status(tache.id, statut_tache)
            return {"projet": projet.id, "tache": tache.id, "mission": mission,
                    "livrable": livrable, "evaluation": evaluation, "producteur": producteur}
        finally:
            store.close()


class TestJetonsEtScopes(ApiTestBase):
    def test_jeton_obligatoire_sur_chaque_route_api(self):
        for methode, chemin in (("GET", "/api/v1/health"), ("GET", "/api/v1/projects"),
                                ("POST", "/api/v1/stop"), ("GET", "/api/v1/inconnu")):
            statut, charge, _, entetes = self.call(methode, chemin, {} if methode == "POST" else None,
                                                   jeton=None)
            self.assertEqual(statut, 401, chemin)
            self.assertEqual(charge["code"], "jeton_absent")
            self.assertIn("Bearer", entetes.get("WWW-Authenticate", ""))

        statut, charge, _, _ = self.call("GET", "/api/v1/health", jeton="ac_faux_jeton_tres_long_1234")
        self.assertEqual(statut, 401)
        self.assertEqual(charge["code"], "jeton_invalide")

        statut, charge = self.json("GET", "/api/v1/health")
        self.assertEqual(statut, 200)
        self.assertEqual(charge["statut"], "ok")

    def test_scope_lecture_ne_peut_pas_ecrire(self):
        statut, _ = self.json("GET", "/api/v1/projects", jeton=self.jeton_lecture)
        self.assertEqual(statut, 200)
        statut, charge = self.json("POST", "/api/v1/stop", {}, jeton=self.jeton_lecture)
        self.assertEqual(statut, 403)
        self.assertEqual(charge["code"], "scope_refuse")

    def test_jeton_revoque_refuse(self):
        jeton = self.tokens.list()[-1]
        self.assertTrue(self.tokens.revoke(jeton.id))
        statut, charge, _, _ = self.call("GET", "/api/v1/health", jeton=self.jeton_lecture)
        self.assertEqual(statut, 401)
        self.assertEqual(charge["code"], "jeton_invalide")

    def test_la_coquille_est_publique_et_l_api_non(self):
        statut, _, brut, entetes = self.call("GET", "/", jeton=None)
        self.assertEqual(statut, 200)
        self.assertIn("AI COMMANDER", brut.decode())
        self.assertIn("default-src 'self'", entetes.get("Content-Security-Policy", ""))
        for chemin in ("/app.js", "/app.css", "/manifest.webmanifest", "/sw.js", "/icon-192.png"):
            statut, _, _, _ = self.call("GET", chemin, jeton=None)
            self.assertEqual(statut, 200, chemin)

    def test_base_memoire_refusee(self):
        with self.assertRaises(ValueError):
            Backend(":memory:")


class TestRoutesLectureEcriture(ApiTestBase):
    def test_projet_tache_et_etat(self):
        statut, charge = self.json("POST", "/api/v1/projects", {"nom": "Depot", "description": "desc"})
        self.assertEqual(statut, 201)
        projet_id = charge["projet"]["id"]

        statut, _ = self.json("POST", f"/api/v1/projects/{projet_id}/objectives", {"texte": "livrer"})
        self.assertEqual(statut, 201)
        statut, charge = self.json("POST", f"/api/v1/projects/{projet_id}/tasks",
                                   {"titre": "Ecrire", "criteres": "min_mots: 3"})
        self.assertEqual(statut, 201)
        tache_id = charge["tache"]["id"]

        statut, charge = self.json("GET", f"/api/v1/projects/{projet_id}")
        self.assertEqual(statut, 200)
        self.assertEqual(charge["projet"]["nom"], "Depot")
        self.assertEqual(charge["objectifs"], ["livrer"])
        self.assertEqual(len(charge["taches"]), 1)
        self.assertEqual(charge["mode"], "assiste")
        self.assertFalse(charge["arret_urgence"])

        statut, charge = self.json("POST", f"/api/v1/tasks/{tache_id}/status", {"statut": "prete"})
        self.assertEqual(statut, 200)
        self.assertEqual(charge["tache"]["statut"], "prete")

        statut, charge = self.json("GET", "/api/v1/projects")
        self.assertEqual(statut, 200)
        self.assertEqual(charge["projets"][0]["taches"], 1)

    def test_statut_validee_refuse_depuis_l_api(self):
        semis = self.semer_tache_a_valider()
        statut, charge = self.json("POST", f"/api/v1/tasks/{semis['tache']}/status",
                                   {"statut": "validee"})
        self.assertEqual(statut, 403)
        self.assertEqual(charge["code"], "statut_refuse")

    def test_verbes_qui_desserreraient_nexistent_pas(self):
        chemins = [
            ("POST", "/api/v1/authorizations/1/decide"),
            ("POST", "/api/v1/projects/1/mode"),
            ("POST", "/api/v1/projects/1/budget"),
            ("POST", "/api/v1/projects/1/plan/accept"),
            ("POST", "/api/v1/resume"),
            ("POST", "/api/v1/autopilot/1"),
            ("POST", "/api/v1/projects/1/memory"),
        ]
        for methode, chemin in chemins:
            statut, _ = self.json(methode, chemin, {})
            self.assertEqual(statut, 404, chemin)

    def test_journal_et_couts(self):
        statut, charge = self.json("POST", "/api/v1/projects", {"nom": "Suivi"})
        projet_id = charge["projet"]["id"]
        self.json("POST", f"/api/v1/projects/{projet_id}/objectives", {"texte": "un"})
        statut, charge = self.json("GET", f"/api/v1/projects/{projet_id}/log")
        self.assertEqual(statut, 200)
        self.assertGreaterEqual(charge["total"], 1)
        statut, charge = self.json("GET", f"/api/v1/projects/{projet_id}/cost")
        self.assertEqual(statut, 200)
        self.assertEqual(charge["depense"], 0.0)
        self.assertIsNone(charge["budget"])

    def test_projet_absent_rend_404(self):
        statut, charge = self.json("GET", "/api/v1/projects/999")
        self.assertEqual(statut, 404)
        self.assertIn("introuvable", charge["erreur"])

    def test_corps_invalide_et_trop_gros(self):
        statut, charge, _, _ = self.call("POST", "/api/v1/projects", b"{invalide")
        self.assertEqual(statut, 400)
        self.assertIn("JSON", charge["erreur"])
        gros = b"{" + b"x" * (MAX_BODY_BYTES + 10) + b"}"
        statut, charge, _, _ = self.call("POST", "/api/v1/projects", gros)
        self.assertEqual(statut, 413)


class TestFileDeValidation(ApiTestBase):
    def test_la_file_montre_le_livrable_et_les_manques(self):
        semis = self.semer_tache_a_valider()
        statut, charge = self.json("GET", "/api/v1/inbox")
        self.assertEqual(statut, 200)
        self.assertEqual(charge["total"], 1)
        item = charge["file"][0]
        self.assertEqual(item["tache"]["id"], semis["tache"])
        self.assertEqual(item["livrable"]["id"], semis["livrable"])
        self.assertIn("bonjour", item["livrable"]["contenu"])
        self.assertTrue(item["prete_a_valider"])
        self.assertEqual([m["critere"] for m in item["manques"]], ["ton juste"])
        self.assertEqual(item["resume_controles"]["ok"], 2)
        self.assertEqual(item["resume_controles"]["a_juger"], 1)
        self.assertIn("coherente", item["coherence"])

    def test_validation_exige_la_confirmation(self):
        semis = self.semer_tache_a_valider()
        statut, charge = self.json("POST", f"/api/v1/tasks/{semis['tache']}/validate",
                                   {"livrable_id": semis["livrable"],
                                    "evaluation_id": semis["evaluation"]})
        self.assertEqual(statut, 400)
        self.assertEqual(charge["code"], "confirmation_absente")

    def test_validation_refusee_si_le_livrable_a_change(self):
        semis = self.semer_tache_a_valider()
        statut, charge = self.json("POST", f"/api/v1/tasks/{semis['tache']}/validate",
                                   {"confirme": True, "livrable_id": semis["livrable"] + 99,
                                    "evaluation_id": semis["evaluation"]})
        self.assertEqual(statut, 409)
        self.assertEqual(charge["code"], "livrable_change")
        store = ProjectStore(self.db)
        try:
            self.assertEqual(store.get_task(semis["tache"]).status, TaskStatus.A_VERIFIER)
        finally:
            store.close()

    def test_validation_acceptee_puis_file_vide(self):
        semis = self.semer_tache_a_valider()
        statut, charge = self.json("POST", f"/api/v1/tasks/{semis['tache']}/validate",
                                   {"confirme": True, "livrable_id": semis["livrable"],
                                    "evaluation_id": semis["evaluation"]})
        self.assertEqual(statut, 200)
        self.assertEqual(charge["tache"]["statut"], "validee")
        statut, charge = self.json("GET", "/api/v1/inbox")
        self.assertEqual(charge["total"], 0)
        store = ProjectStore(self.db)
        try:
            # La validation est celle du coeur : tracee dans le journal.
            kinds = [e["kind"] for e in store.list_events(semis["projet"])]
            self.assertIn("validation_utilisateur", kinds)
        finally:
            store.close()

    def test_validation_refusee_si_evaluation_en_echec(self):
        semis = self.semer_tache_a_valider(statut_evaluation=ValidationStatus.ECHEC)
        statut, charge = self.json("POST", f"/api/v1/tasks/{semis['tache']}/validate",
                                   {"confirme": True, "livrable_id": semis["livrable"],
                                    "evaluation_id": semis["evaluation"]})
        self.assertEqual(statut, 409)
        self.assertEqual(charge["code"], "evaluation_en_echec")

    def test_manques_extraits_du_rapport(self):
        rapport = {"controles": [
            {"critere": "a", "type": "auto", "resultat": "ok", "observation": ""},
            {"critere": "b", "type": "auto", "resultat": "echec", "observation": "absent"},
            {"critere": "c", "type": "humain", "resultat": "non_verifiable", "observation": "a juger"},
            {"critere": "d", "type": "auto", "resultat": "non_verifiable", "observation": "pas de passerelle"},
        ], "jugement_humain": ["c"]}
        manques = serializers.manques(rapport)
        self.assertEqual([(m["critere"], m["type"]) for m in manques],
                         [("b", "echec"), ("c", "a_juger"), ("d", "non_verifiable")])


class TestMissionsEtJobs(ApiTestBase):
    def _projet_prete(self):
        store = ProjectStore(self.db)
        try:
            commander = Commander(store)
            projet = commander.create_project("Jobs")
            tache = commander.add_task(projet.id, "Produire", "min_mots: 2")
            commander.set_task_status(tache.id, TaskStatus.PRETE)
            store.add_producer("simule", "simulated", [], 0.0)
            return projet.id, tache.id
        finally:
            store.close()

    def _autoriser(self, projet_id, action="envoyer_mission:simule"):
        store = ProjectStore(self.db)
        try:
            commander = Commander(store)
            autorisation = commander.request_authorization(projet_id, action)
            commander.decide_authorization(autorisation.id, True)
        finally:
            store.close()

    def test_envoi_sans_permission_echoue_proprement(self):
        projet_id, tache_id = self._projet_prete()
        statut, charge = self.json("POST", "/api/v1/missions",
                                   {"tache_id": tache_id, "producteur": "simule"})
        self.assertEqual(statut, 201)
        mission_id = charge["mission"]["id"]
        statut, charge = self.json("POST", f"/api/v1/missions/{mission_id}/run", {},
                                   entetes={"Idempotency-Key": "cle-1"})
        self.assertEqual(statut, 202)
        job = self.attendre_job(charge["job"]["id"])
        self.assertEqual(job["statut"], "echec")
        self.assertIn("non autorisee", job["erreur"])
        store = ProjectStore(self.db)
        try:
            self.assertEqual(store.get_mission(mission_id).attempt, 0)
        finally:
            store.close()

    def test_envoi_en_job_et_idempotence(self):
        projet_id, tache_id = self._projet_prete()
        self._autoriser(projet_id)
        _, charge = self.json("POST", "/api/v1/missions",
                              {"tache_id": tache_id, "producteur": "simule"})
        mission_id = charge["mission"]["id"]

        statut, charge = self.json("POST", f"/api/v1/missions/{mission_id}/run", {},
                                   entetes={"Idempotency-Key": "mobile-rejoue"})
        self.assertEqual(statut, 202)
        job_id = charge["job"]["id"]
        job = self.attendre_job(job_id)
        self.assertEqual(job["statut"], "termine", job["erreur"])
        self.assertEqual(job["resultat"]["mission_id"], mission_id)

        # Le reseau mobile rejoue la meme requete : meme job, une seule mission envoyee.
        statut, charge = self.json("POST", f"/api/v1/missions/{mission_id}/run", {},
                                   entetes={"Idempotency-Key": "mobile-rejoue"})
        self.assertEqual(statut, 200)
        self.assertTrue(charge["deja_vu"])
        self.assertEqual(charge["job"]["id"], job_id)

        store = ProjectStore(self.db)
        try:
            self.assertEqual(store.get_mission(mission_id).attempt, 1)
            self.assertIsNotNone(store.latest_deliverable(mission_id))
        finally:
            store.close()

    def test_evaluation_en_job(self):
        projet_id, tache_id = self._projet_prete()
        self._autoriser(projet_id)
        _, charge = self.json("POST", "/api/v1/missions",
                              {"tache_id": tache_id, "producteur": "simule"})
        mission_id = charge["mission"]["id"]
        _, charge = self.json("POST", f"/api/v1/missions/{mission_id}/run", {})
        self.attendre_job(charge["job"]["id"])

        statut, charge = self.json("POST", f"/api/v1/missions/{mission_id}/evaluate", {})
        self.assertEqual(statut, 202)
        job = self.attendre_job(charge["job"]["id"])
        self.assertEqual(job["statut"], "termine", job["erreur"])
        self.assertIn(job["resultat"]["statut"], ("controles_reussis", "echec", "examen_partiel",
                                                  "non_verifiable"))

    def test_arret_urgence_et_pas_de_reprise(self):
        statut, charge = self.json("POST", "/api/v1/stop", {})
        self.assertEqual(statut, 200)
        self.assertTrue(charge["arret_urgence"])
        statut, charge = self.json("GET", "/api/v1/health")
        self.assertTrue(charge["arret_urgence"])
        statut, _ = self.json("POST", "/api/v1/resume", {})
        self.assertEqual(statut, 404)

    def test_job_interrompu_marque_en_echec(self):
        store = JobStore(self.db)
        job, cree = store.create("mission_run", {"mission_id": 1}, "cle-interrompue")
        self.assertTrue(cree)
        pris = store.claim_next()
        self.assertEqual(pris.id, job.id)
        self.assertEqual(store.fail_interrupted(), 1)
        self.assertEqual(store.get(job.id).status, "echec")
        self.assertIn("redemarrage", store.get(job.id).error)


if __name__ == "__main__":
    unittest.main()


class ModelesApiTests(ApiTestBase):
    """Choisir un modele depuis le telephone : lecture du catalogue, choix, journal, prix.

    Ce n'est pas un verbe qui desserre une regle : c'est de la configuration. Mais le prix doit
    etre lisible AVANT le choix, et le choix doit laisser une trace dans le journal.
    """

    def setUp(self):
        super().setUp()
        store = ProjectStore(self.db)
        try:
            commander = Commander(store)
            self.projet = commander.create_project("Projet modeles", "")
            self.tache = commander.add_task(self.projet.id, "Tache", "contient: x")
        finally:
            store.close()

    def cache_prix(self):
        store = ProjectStore(self.db)
        try:
            store.replace_model_prices(
                [{"model_id": "z-ai/glm-5.3", "provider": "openrouter", "price_in": 0.6,
                  "price_out": 2.2, "supports_tools": True}],
                fetched_at="2027-01-02T12:00:00+00:00", source="https://openrouter.ai/api/v1/models")
        finally:
            store.close()

    def journal(self, projet_id):
        statut, charge = self.json("GET", f"/api/v1/projects/{projet_id}/log?limite=50")
        self.assertEqual(statut, 200)
        return [e["type"] for e in charge["evenements"]]

    def test_le_catalogue_se_lit_avec_les_prix_et_l_effectif(self):
        self.cache_prix()
        statut, charge = self.json("GET", f"/api/v1/models?projet_id={self.projet.id}")
        self.assertEqual(statut, 200)
        par_id = {m["id"]: m for m in charge["modeles"]}
        self.assertIn("z-ai/glm-5.3", par_id)
        self.assertTrue(par_id["z-ai/glm-5.3"]["defaut"])
        self.assertTrue(par_id["z-ai/glm-5.3"]["prix_connu"])
        self.assertAlmostEqual(par_id["z-ai/glm-5.3"]["prix_entree"], 0.6)
        self.assertTrue(par_id["z-ai/glm-5.3"]["outils"])
        # un modele sans prix en cache est annonce comme tel, jamais a 0
        autre = [m for m in charge["modeles"] if m["id"] != "z-ai/glm-5.3"][0]
        self.assertFalse(autre["prix_connu"])
        self.assertIsNone(autre["prix_entree"])
        self.assertEqual(charge["effectif"]["portee"], "defaut")

    def test_un_modele_gratuit_est_annonce_comme_gratuit(self):
        store = ProjectStore(self.db)
        try:
            store.replace_model_prices(
                [{"model_id": "z-ai/glm-5.3", "provider": "openrouter", "price_in": 0.0,
                  "price_out": 0.0, "supports_tools": True, "free": True}],
                fetched_at="2027-01-02T12:00:00+00:00", source="https://openrouter.ai/api/v1/models")
        finally:
            store.close()
        statut, charge = self.json("GET", f"/api/v1/models?projet_id={self.projet.id}")
        self.assertEqual(statut, 200)
        par_id = {m["id"]: m for m in charge["modeles"]}
        self.assertTrue(par_id["z-ai/glm-5.3"]["gratuit"])
        self.assertTrue(par_id["z-ai/glm-5.3"]["prix_connu"])
        self.assertEqual((par_id["z-ai/glm-5.3"]["prix_entree"],
                          par_id["z-ai/glm-5.3"]["prix_sortie"]), (0.0, 0.0))
        autre = [m for m in charge["modeles"] if m["id"] != "z-ai/glm-5.3"][0]
        self.assertFalse(autre["gratuit"])
        self.assertFalse(autre["prix_connu"])

    def test_choisir_le_modele_d_un_projet_est_journalise_et_renvoie_le_prix(self):
        self.cache_prix()
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": "z-ai/glm-5.3"})
        self.assertEqual(statut, 200)
        self.assertEqual(charge["choix"]["id"], "z-ai/glm-5.3")
        self.assertAlmostEqual(charge["choix"]["prix_entree"], 0.6)
        self.assertEqual(charge["effectif"]["portee"], "projet")
        self.assertIn("modele_projet", self.journal(self.projet.id))

    def test_choisir_le_modele_d_une_tache_l_emporte_sur_le_projet(self):
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": "z-ai/glm-5.3"})
        self.assertEqual(statut, 200)
        statut, charge = self.json("POST", f"/api/v1/tasks/{self.tache.id}/model",
                                   {"modele": "deepseek/deepseek-v4-pro"})
        self.assertEqual(statut, 200)
        self.assertEqual(charge["effectif"]["portee"], "tache")
        self.assertEqual(charge["effectif"]["modele"], "deepseek/deepseek-v4-pro")
        statut, charge = self.json("GET", f"/api/v1/models?tache_id={self.tache.id}")
        self.assertEqual(charge["effectif"]["portee"], "tache")
        self.assertIn("modele_tache", self.journal(self.projet.id))

    def test_un_identifiant_inconnu_est_refuse(self):
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": "pas/un-modele"})
        self.assertEqual(statut, 400)
        self.assertIn("inconnu", charge["erreur"])
        statut, charge = self.json("GET", f"/api/v1/models?projet_id={self.projet.id}")
        self.assertEqual(charge["effectif"]["portee"], "defaut")     # rien n'a change

    def test_retirer_le_choix(self):
        self.json("POST", f"/api/v1/projects/{self.projet.id}/model", {"modele": "z-ai/glm-5.3"})
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": None})
        self.assertEqual(statut, 200)
        self.assertIsNone(charge["choix"])
        self.assertEqual(charge["effectif"]["portee"], "defaut")
        self.assertIn("modele_projet_retire", self.journal(self.projet.id))

    def test_le_jeton_de_lecture_ne_peut_pas_choisir(self):
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": "z-ai/glm-5.3"}, jeton=self.jeton_lecture)
        self.assertEqual(statut, 403)
        self.assertEqual(charge["code"], "scope_refuse")

    def test_un_modele_enregistre_a_la_main_est_choisissable(self):
        from ai_commander.integrations import model_catalog
        store = ProjectStore(self.db)
        try:
            model_catalog.register(store, "mon-fournisseur/mon-modele", "openrouter", 1.0, 2.0, True)
        finally:
            store.close()
        statut, charge = self.json("GET", "/api/v1/models")
        self.assertIn("mon-fournisseur/mon-modele", [m["id"] for m in charge["enregistres"]])
        statut, charge = self.json("POST", f"/api/v1/projects/{self.projet.id}/model",
                                   {"modele": "mon-fournisseur/mon-modele"})
        self.assertEqual(statut, 200)
        self.assertAlmostEqual(charge["choix"]["prix_sortie"], 2.0)
