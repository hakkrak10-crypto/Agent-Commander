import unittest
from datetime import datetime, timedelta, timezone

from ai_commander.core.errors import MemoryRefused
from ai_commander.memory.memory_service import LIMITS, MemoryService
from ai_commander.memory.project_store import ProjectStore


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.clock = Clock()
        self.mem = MemoryService(self.store, clock=self.clock)
        self.p = self.store.create_project("P")
        self.q = self.store.create_project("Q")

    def tearDown(self):
        self.store.close()

    def test_all_scopes_keep_provenance_and_reliability(self):
        for scope in ("session", "projet", "preferences", "strategique", "documentaire", "contexte"):
            item, created = self.mem.remember(scope, f"element {scope}", self.p, source="test", reliability="verifie")
            self.assertTrue(created)
            self.assertEqual((item.source, item.reliability, item.scope), ("test", "verifie", scope))

    def test_unknown_scope_and_bad_reliability_rejected(self):
        with self.assertRaises(ValueError):
            self.mem.remember("inconnu", "x")
        with self.assertRaises(ValueError):
            self.mem.remember("projet", "x", reliability="obsolete")

    def test_secrets_are_refused_and_never_echoed(self):
        for text in ("ANTHROPIC_API_KEY=sk-ant-abcdefghijklmnopqrstuv", "mon mot de passe : hunter2secret",
                     "token=abcdef123456", "AIzaSyA1234567890abcdefghijklmnop", "ghp_" + "a" * 30):
            with self.assertRaises(MemoryRefused) as ctx:
                self.mem.remember("projet", text, self.p)
            self.assertNotIn("hunter2secret", str(ctx.exception))
        self.assertEqual(self.mem.list_items(), [])

    def test_too_long_and_empty_refused(self):
        with self.assertRaises(MemoryRefused):
            self.mem.remember("documentaire", "x" * 5000)
        with self.assertRaises(MemoryRefused):
            self.mem.remember("projet", "   ")

    def test_duplicates_are_not_created_twice(self):
        a, c1 = self.mem.remember("projet", "Le client veut du noir et blanc", self.p)
        b, c2 = self.mem.remember("projet", "  le CLIENT veut du noir  et blanc ", self.p)
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(a.id, b.id)
        self.assertEqual(len(self.mem.list_items(project_id=self.p)), 1)

    def test_duplicate_can_upgrade_reliability(self):
        a, _ = self.mem.remember("projet", "fait X", self.p)
        b, _ = self.mem.remember("projet", "fait X", self.p, reliability="verifie")
        self.assertEqual(b.reliability, "verifie")

    def test_expiry_session_and_context_are_deleted(self):
        s, _ = self.mem.remember("session", "note de session", self.p)
        c, _ = self.mem.remember("contexte", "Signal contextuel possible : urgence (confiance 0.7)", self.p)
        self.clock.advance(hours=5)
        self.assertEqual([i.scope for i in self.mem.list_items(project_id=self.p)], ["session"])
        self.clock.advance(hours=25)
        self.assertEqual(self.mem.purge_expired()["supprimes"], 2)   # contexte (4 h) + session (24 h)
        self.assertIsNone(self.store.get_memory_item(s.id))
        self.assertIsNone(self.store.get_memory_item(c.id))

    def test_context_is_never_durable_and_capped_at_24h(self):
        with self.assertRaises(MemoryRefused):
            self.mem.remember("contexte", "etat", self.p, durable=True)
        item, _ = self.mem.remember("contexte", "etat bis", self.p, ttl_hours=999)
        self.assertLessEqual(datetime.fromisoformat(item.expires_at) - self.clock.now, timedelta(hours=24))

    def test_preferences_are_not_permanent_unless_explicit(self):
        temp, _ = self.mem.remember("preferences", "reponses courtes aujourd'hui")
        stable, _ = self.mem.remember("preferences", "toujours en francais", durable=True)
        self.assertIsNotNone(temp.expires_at)
        self.assertIsNone(stable.expires_at)

    def test_other_expired_items_are_archived_not_lost(self):
        item, _ = self.mem.remember("projet", "decision temporaire", self.p, ttl_hours=1)
        self.clock.advance(hours=2)
        self.assertEqual(self.mem.purge_expired()["archives"], 1)
        self.assertTrue(self.store.get_memory_item(item.id).archived)
        self.assertEqual(self.mem.list_items(project_id=self.p), [])
        self.assertEqual(len(self.mem.list_items(project_id=self.p, include_inactive=True)), 1)

    def test_newer_information_supersedes_older_with_trace(self):
        old, _ = self.mem.remember("projet", "budget : 100", self.p, topic="budget")
        new, _ = self.mem.remember("projet", "budget : 150", self.p, topic="budget")
        self.assertEqual(self.store.get_memory_item(old.id).reliability, "obsolete")
        self.assertEqual(new.supersedes, old.id)
        self.assertEqual([i.id for i in self.mem.list_items(project_id=self.p)], [new.id])

    def test_hypothesis_does_not_replace_verified_fact_but_conflict_is_flagged(self):
        fact, _ = self.mem.remember("projet", "echeance : 20 janvier", self.p, topic="echeance", reliability="verifie")
        self.mem.remember("projet", "echeance : 5 fevrier", self.p, topic="echeance", reliability="hypothese")
        self.assertEqual(self.store.get_memory_item(fact.id).reliability, "verifie")
        groups = self.mem.conflicts(self.p)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)

    def test_recall_uses_context_not_only_keywords(self):
        a, _ = self.mem.remember("projet", "Le client prefere un design epure", self.p, reliability="verifie")
        b, _ = self.mem.remember("projet", "Budget serre pour le client", self.q)
        found = [i.id for i, _ in self.mem.recall("ecran", self.p)]   # aucun mot commun : le projet suffit
        self.assertIn(a.id, found)
        self.assertNotIn(b.id, found)                               # autre projet, aucun lien
        by_words = [i.id for i, _ in self.mem.recall("budget client", self.q)]
        self.assertIn(b.id, by_words)

    def test_explicit_search_requires_a_shared_word(self):
        a, _ = self.mem.remember("projet", "Le client veut un ecran noir et blanc", self.p, reliability="verifie")
        b, _ = self.mem.remember("projet", "Budget serre", self.p, reliability="verifie")
        contextual = [i.id for i, _ in self.mem.recall("ecran noir", self.p)]
        strict = [i.id for i, _ in self.mem.recall("ecran noir", self.p, require_match=True)]
        self.assertEqual(contextual[0], a.id)
        self.assertIn(b.id, contextual)            # le contexte du projet suffit (usage du planificateur)
        self.assertEqual(strict, [a.id])           # recherche explicite : mots communs obligatoires

    def test_recall_ignores_obsolete_and_context_by_default(self):
        old, _ = self.mem.remember("projet", "ancienne regle", self.p, topic="regle")
        self.mem.remember("projet", "nouvelle regle", self.p, topic="regle")
        self.mem.remember("contexte", "Signal contextuel possible : urgence (confiance 0.7)", self.p)
        ids = [i.id for i, _ in self.mem.recall("regle urgence", self.p)]
        self.assertNotIn(old.id, ids)
        self.assertTrue(all(i.scope != "contexte" for i, _ in self.mem.recall("urgence", self.p)))

    def test_user_can_consult_correct_obsolete_and_delete(self):
        item, _ = self.mem.remember("projet", "fait faux", self.p)
        self.assertEqual(self.mem.get(item.id).content, "fait faux")
        fixed = self.mem.correct(item.id, "fait corrige", reliability="verifie")
        self.assertEqual((fixed.content, fixed.reliability), ("fait corrige", "verifie"))
        self.mem.mark_obsolete(item.id)
        self.assertEqual(self.mem.list_items(project_id=self.p), [])
        self.mem.delete(item.id)
        with self.assertRaises(ValueError):
            self.mem.get(item.id)

    def test_deletion_log_does_not_keep_content(self):
        item, _ = self.mem.remember("projet", "information a oublier", self.p)
        self.mem.delete(item.id)
        details = " ".join(e["detail"] for e in self.store.list_events(self.p))
        self.assertNotIn("information a oublier", details)

    def test_limits_delete_session_and_archive_others(self):
        for i in range(LIMITS["session"] + 5):
            self.clock.advance(seconds=1)
            self.mem.remember("session", f"note {i}", self.p)
        self.assertEqual(len(self.mem.list_items("session", self.p)), LIMITS["session"])
        keep, _ = self.mem.remember("documentaire", "doc verifie 0", reliability="verifie")
        for i in range(1, LIMITS["documentaire"] + 3):
            self.clock.advance(seconds=1)
            self.mem.remember("documentaire", f"doc {i}")
        active = self.mem.list_items("documentaire")
        self.assertEqual(len(active), LIMITS["documentaire"])
        self.assertIn(keep.id, [i.id for i in active])        # le verifie est garde en priorite
        self.assertGreater(len(self.mem.list_items("documentaire", include_inactive=True)), len(active))


if __name__ == "__main__":
    unittest.main()
