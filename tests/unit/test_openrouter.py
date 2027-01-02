"""Orchestrateur multi-modeles : les modeles du catalogue sont reellement appeles.

Aucun test ne touche le reseau : OpenRouter est simule par le faux serveur local de
`tests/helpers.py` (GET et POST), comme les autres tests de lecture web.

Ce qui est verifie ici :

- l'appel part chez OpenRouter avec le bon identifiant, la cle en en-tete, et la reponse est lue ;
- une erreur d'API devient une LLMError lisible, qui ne contient jamais la cle ;
- une cle absente est refusee avant tout appel ;
- le choix le plus precis gagne : la tache, puis le projet, puis le choix global ;
- un modele sans prix en cache reste a cout inconnu : la regle s'applique, et le cout enregistre
  est marque comme inconnu au lieu de passer pour un appel gratuit ;
- un modele sans support des appels d'outils est refuse au lancement la ou les outils sont exiges ;
- sans aucun choix, Anthropic et Gemini continuent de fonctionner comme avant.
"""
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.errors import BudgetExceeded, CostUnknown, ProducerError
from ai_commander.core.models import TaskStatus
from ai_commander.integrations import model_catalog as mc
from ai_commander.integrations.llm import (
    AnthropicClient, FakeLLM, GeminiClient, LLMError, OpenRouterClient, estimate_cost, make_client,
)
from ai_commander.interfaces.cli.main import cost_label, render_models, render_selection
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry
from tests.helpers import serve

CHEMIN = "/api/v1/chat/completions"
CLE = "sk-or-test-0123456789"
PRIX_ENV = {"AI_COMMANDER_PRICE_IN": "3", "AI_COMMANDER_PRICE_OUT": "15"}


def reponse(texte: str = "livrable", entree: int = 100, sortie: int = 20) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": texte}}],
            "usage": {"prompt_tokens": entree, "completion_tokens": sortie}}


