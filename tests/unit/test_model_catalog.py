"""Catalogue de modeles : liste statique (instantane MIT), garde-fou des identifiants, prix reels caches.

Aucun test ne touche le reseau : l'API OpenRouter est simulee par le faux serveur local de
`tests/helpers.py`, comme les autres tests de lecture web. Ce qui est verifie ici :

- le fichier source est repris tel quel (fournisseurs, defaut, attribution) et reste un instantane ;
- un identifiant inconnu est refuse, avec les proches ;
- les prix sont convertis (par jeton -> par million), caches avec leur date, et rafraichis
  seulement sur demande explicite, derriere la permission « acceder_web » ;
- un modele sans prix reste a cout inconnu : la regle existante n'est pas contournee.
"""
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.errors import CostUnknown, PermissionDenied
from ai_commander.integrations import model_catalog as mc
from ai_commander.integrations.llm import estimate_cost
from ai_commander.integrations.web import ACTION_WEB, WebGateway
from ai_commander.interfaces.cli.main import render_models, render_prices
from ai_commander.memory.project_store import ProjectStore
from tests.helpers import serve

PRIX_ENV = {"AI_COMMANDER_PRICE_IN": "3", "AI_COMMANDER_PRICE_OUT": "15"}
SANS_PRIX = {"AI_COMMANDER_PRICE_IN": "0", "AI_COMMANDER_PRICE_OUT": "0"}

PAYLOAD = {"data": [
    {"id": "z-ai/glm-5.3",
     "pricing": {"prompt": "0.0000006", "completion": "0.0000022"},
     "supported_parameters": ["tools", "temperature"]},
    {"id": "anthropic/claude-sonnet-5.6",
     "pricing": {"prompt": "0.000003", "completion": "0.000015"},
     "supported_parameters": ["temperature"]},
    {"id": "gratuit/modele:free",
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "sans/prix", "pricing": {}, "supported_parameters": []},
    {"id": "hors/instantane",
     "pricing": {"prompt": "0.000001", "completion": "0.000002"},
     "supported_parameters": ["tools"]},
]}


def json_route(payload) -> tuple:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return 200, {"Content-Type": "application/json"}, body


