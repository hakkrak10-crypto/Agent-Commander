"""v0.14 etape 3 : autorisations bornees dans le temps, visibles et revocables.

Une approbation ne doit plus valoir autorisation permanente : c'est ce que le
README promettait deja et que le code ne faisait pas. Une approbation couvre
AI_COMMANDER_AUTH_APPROVAL_HOURS heures (24 par defaut), puis il faut la
redonner ; un refus ne se perime pas ; une revocation retire la decision ; et
les deux se lisent avec leur etat reel.
"""
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from ai_commander.config import settings
from ai_commander.core.commander import COST_ACTION, Commander
from ai_commander.core.errors import PermissionDenied
from ai_commander.core.models import AuthDecision, TaskStatus
from ai_commander.memory.project_store import ProjectStore
from ai_commander.orchestration.mission_engine import MissionEngine, send_action
from ai_commander.producers.registry import ProducerRegistry


def backdate(moment_hours_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=moment_hours_ago)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.registry = ProducerRegistry(self.store)
        self.engine = MissionEngine(self.cmd, self.registry)
        self.p = self.cmd.create_project("P")

    def tearDown(self):
        self.store.close()

    def approuver(self, action: str) -> int:
        auth = self.cmd.request_authorization(self.p.id, action)
        self.cmd.decide_authorization(auth.id, True)
        return auth.id

    def vieillir(self, auth_id: int, heures: float) -> None:
        self.store.conn.execute("UPDATE authorizations SET decided_at = ? WHERE id = ?",
                                (backdate(heures), auth_id))
        self.store.conn.commit()

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.store.list_events(self.p.id)]


class DureeApprobationTests(Base):
    def test_une_approbation_ne_vaut_plus_autorisation_permanente(self):
        auth_id = self.approuver("executer_commande")
        self.assertTrue(self.cmd.is_allowed(self.p.id, "executer_commande"))
        self.vieillir(auth_id, 25)                       # 25 h : la borne est 24 h
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))
        with self.assertRaises(PermissionDenied):
            self.cmd.require_permission(self.p.id, "executer_commande")
        self.assertIn("action_refusee", self.kinds())

    def test_elle_tient_encore_juste_avant_la_borne(self):
        auth_id = self.approuver("executer_commande")
        self.vieillir(auth_id, 23)
        self.assertTrue(self.cmd.is_allowed(self.p.id, "executer_commande"))

    def test_la_duree_se_regle_par_variable(self):
        auth_id = self.approuver("executer_commande")
        with mock.patch.dict(os.environ, {"AI_COMMANDER_AUTH_APPROVAL_HOURS": "48"}):
            self.vieillir(auth_id, 25)
            self.assertTrue(self.cmd.is_allowed(self.p.id, "executer_commande"))
        with mock.patch.dict(os.environ, {"AI_COMMANDER_AUTH_APPROVAL_HOURS": "2"}):
            self.vieillir(auth_id, 3)
            self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))

    def test_valeur_invalide_garde_24_heures(self):
        for bad in ("", "0", "-5", "abc"):
            with mock.patch.dict(os.environ, {"AI_COMMANDER_AUTH_APPROVAL_HOURS": bad}):
                self.assertEqual(settings.authorization_hours(), 24.0, bad)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_AUTH_APPROVAL_HOURS": "0.5"}):
            self.assertEqual(settings.authorization_hours(), 0.5)

    def test_un_refus_ne_se_perime_pas(self):
        auth = self.cmd.request_authorization(self.p.id, "executer_commande")
        self.cmd.decide_authorization(auth.id, False)
        self.vieillir(auth.id, 72)
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))

    def test_la_mission_redemande_l_autorisation_apres_la_borne(self):
        self.registry.register("sim", "simulated", ["redaction"], est_cost=0.5)
        task = self.cmd.add_task(self.p.id, "T", "contient: a")
        self.cmd.set_task_status(task.id, TaskStatus.PRETE)
        auth_id = self.approuver(send_action("sim"))
        mission = self.engine.create_mission(task.id, "sim")
        self.engine.run_mission(mission.id)              # autorisation fraiche : passe
        self.vieillir(auth_id, 25)
        task2 = self.cmd.add_task(self.p.id, "T2", "contient: a")
        self.cmd.set_task_status(task2.id, TaskStatus.PRETE)
        mission2 = self.engine.create_mission(task2.id, "sim")
        with self.assertRaises(PermissionDenied):
            self.engine.run_mission(mission2.id)