def json_route(payload, status: int = 200) -> tuple:
    return status, {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")


class OpenRouterClientTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language("fr")
        self.base, self.stop, self.counter = serve({}, {CHEMIN: json_route(reponse())})
        self.addCleanup(self.stop)
        self.url = self.base + CHEMIN

    def client(self, **kw) -> OpenRouterClient:
        return OpenRouterClient(api_key=CLE, model="z-ai/glm-5.3", url=self.url, **kw)

    def test_l_appel_porte_le_modele_la_cle_et_la_reponse_est_lue(self):
        r = self.client().complete("SYS", "USER", 128)
        self.assertEqual((r.text, r.tokens_in, r.tokens_out, r.estimated), ("livrable", 100, 20, False))
        self.assertEqual(self.counter["n"], 1)
        envoye = json.loads(self.counter["bodies"][0])
        self.assertEqual(envoye["model"], "z-ai/glm-5.3")
        self.assertEqual(envoye["max_tokens"], 128)
        self.assertEqual([m["role"] for m in envoye["messages"]], ["system", "user"])
        self.assertEqual(envoye["messages"][0]["content"], "SYS")
        entetes = {k.lower(): v for k, v in self.counter["headers"][0].items()}
        self.assertEqual(entetes["authorization"], f"Bearer {CLE}")

    def test_une_erreur_d_api_est_lisible_et_ne_contient_pas_la_cle(self):
        base, stop, _ = serve({}, {CHEMIN: json_route({"error": "quota depasse"}, status=402)})
        self.addCleanup(stop)
        client = OpenRouterClient(api_key=CLE, model="z-ai/glm-5.3", url=base + CHEMIN)
        with self.assertRaises(LLMError) as ctx:
            client.complete("SYS", "USER")
        self.assertIn("402", str(ctx.exception))
        self.assertNotIn(CLE, str(ctx.exception))

    def test_une_cle_absente_est_refusee_avant_tout_appel(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            with self.assertRaises(LLMError) as ctx:
                OpenRouterClient(model="z-ai/glm-5.3", url=self.url)
        self.assertIn("OPENROUTER_API_KEY", str(ctx.exception))
        self.assertEqual(self.counter["n"], 0)

    def test_un_modele_est_obligatoire(self):
        with self.assertRaises(LLMError):
            OpenRouterClient(api_key=CLE, model="  ")

    def test_une_reponse_sans_contenu_est_refusee(self):
        base, stop, _ = serve({}, {CHEMIN: json_route({"choices": []})})
        self.addCleanup(stop)
        with self.assertRaises(LLMError):
            OpenRouterClient(api_key=CLE, model="z-ai/glm-5.3",
                             url=base + CHEMIN).complete("SYS", "USER")
        base, stop, _ = serve({}, {CHEMIN: (200, {"Content-Type": "application/json"}, b"<html>")})
        self.addCleanup(stop)
        with self.assertRaises(LLMError):
            OpenRouterClient(api_key=CLE, model="z-ai/glm-5.3",
                             url=base + CHEMIN).complete("SYS", "USER")


class FournisseursInchangesTests(unittest.TestCase):
    def test_sans_choix_le_fournisseur_de_env_reste_la_regle(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}):
            self.assertIsInstance(make_client(), GeminiClient)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "k"}):
            self.assertIsInstance(make_client(), AnthropicClient)

    def test_un_modele_du_catalogue_passe_par_openrouter(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "k"}):
            client = make_client(model="z-ai/glm-5.3", provider="openrouter")
        self.assertIsInstance(client, OpenRouterClient)
        self.assertEqual(client.model, "z-ai/glm-5.3")

    def test_un_fournisseur_sans_client_est_refuse_avec_la_raison(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.ensure_callable("nous", "z-ai/glm-5.3")
        self.assertIn("nous", str(ctx.exception))
        self.assertIn("OpenRouter", str(ctx.exception))
        mc.ensure_callable("openrouter", "z-ai/glm-5.3")      # ne leve pas


class Base(unittest.TestCase):
    """Un projet, un producteur « llm », les autorisations, et un faux OpenRouter."""

    def setUp(self):
        i18n.set_language("fr")
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P", "orchestration")
        self.base, self.stop, self.counter = serve({}, {CHEMIN: json_route(reponse())})
        self.addCleanup(self.stop)
        self.url = self.base + CHEMIN
        self.registry = ProducerRegistry(
            self.store,
            llm_factory=lambda: FakeLLM(["livrable du fournisseur .env"], offline=False),
            model_factory=lambda m: OpenRouterClient(api_key=CLE, model=m, url=self.url),
        )
        self.engine = MissionEngine(self.cmd, self.registry)
        self.producer = self.registry.register("redacteur", "llm", ["redaction"])
        auth = self.cmd.request_authorization(self.p.id, send_action(self.producer.name))
        self.cmd.decide_authorization(auth.id, True)

    def tearDown(self):
        self.store.close()
        i18n.set_language("fr")

    # ---- outillage
    def cache_prices(self, rows: list[dict]) -> None:
        self.store.replace_model_prices(rows, fetched_at="2027-01-02T12:00:00+00:00",
                                        source=mc.OPENROUTER_MODELS_URL)

    def prix(self, model_id: str, entree: float = 0.6, sortie: float = 2.2,
             outils: bool = True) -> dict:
        return {"model_id": model_id, "provider": "openrouter", "price_in": entree,
                "price_out": sortie, "supports_tools": outils}

    def tache(self, titre: str, criteres: str = "contient: livrable") -> int:
        task = self.cmd.add_task(self.p.id, titre, criteres)
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        return task.id

    def envoyer(self, task_id: int) -> int:
        mission = self.engine.create_mission(task_id, self.producer.name)
        self.engine.run_mission(mission.id)
        return mission.id

    def modeles_envoyes(self) -> list[str]:
        return [json.loads(body)["model"] for body in self.counter["bodies"]]


class RoutageTests(Base):
    def test_chaque_tache_part_sur_son_propre_modele(self):
        self.cache_prices([self.prix("z-ai/glm-5.3"), self.prix("anthropic/claude-sonnet-5.6", 3, 15)])
        une, deux = self.tache("une"), self.tache("deux")
        self.cmd.choose_model_for_task(une, "z-ai/glm-5.3")
        self.cmd.choose_model_for_task(deux, "anthropic/claude-sonnet-5.6")

        self.envoyer(une)
        self.envoyer(deux)

        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3", "anthropic/claude-sonnet-5.6"])
        self.assertEqual(self.store.get_task(une).status, TaskStatus.RESULTAT_RECU)
        journaux = [e["detail"] for e in self.store.list_events(self.p.id) if e["kind"] == "mission_envoyee"]
        self.assertTrue(any("modele z-ai/glm-5.3" in detail for detail in journaux))
        self.assertTrue(any("modele anthropic/claude-sonnet-5.6" in detail for detail in journaux))

    def test_le_projet_s_applique_aux_taches_sans_choix_propre(self):
        self.cache_prices([self.prix("z-ai/glm-5.3")])
        self.cmd.choose_model_for_project(self.p.id, "z-ai/glm-5.3")
        self.envoyer(self.tache("sans choix"))
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])

    def test_la_tache_l_emporte_sur_le_projet(self):
        self.cache_prices([self.prix("z-ai/glm-5.3"), self.prix("deepseek/deepseek-v4-pro")])
        self.cmd.choose_model_for_project(self.p.id, "z-ai/glm-5.3")
        task = self.tache("la sienne")
        self.cmd.choose_model_for_task(task, "deepseek/deepseek-v4-pro")
        self.envoyer(task)
        self.assertEqual(self.modeles_envoyes(), ["deepseek/deepseek-v4-pro"])

    def test_le_choix_global_s_applique_ensuite(self):
        self.cache_prices([self.prix("z-ai/glm-5.3")])
        mc.select(self.store, "z-ai/glm-5.3")
        self.envoyer(self.tache("global"))
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])

    def test_retirer_un_choix_fait_retomber_sur_le_suivant(self):
        self.cache_prices([self.prix("z-ai/glm-5.3"), self.prix("deepseek/deepseek-v4-pro")])
        mc.select(self.store, "z-ai/glm-5.3")
        self.cmd.choose_model_for_project(self.p.id, "deepseek/deepseek-v4-pro")
        task = self.tache("t")
        self.cmd.choose_model_for_task(task, "deepseek/deepseek-v4-pro")
        self.assertEqual(self.cmd.model_for(self.p.id, task)[0], "tache")
        self.cmd.clear_model_for_task(task)
        self.assertEqual(self.cmd.model_for(self.p.id, task)[:2], ("projet", "openrouter"))
        self.cmd.clear_model_for_project(self.p.id)
        self.assertEqual(self.cmd.model_for(self.p.id, task)[0], "choix")

    def test_sans_aucun_choix_le_client_de_env_repond(self):
        with mock.patch.dict(os.environ, PRIX_ENV):     # prix de .env : le fournisseur par defaut
            self.envoyer(self.tache("defaut"))
        self.assertEqual(self.counter["n"], 0)          # aucun appel OpenRouter
        self.assertIsNone(self.cmd.model_for(self.p.id, 1))
        livrable = self.store.latest_deliverable(self.store.list_missions(self.p.id)[0].id)
        self.assertEqual(livrable.content, "livrable du fournisseur .env")

    def test_un_modele_inconnu_est_refuse_au_lancement(self):
        # Un choix stocke qui n'existe plus dans l'instantane (catalogue mis a jour) est refuse
        # avec les proches, jamais remplace en silence par un autre modele.
        task = self.tache("perimee")
        self.store.set_setting(f"model:task:{task}", "openrouter|modele/disparu")
        with self.assertRaises(mc.CatalogError):
            self.envoyer(task)
        self.assertEqual(self.counter["n"], 0)


