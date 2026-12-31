import unittest
from datetime import datetime, timezone

from ai_commander.intelligence.context_engine import ContextEngine, render_reading
from ai_commander.memory.memory_service import MemoryService
from ai_commander.memory.project_store import ProjectStore


class ContextEngineTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.mem = MemoryService(self.store)
        self.engine = ContextEngine(self.mem)
        self.p = self.store.create_project("P")

    def tearDown(self):
        self.store.close()

    def labels(self, text):
        return [s.label for s in self.engine.analyze(text, persist=False).signals]

    def test_explicit_markers_are_detected_with_confidence(self):
        r = self.engine.analyze("Ça m'énerve, c'est urgent", persist=False)
        found = {s.label: s.confidence for s in r.signals}
        self.assertIn("irritation", found)
        self.assertIn("urgence", found)
        self.assertTrue(all(0.5 <= c <= 0.9 for c in found.values()))
        self.assertIn("pas des certitudes", r.explanation)

    def test_form_is_not_emotion(self):
        for text in ("FAIS CA", "ok", "tu peu fer sa", "Corrige ca.", "NON"):
            self.assertEqual(self.labels(text), [], text)

    def test_politeness_and_technical_criticism_are_neutral(self):
        for text in ("Merci beaucoup, bonne journee", "Il y a une erreur dans le test", "le test echoue, corrige le bug"):
            self.assertEqual(self.labels(text), [], text)

    def test_negation_is_not_interpreted_and_flagged_ambiguous(self):
        for text in ("ce n'est pas urgent", "je ne suis pas content"):
            r = self.engine.analyze(text, persist=False)
            self.assertEqual(r.signals, [], text)
            self.assertTrue(r.ambiguous, text)

    def test_contradictory_signals_give_no_conclusion(self):
        r = self.engine.analyze("Parfait mais ca m'enerve", persist=False)
        self.assertEqual(r.signals, [])
        self.assertTrue(r.ambiguous)
        self.assertEqual(r.hints.tone, "neutre et clair")

    def test_weak_single_indirect_hint_still_flags_low_confidence(self):
        r = self.engine.analyze("peut-etre", persist=False)       # un indice indirect seul : 0.54 -> signale mais faible
        self.assertTrue(all(s.confidence < 0.6 for s in r.signals))

    def test_adaptation_only_touches_tone_and_detail(self):
        r = self.engine.analyze("c'est urgent, au plus vite, j'en ai marre", persist=False)
        h = r.hints
        self.assertTrue(h.actions_first)
        self.assertTrue(h.check_before_repeating)
        self.assertIn("inchanges", h.note)
        fields = set(vars(h))
        self.assertFalse(any(word in f for f in fields for word in ("permission", "autoris", "mode", "securite")))

    def test_hesitation_explains_options_without_deciding(self):
        r = self.engine.analyze("j'hesite, je ne sais pas quoi choisir", persist=False)
        self.assertTrue(r.hints.explain_options_without_deciding)
        self.assertIn("decision reste a l'utilisateur", render_reading(r))

    def test_persisted_state_is_temporary_minimal_and_without_quotes(self):
        self.engine.analyze("Ça m'énerve vraiment cette erreur de mon projet secret", self.p)
        items = self.mem.list_items("contexte", self.p)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertIsNotNone(item.expires_at)
        self.assertNotIn("secret", item.content)
        self.assertNotIn("erreur", item.content)
        self.assertTrue(item.content.startswith("Signal contextuel possible"))
        self.assertEqual(item.reliability, "hypothese")

    def test_no_permanent_label_is_ever_written(self):
        for text in ("ca m'enerve", "j'en ai marre", "je suis fatigue", "urgent"):
            self.engine.analyze(text, self.p)
        for item in self.mem.list_items("contexte", self.p):
            self.assertNotRegex(item.content.lower(), r"\b(est|toujours|colerique|fragile|instable)\b")

    def test_user_can_correct_or_delete_an_indication(self):
        self.engine.analyze("c'est urgent", self.p)
        item = self.mem.list_items("contexte", self.p)[0]
        self.engine.correct(item.id, "hesitation")
        self.assertIn("corrigee par l'utilisateur", self.mem.get(item.id).content)
        self.engine.correct(item.id, "neutre")
        self.assertEqual(self.mem.list_items("contexte", self.p), [])
        with self.assertRaises(ValueError):
            self.engine.correct(item.id, "n'importe")

    def test_no_save_option_persists_nothing(self):
        self.engine.analyze("ca m'enerve", self.p, persist=False)
        self.assertEqual(self.mem.list_items("contexte"), [])


if __name__ == "__main__":
    unittest.main()