class RevocationTests(Base):
    def test_revoquer_retire_l_autorisation(self):
        auth_id = self.approuver("executer_commande")
        self.assertTrue(self.cmd.is_allowed(self.p.id, "executer_commande"))
        self.cmd.revoke_authorization(auth_id)
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))
        self.assertIn("autorisation_revoquee", self.kinds())
        with self.assertRaises(ValueError):
            self.cmd.revoke_authorization(auth_id)       # deja revoquee
        with self.assertRaises(ValueError):
            self.cmd.revoke_authorization(999)           # inconnue

    def test_une_revocation_ne_ressuscite_pas_une_approbation_plus_ancienne(self):
        premiere = self.approuver("executer_commande")
        seconde = self.approuver("executer_commande")
        self.cmd.revoke_authorization(seconde)
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))
        etats = {a["id"]: a["etat"] for a in self.cmd.list_authorizations(self.p.id)}
        self.assertEqual(etats[premiere], "active")
        self.assertEqual(etats[seconde], "revoquee")

    def test_revoquer_une_demande_en_attente(self):
        auth = self.cmd.request_authorization(self.p.id, "executer_commande")
        self.cmd.revoke_authorization(auth.id)
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))
        etats = {a["id"]: a["etat"] for a in self.cmd.list_authorizations(self.p.id)}
        self.assertEqual(etats[auth.id], "revoquee")

    def test_revoquer_l_approbation_cout_inconnu_relance_la_demande(self):
        auth = self.cmd.request_authorization(self.p.id, COST_ACTION)
        self.cmd.decide_authorization(auth.id, True)
        self.cmd.revoke_authorization(auth.id)
        with mock.patch.object(settings, "prices_configured", return_value=False):
            from ai_commander.core.errors import CostUnknown
            with self.assertRaises(CostUnknown):
                self.cmd.ensure_known_cost(self.p.id, "discussion")
        en_attente = [a for a in self.store.list_authorizations(self.p.id)
                      if a.action == COST_ACTION and a.decision == AuthDecision.EN_ATTENTE]
        self.assertEqual(len(en_attente), 1)             # une nouvelle demande, pas un blocage


class VisibiliteTests(Base):
    def test_les_etats_se_lisent(self):
        self.approuver("executer_commande")
        expiree = self.approuver("envoyer_mission:sim")
        self.vieillir(expiree, 30)
        refusee = self.cmd.request_authorization(self.p.id, "envoyer_mission:autre")
        self.cmd.decide_authorization(refusee.id, False)
        self.cmd.request_authorization(self.p.id, "envoyer_mission:troisieme")
        etats = [a["etat"] for a in self.cmd.list_authorizations(self.p.id)]
        self.assertEqual(etats, ["active", "expiree", "refusee", "en_attente"])

    def test_l_expiration_est_affichee(self):
        auth_id = self.approuver("executer_commande")
        a = [x for x in self.cmd.list_authorizations(self.p.id) if x["id"] == auth_id][0]
        self.assertIsNotNone(a["expire"])
        expire = datetime.fromisoformat(a["expire"])
        decide = datetime.fromisoformat(a["decide"])
        self.assertAlmostEqual((expire - decide).total_seconds(), 24 * 3600, delta=2)