class OutilsTests(Base):
    def test_un_modele_sans_outils_est_refuse_sur_une_tache_qui_les_exige(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", outils=False)])
        self.cmd.choose_model_for_task(self.tache("avec outils", "contient: x; outils"), "z-ai/glm-5.3")
        with self.assertRaises(mc.CatalogError) as ctx:
            self.envoyer(1)
        self.assertIn("z-ai/glm-5.3", str(ctx.exception))
        self.assertIn("outils", str(ctx.exception))
        self.assertEqual(self.counter["n"], 0)          # rien n'est parti

    def test_un_modele_qui_supporte_les_outils_passe(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", outils=True)])
        self.cmd.choose_model_for_task(self.tache("avec outils", "outils"), "z-ai/glm-5.3")
        self.envoyer(1)
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])

    def test_un_support_inconnu_est_refuse_avec_la_raison(self):
        # Aucun prix en cache : on ne sait pas si le modele sait appeler des outils.
        self.cmd.choose_model_for_task(self.tache("avec outils", "outils"), "z-ai/glm-5.3")
        with self.assertRaises(mc.CatalogError) as ctx:
            self.envoyer(1)
        self.assertIn("modeles-rafraichir", str(ctx.exception))

    def test_la_selection_peut_exiger_les_outils(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", outils=False), self.prix("openai/gpt-6.3-astra")])
        with self.assertRaises(mc.CatalogError):
            mc.select(self.store, "z-ai/glm-5.3", require_tools=True)
        provider, entry = mc.select(self.store, "openai/gpt-6.3-astra", require_tools=True)
        self.assertEqual((provider, entry.id), ("openrouter", "openai/gpt-6.3-astra"))

    def test_la_liste_filtree_ne_garde_que_les_modeles_a_outils(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", outils=True),
                           self.prix("anthropic/claude-sonnet-5.6", outils=False)])
        listing = render_models(SimpleNamespace(store=self.store), outils=True)
        self.assertIn("z-ai/glm-5.3", listing)
        self.assertNotIn("anthropic/claude-sonnet-5.6", listing)
        complet = render_models(SimpleNamespace(store=self.store))
        self.assertIn("anthropic/claude-sonnet-5.6", complet)