class CatalogFileTests(unittest.TestCase):
    def setUp(self):
        self.catalog = mc.load_catalog()

    def test_deux_fournisseurs_et_le_defaut_commun(self):
        self.assertEqual(sorted(self.catalog.providers), ["nous", "openrouter"])
        self.assertEqual(len(self.catalog.ids()), 92)
        for name, provider in self.catalog.providers.items():
            with self.subTest(fournisseur=name):
                self.assertEqual(provider.default, "z-ai/glm-5.3")

    def test_l_instantane_dit_d_ou_il_vient(self):
        self.assertEqual(self.catalog.source, mc.CATALOG_SOURCE)
        self.assertIn("MIT", self.catalog.license)
        self.assertIn("Nous Research", self.catalog.license)
        self.assertRegex(self.catalog.snapshot_at, r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(self.catalog.updated_at)          # date du fichier source, pas la notre
        self.assertTrue(mc.CATALOG_PATH.is_file())
        self.assertTrue((mc.CATALOG_PATH.parent / "MODEL-CATALOG.md").is_file())

    def test_un_fournisseur_et_un_identifiant_se_resolvent(self):
        fournisseur, entry = mc.resolve("z-ai/glm-5.3", self.catalog)
        self.assertEqual(fournisseur, "openrouter")
        self.assertTrue(entry.is_default)
        self.assertEqual(mc.resolve("anthropic/claude-fable-5.2", self.catalog)[0], "openrouter")

    def test_un_identifiant_inconnu_est_refuse_avec_les_proches(self):
        with self.assertRaises(mc.CatalogError) as ctx:
            mc.resolve("z-ai/glm-5", self.catalog)
        self.assertIn("z-ai/glm-5.3", str(ctx.exception))
        with self.assertRaises(mc.CatalogError):
            mc.resolve("", self.catalog)
        self.assertEqual(mc.suggestions("anthropic/claude-sonnnet-5.6", self.catalog.ids())[0],
                         "anthropic/claude-sonnet-5.6")

    def test_un_catalogue_mal_forme_est_refuse(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "c.json"
            bad.write_text(json.dumps({"providers": {"x": {"models": []}}}), encoding="utf-8")
            with self.assertRaises(mc.CatalogError):
                mc.load_catalog(bad)
            bad.write_text("{pas du json", encoding="utf-8")
            with self.assertRaises(mc.CatalogError):
                mc.load_catalog(bad)
            with self.assertRaises(mc.CatalogError):
                mc.load_catalog(Path(tmp) / "absent.json")


class ConversionTests(unittest.TestCase):
    def test_prix_par_jeton_converti_par_million(self):
        rows = {r["model_id"]: r for r in mc.parse_openrouter(json.dumps(PAYLOAD).encode())}
        self.assertAlmostEqual(rows["z-ai/glm-5.3"]["price_in"], 0.6)
        self.assertAlmostEqual(rows["z-ai/glm-5.3"]["price_out"], 2.2)
        self.assertTrue(rows["z-ai/glm-5.3"]["supports_tools"])
        self.assertFalse(rows["anthropic/claude-sonnet-5.6"]["supports_tools"])

    def test_un_prix_publie_a_zero_est_gratuit_et_un_prix_absent_est_inconnu(self):
        rows = {r["model_id"]: r for r in mc.parse_openrouter(json.dumps(PAYLOAD).encode())}
        self.assertEqual(rows["gratuit/modele:free"]["price_in"], 0.0)   # 0 publie = gratuit
        self.assertEqual(rows["gratuit/modele:free"]["price_out"], 0.0)
        self.assertTrue(rows["gratuit/modele:free"]["free"])
        self.assertIsNone(rows["sans/prix"]["price_in"])                 # absent = inconnu
        self.assertFalse(rows["sans/prix"]["free"])

    def test_une_reponse_inexploitable_est_refusee(self):
        for payload in (b"<html>non</html>", b"{}", json.dumps({"data": []}).encode()):
            with self.subTest(payload=payload[:20]):
                with self.assertRaises(mc.CatalogError):
                    mc.parse_openrouter(payload)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language("fr")
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P", "catalogue")
        self.base, self.stop, self.counter = serve({"/api/v1/models": json_route(PAYLOAD)})
        self.addCleanup(self.stop)
        self.url = self.base + "/api/v1/models"

    def tearDown(self):
        self.store.close()
        i18n.set_language("fr")

    def gateway(self, permission: bool = True) -> WebGateway:
        gw = WebGateway(self.cmd, allow_private=True)
        if permission:
            auth = self.cmd.request_authorization(self.p.id, ACTION_WEB)
            self.cmd.decide_authorization(auth.id, True)
        return gw

    def test_les_prix_sont_caches_avec_leur_date(self):
        report = mc.refresh_prices(self.store, self.gateway(), self.p.id, url=self.url)
        self.assertEqual((report["total"], report["priced"], report["sans_prix"],
                          report["hors_instantane"]), (5, 4, 1, 2))   # le gratuit est hors instantane
        self.assertEqual(report["gratuits"], 1)
        self.assertEqual(self.counter["n"], 1)
        row = self.store.get_model_price("z-ai/glm-5.3")
        self.assertAlmostEqual(row["price_in"], 0.6)
        self.assertEqual(row["provider"], "openrouter")
        self.assertEqual(row["source"], self.url)
        self.assertIn("+00:00", row["fetched_at"])
        self.assertEqual(self.store.model_prices_fetched_at(), row["fetched_at"])
        self.assertEqual(self.store.get_model_price("hors/instantane")["provider"], mc.PRICE_PROVIDER)
        gratuit = self.store.get_model_price("gratuit/modele:free")
        self.assertEqual((gratuit["price_in"], gratuit["free"]), (0.0, 1))   # gratuit, pas inconnu
        self.assertIsNone(self.store.get_model_price("sans/prix"))

    def test_sans_permission_acceder_web_rien_n_est_lu(self):
        with self.assertRaises(PermissionDenied):
            mc.refresh_prices(self.store, self.gateway(permission=False), self.p.id, url=self.url)
        self.assertEqual(self.counter["n"], 0)
        self.assertEqual(self.store.list_model_prices(), [])

    def test_une_reponse_ratee_ne_detruit_pas_le_cache(self):
        mc.refresh_prices(self.store, self.gateway(), self.p.id, url=self.url)
        before = self.store.list_model_prices()
        base, stop, _ = serve({"/api/v1/models": (200, {"Content-Type": "text/html"}, b"<html>x</html>")})
        self.addCleanup(stop)
        with self.assertRaises(mc.CatalogError):
            mc.refresh_prices(self.store, self.gateway(), self.p.id, url=base + "/api/v1/models")
        self.assertEqual(self.store.list_model_prices(), before)   # tout ou rien

    def test_aucune_recuperation_automatique(self):
        # Lire la liste, calculer les prix, afficher : rien de tout cela n'appelle le reseau.
        mc.load_catalog()
        mc.selected_model(self.store)
        mc.effective_prices(self.store)
        mc.price_basis(self.store)
        render_models(SimpleNamespace(store=self.store))
        render_prices(SimpleNamespace(store=self.store))
        self.assertEqual(self.counter["n"], 0)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language("fr")
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P")

    def tearDown(self):
        self.store.close()
        i18n.set_language("fr")

    def test_le_choix_est_refuse_s_il_est_inconnu(self):
        with self.assertRaises(mc.CatalogError):
            mc.select(self.store, "z-ai/glm-5")
        self.assertIsNone(mc.selected_model(self.store))

    def test_le_choix_survit_et_la_liste_le_marque(self):
        fournisseur, entry = mc.select(self.store, "anthropic/claude-sonnet-5.6")
        self.assertEqual((fournisseur, entry.id), ("openrouter", "anthropic/claude-sonnet-5.6"))
        self.assertEqual(mc.selected_model(self.store), "anthropic/claude-sonnet-5.6")
        listing = render_models(SimpleNamespace(store=self.store))
        self.assertIn("z-ai/glm-5.3 (defaut)", listing)
        self.assertIn("anthropic/claude-sonnet-5.6 (choisi)", listing)
        mc.clear_selection(self.store)
        self.assertIsNone(mc.selected_model(self.store))

    def test_les_prix_du_modele_choisi_alimentent_le_calcul_de_cout(self):
        with mock.patch.dict(os.environ, PRIX_ENV):
            self.store.replace_model_prices(
                [{"model_id": "z-ai/glm-5.3", "provider": "openrouter", "price_in": 0.6,
                  "price_out": 2.2, "supports_tools": True}],
                fetched_at="2027-01-02T12:00:00+00:00", source=mc.OPENROUTER_MODELS_URL)
            mc.select(self.store, "z-ai/glm-5.3")
            self.assertEqual(self.cmd.current_prices(), (0.6, 2.2))     # catalogue, pas .env
            self.assertTrue(self.cmd.prices_known())
            self.assertAlmostEqual(estimate_cost(1_000_000, 0, self.cmd.current_prices()), 0.6)
            self.assertAlmostEqual(estimate_cost(0, 1_000_000, self.cmd.current_prices()), 2.2)
            self.assertEqual(mc.price_basis(self.store)["source"], "catalogue")
            # un autre modele choisi n'a pas de prix en cache : .env reprend la main
            mc.select(self.store, "anthropic/claude-sonnet-5.6")
            self.assertEqual(self.cmd.current_prices(), (3.0, 15.0))
            self.assertEqual(mc.price_basis(self.store)["source"], "env")

    def test_un_modele_sans_prix_reste_a_cout_inconnu(self):
        with mock.patch.dict(os.environ, SANS_PRIX):
            self.store.replace_model_prices(
                [{"model_id": "z-ai/glm-5.3", "provider": "openrouter", "price_in": 0.6,
                  "price_out": 2.2, "supports_tools": True}],
                fetched_at="2027-01-02T12:00:00+00:00", source=mc.OPENROUTER_MODELS_URL)
            mc.select(self.store, "anthropic/claude-sonnet-5.6")   # connu du catalogue, sans prix
            self.assertFalse(self.cmd.prices_known())
            self.assertEqual(mc.price_basis(self.store)["source"], "aucun")
            with self.assertRaises(CostUnknown):
                self.cmd.ensure_known_cost(self.p.id, "discussion")
            # et sans modele choisi, ni catalogue ni .env : cout inconnu, comme avant
            mc.clear_selection(self.store)
            self.assertFalse(self.cmd.prices_known())
            with self.assertRaises(CostUnknown):
                self.cmd.ensure_known_cost(self.p.id, "discussion")

    def test_sans_choix_les_prix_de_env_restent_la_regle(self):
        with mock.patch.dict(os.environ, PRIX_ENV):
            self.assertEqual(self.cmd.current_prices(), (3.0, 15.0))
            self.assertTrue(self.cmd.prices_known())
            self.assertEqual(mc.price_basis(self.store)["source"], "env")


if __name__ == "__main__":
    unittest.main()