class AutorisationsPermanentesBorneesTests(Base):
    def test_une_autorisation_permanente_peut_avoir_une_duree(self):
        self.cmd.set_mode(self.p.id, "autorise")
        g = self.cmd.add_grant(self.p.id, "executer_commande", hours=2)
        self.assertIsNotNone(g.expires_at)
        self.assertTrue(self.cmd.is_allowed(self.p.id, "executer_commande"))
        self.store.conn.execute("UPDATE standing_grants SET expires_at = ? WHERE id = ?",
                                (backdate(3), g.id))
        self.store.conn.commit()
        self.assertFalse(self.cmd.is_allowed(self.p.id, "executer_commande"))
        self.assertEqual(self.cmd.describe_grant(self.store.get_grant(g.id))["etat"], "expiree")

    def test_etats_d_une_autorisation_permanente(self):
        self.cmd.set_mode(self.p.id, "autorise")
        g = self.cmd.add_grant(self.p.id, "envoyer_mission:sim", max_uses=1)
        self.assertEqual(self.cmd.describe_grant(g)["etat"], "active")
        self.cmd.require_permission(self.p.id, send_action("sim"))
        self.assertEqual(self.cmd.describe_grant(self.store.get_grant(g.id))["etat"], "epuisee")
        self.cmd.revoke_grant(g.id)
        self.assertEqual(self.cmd.describe_grant(self.store.get_grant(g.id))["etat"], "revoquee")

    def test_une_duree_invalide_est_refusee(self):
        with self.assertRaises(ValueError):
            self.cmd.add_grant(self.p.id, "executer_commande", hours=0)


class MigrationTests(unittest.TestCase):
    def test_base_v0_13_migree_avec_sauvegarde(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v013.db")
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                                       description TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                                       budget REAL);
                CREATE TABLE authorizations (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL, action TEXT NOT NULL, decision TEXT NOT NULL,
                    created_at TEXT NOT NULL, decided_at TEXT);
                CREATE TABLE standing_grants (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL, category TEXT NOT NULL, max_uses INTEGER,
                    uses INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, revoked_at TEXT);
                INSERT INTO projects (name, created_at) VALUES ('Ancien', '2027-01-01');
                INSERT INTO authorizations (project_id, action, decision, created_at, decided_at)
                    VALUES (1, 'executer_commande', 'approuvee', '2027-01-01', '2027-01-01');
                INSERT INTO standing_grants (project_id, category, created_at)
                    VALUES (1, 'executer_commande', '2027-01-01');
            """)
            conn.commit()
            conn.close()
            store = ProjectStore(path)
            self.assertIsNotNone(store.backup_path)
            auth = store.list_authorizations(1)[0]
            self.assertEqual(auth.decision, AuthDecision.APPROUVEE)
            self.assertIsNone(auth.revoked_at)
            self.assertIsNone(store.list_grants(1)[0].expires_at)
            store.close()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="perm-")
        self.db = f"{self.tmp}/t.db"
        self.env = mock.patch.dict(os.environ, {
            "AI_COMMANDER_DB": self.db, "AI_COMMANDER_WORKSPACE": f"{self.tmp}/ws"})
        self.env.start()
        import ai_commander.interfaces.cli.main as cli
        self.cli = cli

    def tearDown(self):
        self.env.stop()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_auth_list_montre_les_etats_et_la_borne(self):
        self.run_cli("project-create", "P")
        self.run_cli("auth-request", "1", "executer_commande")
        self.run_cli("auth-decide", "1", "approve")
        code, out, _ = self.run_cli("auth-list", "1")
        self.assertEqual(code, 0)
        self.assertIn("executer_commande : active", out)
        self.assertIn("Valable jusqu'au", out) if "Valable" in out else self.assertIn("expire le", out)

    def test_auth_revoke_retire_l_autorisation(self):
        self.run_cli("project-create", "P")
        self.run_cli("auth-request", "1", "executer_commande")
        self.run_cli("auth-decide", "1", "approve")
        code, out, _ = self.run_cli("auth-revoke", "1")
        self.assertEqual(code, 0)
        self.assertIn("retiree", out)
        code, out, _ = self.run_cli("auth-list", "1")
        self.assertIn("revoquee", out)

    def test_grant_avec_duree_et_etat(self):
        self.run_cli("project-create", "P")
        self.run_cli("mode-set", "1", "autorise")
        code, out, _ = self.run_cli("grant", "1", "executer_commande", "--hours", "2")
        self.assertEqual(code, 0)
        self.assertIn("Valable jusqu'au", out)
        code, out, _ = self.run_cli("grants", "1")
        self.assertIn("[active]", out)


if __name__ == "__main__":
    unittest.main()