class CoutTests(Base):
    def test_le_prix_du_modele_alimente_le_cout(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", 0.6, 2.2)])
        self.cmd.choose_model_for_task(self.tache("prix connu"), "z-ai/glm-5.3")
        self.envoyer(1)
        attendu = estimate_cost(100, 20, (0.6, 2.2))
        self.assertAlmostEqual(self.cmd.total_spent(self.p.id), attendu)
        usage = self.store.usage_by_producer(self.p.id)[0]
        self.assertEqual(usage["couts_inconnus"], 0)

    def test_un_modele_sans_prix_reste_a_cout_inconnu(self):
        with mock.patch.dict(os.environ, PRIX_ENV):
            self.cmd.choose_model_for_task(self.tache("sans prix"), "anthropic/claude-sonnet-5.6")
            with self.assertRaises(CostUnknown):
                self.envoyer(1)
            self.assertEqual(self.counter["n"], 0)      # le modele n'a jamais ete appele
            self.assertFalse(self.cmd.prices_known("anthropic/claude-sonnet-5.6"))
            # les prix de .env ne prennent pas le relais : ils decrivent un autre fournisseur
            self.assertEqual(self.cmd.prices_for_model("anthropic/claude-sonnet-5.6"), None)

            demande = [a for a in self.store.list_authorizations(self.p.id) if a.action == "cout_inconnu"]
            self.assertEqual(len(demande), 1)
            self.cmd.decide_authorization(demande[0].id, True)

            self.envoyer(1)
            self.assertEqual(self.modeles_envoyes(), ["anthropic/claude-sonnet-5.6"])
            usage = self.store.usage_by_producer(self.p.id)[0]
            self.assertEqual(usage["couts_inconnus"], 1)     # marque, pas presente comme gratuit
            self.assertEqual(usage["cout"], 0.0)
            self.assertEqual(cost_label(usage), i18n.t("cout_inconnu"))

    def test_un_cout_partiellement_inconnu_s_affiche_avec_sa_part(self):
        ligne = {"appels": 3, "cout": 1.5, "couts_inconnus": 1}
        self.assertIn("1.5000", cost_label(ligne))
        self.assertIn("1 appel", cost_label(ligne))
        self.assertEqual(cost_label({"appels": 1, "cout": 0.0, "couts_inconnus": 0}), "0.0000")

    def test_un_producteur_sans_modele_ne_change_pas_de_cout(self):
        self.registry.register("simule", "simulated", ["texte"], 0.25)
        auth = self.cmd.request_authorization(self.p.id, "envoyer_mission:simule")
        self.cmd.decide_authorization(auth.id, True)
        mission = self.engine.create_mission(self.tache("simulee"), "simule")
        self.engine.run_mission(mission.id)
        usage = [u for u in self.store.usage_by_producer(self.p.id) if u["producteur"] == "simule"][0]
        self.assertEqual(usage["couts_inconnus"], 0)


class BudgetTests(Base):
    """Le budget se verifie AVANT l'appel, sur une borne haute calculee avec les prix du modele."""

    def test_une_borne_haute_refuse_avant_d_appeler(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", 0.6, 2.2)])
        self.cmd.choose_model_for_task(self.tache("borne"), "z-ai/glm-5.3")
        self.cmd.set_budget(self.p.id, 0.001)          # bien moins que la borne haute
        with self.assertRaises(BudgetExceeded):
            self.envoyer(1)
        self.assertEqual(self.counter["n"], 0)          # aucun appel
        self.assertTrue([e for e in self.store.list_events(self.p.id) if e["kind"] == "budget_depasse"])

    def test_la_borne_utilise_les_prix_du_modele_resolu(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", 0.6, 2.2),
                           self.prix("anthropic/claude-opus-5.6", 100.0, 500.0)])
        self.cmd.set_budget(self.p.id, 1.0)
        cher = self.tache("cher")
        self.cmd.choose_model_for_task(cher, "anthropic/claude-opus-5.6")
        with self.assertRaises(BudgetExceeded):
            self.envoyer(cher)
        self.assertEqual(self.counter["n"], 0)

        abordable = self.tache("abordable")
        self.cmd.choose_model_for_task(abordable, "z-ai/glm-5.3")
        self.envoyer(abordable)
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])

    def test_un_budget_suffisant_laisse_passer(self):
        self.cache_prices([self.prix("z-ai/glm-5.3", 0.6, 2.2)])
        self.cmd.choose_model_for_task(self.tache("large"), "z-ai/glm-5.3")
        self.cmd.set_budget(self.p.id, 10.0)
        self.envoyer(1)
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])


class GratuitTests(Base):
    """Un modele publie a 0 est GRATUIT ; un modele sans prix reste a cout inconnu.

    Les deux ne se confondent jamais : le gratuit ne demande aucune approbation, l'inconnu
    demande toujours la sienne.
    """

    def gratuit(self, model_id: str, outils: bool = True) -> dict:
        return {"model_id": model_id, "provider": "openrouter", "price_in": 0.0,
                "price_out": 0.0, "supports_tools": outils, "free": True}

    def test_un_modele_gratuit_ne_demande_aucune_approbation(self):
        self.cache_prices([self.gratuit("z-ai/glm-5.3")])
        self.cmd.choose_model_for_task(self.tache("gratuite"), "z-ai/glm-5.3")
        self.assertTrue(self.cmd.prices_known("z-ai/glm-5.3"))
        self.assertTrue(mc.is_free(self.store, "z-ai/glm-5.3"))
        self.envoyer(1)                                   # aucune CostUnknown
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])
        usage = self.store.usage_by_producer(self.p.id)[0]
        self.assertEqual((usage["cout"], usage["couts_inconnus"]), (0.0, 0))
        self.assertEqual(cost_label(usage), "0.0000")      # un vrai 0, pas un cout inconnu
        self.assertEqual([a for a in self.store.list_authorizations(self.p.id)
                          if a.action == "cout_inconnu"], [])

    def test_un_modele_sans_prix_reste_a_cout_inconnu(self):
        self.cache_prices([self.prix("z-ai/glm-5.3")])     # un autre modele a des prix
        self.cmd.choose_model_for_task(self.tache("inconnue"), "anthropic/claude-sonnet-5.6")
        self.assertFalse(mc.is_free(self.store, "anthropic/claude-sonnet-5.6"))
        with self.assertRaises(CostUnknown):
            self.envoyer(1)
        self.assertEqual(self.counter["n"], 0)

    def test_l_affichage_distingue_gratuit_et_inconnu(self):
        self.cache_prices([self.gratuit("z-ai/glm-5.3")])
        listing = render_models(SimpleNamespace(store=self.store))
        ligne = [l for l in listing.splitlines()
                 if "z-ai/glm-5.3" in l and i18n.t("modeles_marque_defaut") in l]
        self.assertTrue(ligne and i18n.t("modeles_marque_gratuit").strip() in ligne[0], listing)
        self.cmd.choose_model_for_project(self.p.id, "z-ai/glm-5.3")
        texte = "\n".join(render_selection(SimpleNamespace(store=self.store), self.p.id))
        self.assertIn(i18n.t("modele_prix_gratuit")[:20], texte)
        self.assertNotIn(i18n.t("modele_prix_aucun")[:20], texte)

        autre = [l for l in listing.splitlines()
                 if "anthropic/claude-sonnet-5.6" in l]
        self.assertTrue(autre and i18n.t("modeles_marque_gratuit").strip() not in autre[0])

    def test_la_limite_de_debit_des_gratuits_est_dite(self):
        base, stop, _ = serve({}, {CHEMIN: json_route({"error": "free-models-per-day"}, status=429)})
        self.addCleanup(stop)
        with self.assertRaises(LLMError) as ctx:
            OpenRouterClient(api_key=CLE, model="z-ai/glm-5.3",
                             url=base + CHEMIN).complete("SYS", "USER")
        message = str(ctx.exception)
        self.assertIn("limite de debit", message)
        self.assertIn("50", message)
        self.assertNotIn(CLE, message)

    def test_un_modele_gratuit_reste_appelable_avec_ses_outils(self):
        self.cache_prices([self.gratuit("z-ai/glm-5.3", outils=True)])
        self.cmd.choose_model_for_task(self.tache("outils", "outils"), "z-ai/glm-5.3")
        self.envoyer(1)
        self.assertEqual(self.modeles_envoyes(), ["z-ai/glm-5.3"])


class ModelesEnregistresTests(Base):
    """Un modele declare a la main se choisit et s'appelle comme ceux de l'instantane."""

    def test_un_modele_enregistre_se_choisit_et_s_appelle(self):
        ligne = mc.register(self.store, "mon-fournisseur/mon-modele", "openrouter", 0.5, 1.5, True)
        self.assertEqual((ligne["model_id"], ligne["provider"]), ("mon-fournisseur/mon-modele", "openrouter"))
        self.assertIn("mon-fournisseur/mon-modele", render_models(SimpleNamespace(store=self.store)))
        self.assertIn(i18n.t("modeles_enregistres_entete").strip(),
                      render_models(SimpleNamespace(store=self.store)))

        self.cmd.choose_model_for_task(self.tache("enregistre"), "mon-fournisseur/mon-modele")
        self.envoyer(1)
        self.assertEqual(self.modeles_envoyes(), ["mon-fournisseur/mon-modele"])
        self.assertAlmostEqual(self.cmd.total_spent(self.p.id), estimate_cost(100, 20, (0.5, 1.5)))

    def test_le_retrait_rend_l_identifiant_inconnu(self):
        mc.register(self.store, "mon-fournisseur/mon-modele", "openrouter", 0.5, 1.5, True)
        self.assertTrue(mc.unregister(self.store, "mon-fournisseur/mon-modele"))
        self.assertFalse(mc.unregister(self.store, "mon-fournisseur/mon-modele"))
        with self.assertRaises(mc.CatalogError):
            mc.select(self.store, "mon-fournisseur/mon-modele")

    def test_un_modele_enregistre_sans_prix_reste_a_cout_inconnu(self):
        mc.register(self.store, "mon-fournisseur/sans-prix", "openrouter", None, None, None)
        self.cmd.choose_model_for_task(self.tache("sans prix"), "mon-fournisseur/sans-prix")
        with self.assertRaises(CostUnknown):
            self.envoyer(1)
        self.assertEqual(self.counter["n"], 0)
        demande = [a for a in self.store.list_authorizations(self.p.id) if a.action == "cout_inconnu"]
        self.cmd.decide_authorization(demande[0].id, True)
        self.envoyer(1)
        self.assertEqual(self.modeles_envoyes(), ["mon-fournisseur/sans-prix"])
        usage = self.store.usage_by_producer(self.p.id)[0]
        self.assertEqual((usage["couts_inconnus"], usage["cout"]), (1, 0.0))

    def test_un_fournisseur_sans_client_est_refuse_a_l_enregistrement(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.register(self.store, "mon-fournisseur/mon-modele", "nous", 1.0, 2.0, None)
        self.assertIn("OpenRouter", str(ctx.exception))
        self.assertEqual(mc.registered(self.store), [])

    def test_un_identifiant_de_l_instantane_n_est_pas_a_enregistrer(self):
        with self.assertRaises(mc.CatalogError):
            mc.register(self.store, "z-ai/glm-5.3", "openrouter", 1.0, 2.0, None)

    def test_un_seul_prix_est_refuse(self):
        with self.assertRaises(mc.CatalogError):
            mc.register(self.store, "mon-fournisseur/mon-modele", "openrouter", 1.0, None, None)
        self.assertEqual(mc.registered(self.store), [])

    def test_les_outils_declares_decident_du_refus(self):
        mc.register(self.store, "mon-fournisseur/sans-outils", "openrouter", 1.0, 2.0, False)
        self.cmd.choose_model_for_task(self.tache("avec outils", "outils"), "mon-fournisseur/sans-outils")
        with self.assertRaises(mc.CatalogError):
            self.envoyer(1)
        self.assertEqual(self.counter["n"], 0)

    def test_un_modele_declare_gratuit_ne_demande_aucune_approbation(self):
        mc.register(self.store, "mon-fournisseur/gratuit", "openrouter", supports_tools=True, free=True)
        self.assertTrue(mc.is_free(self.store, "mon-fournisseur/gratuit"))
        self.assertTrue(self.cmd.prices_known("mon-fournisseur/gratuit"))
        tache = self.tache("gratuite")
        self.cmd.choose_model_for_task(tache, "mon-fournisseur/gratuit")
        self.envoyer(1)                                   # aucune CostUnknown
        self.assertEqual(self.modeles_envoyes(), ["mon-fournisseur/gratuit"])
        usage = self.store.usage_by_producer(self.p.id)[0]
        self.assertEqual((usage["cout"], usage["couts_inconnus"]), (0.0, 0))
        listing = render_models(SimpleNamespace(store=self.store))
        self.assertIn(i18n.t("modeles_marque_gratuit").strip(), listing)
        self.assertIn(i18n.t("modele_prix_gratuit")[:20],
                      "\n".join(render_selection(SimpleNamespace(store=self.store), self.p.id, tache)))

    def test_un_prix_declare_a_zero_sans_gratuit_reste_non_renseigne(self):
        mc.register(self.store, "mon-fournisseur/zero", "openrouter", 0, 0)
        self.assertFalse(mc.is_free(self.store, "mon-fournisseur/zero"))
        self.assertIsNone(mc.prices_for(self.store, "mon-fournisseur/zero"))
        self.cmd.choose_model_for_task(self.tache("zero"), "mon-fournisseur/zero")
        with self.assertRaises(CostUnknown):
            self.envoyer(1)
        self.assertEqual(self.counter["n"], 0)

    def test_gratuit_et_prix_declares_sont_contradictoires(self):
        with self.assertRaises(mc.CatalogError):
            mc.register(self.store, "mon-fournisseur/mixte", "openrouter", 1.0, 2.0, None, free=True)
        self.assertEqual(mc.registered(self.store), [])

    def test_le_retrait_du_modele_choisi_est_refuse_au_lancement(self):
        mc.register(self.store, "mon-fournisseur/mon-modele", "openrouter", 1.0, 2.0, True)
        task = self.tache("retire")
        self.cmd.choose_model_for_task(task, "mon-fournisseur/mon-modele")
        mc.unregister(self.store, "mon-fournisseur/mon-modele")
        with self.assertRaises(mc.CatalogError):
            self.envoyer(task)


class AffichageTests(Base):
    def test_le_modele_effectif_dit_d_ou_il_vient(self):
        self.cache_prices([self.prix("z-ai/glm-5.3")])
        self.cmd.choose_model_for_project(self.p.id, "z-ai/glm-5.3")
        lignes = render_selection(SimpleNamespace(store=self.store), self.p.id)
        texte = "\n".join(lignes)
        self.assertIn("z-ai/glm-5.3", texte)
        self.assertIn(i18n.t("modele_portee_projet"), texte)
        self.assertIn(i18n.t("modele_outils_oui"), texte)

    def test_un_modele_sans_prix_est_annonce_a_cout_inconnu(self):
        self.cmd.choose_model_for_project(self.p.id, "z-ai/glm-5.3")
        texte = "\n".join(render_selection(SimpleNamespace(store=self.store), self.p.id))
        self.assertIn(i18n.t("modele_prix_aucun")[:40], texte)
        self.assertIn(i18n.t("modele_outils_inconnu")[:30], texte)

    def test_sans_choix_l_affichage_nomme_le_fournisseur_de_env(self):
        texte = "\n".join(render_selection(SimpleNamespace(store=self.store), self.p.id))
        self.assertIn(i18n.t("modele_effectif_aucun", modele="x", fournisseur="y")[:20], texte)
        self.assertIn("anthropic", texte)


class RegistryTests(Base):
    def test_deux_taches_deux_adaptateurs(self):
        premier = self.registry.adapter_for(self.producer.name, "z-ai/glm-5.3")
        second = self.registry.adapter_for(self.producer.name, "deepseek/deepseek-v4-pro")
        self.assertIsNot(premier, second)
        self.assertEqual((premier.model_id, second.model_id),
                         ("z-ai/glm-5.3", "deepseek/deepseek-v4-pro"))
        self.assertIs(self.registry.adapter_for(self.producer.name, "z-ai/glm-5.3"), premier)

    def test_un_adaptateur_injecte_garde_la_main(self):
        factice = FakeLLM(["injecte"])
        self.registry.set_adapter(self.producer.name, factice)
        self.assertIs(self.registry.adapter_for(self.producer.name), factice)

    def test_un_producteur_sans_client_llm_est_refuse(self):
        registry = ProducerRegistry(self.store)     # aucune fabrique de client de .env
        registry.register("sans", "llm", [])
        with self.assertRaises(ProducerError):
            registry.adapter_for("sans")


if __name__ == "__main__":
    unittest.main()
