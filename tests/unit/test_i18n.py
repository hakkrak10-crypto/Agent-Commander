"""Langue de l'interface : catalogue complet, resolution par la conversation, CLI qui suit."""
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from ai_commander import i18n
from ai_commander.core.commander import Commander
from ai_commander.core.models import TaskStatus
from ai_commander.memory.project_store import ProjectStore

SRC = Path(__file__).resolve().parents[2] / "src"


def chat_reply(language: str, text: str) -> str:
    return json.dumps({"langue": language, "reponse": text, "action": None, "resume": ""},
                      ensure_ascii=False)


class CatalogTests(unittest.TestCase):
    def test_les_trois_langues_sont_completes(self):
        self.assertEqual(i18n.missing_translations(), [])

    def test_memes_champs_dans_chaque_langue(self):
        for key, entry in i18n.CATALOG.items():
            reference = i18n.placeholders(entry["fr"])
            for language in i18n.LANGUAGES:
                with self.subTest(key=key, langue=language):
                    self.assertEqual(i18n.placeholders(entry[language]), reference)

    def test_toutes_les_cles_utilisees_existent(self):
        used = set()
        for path in SRC.rglob("*.py"):
            used |= set(re.findall(r'i18n\.t\("([a-z0-9_]+)"', path.read_text(encoding="utf-8")))
        self.assertTrue(used)
        self.assertEqual(sorted(used - set(i18n.CATALOG)), [])

    def test_repli_quand_la_langue_n_est_pas_traduite(self):
        try:
            self.assertEqual(i18n.set_language("zgh"), "fr")
            self.assertEqual(i18n.set_language("ary"), "ar")   # darija -> arabe
            self.assertEqual(i18n.set_language("en-GB"), "en")
            self.assertEqual(i18n.set_language(None), "fr")
        finally:
            i18n.set_language("fr")


class ResolveLanguageTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.p = self.cmd.create_project("P")

    def tearDown(self):
        self.store.close()
        i18n.set_language("fr")

    def test_francais_par_defaut(self):
        self.assertEqual(i18n.resolve_language(self.store, project_id=self.p.id), "fr")

    def test_langue_de_la_conversation_du_projet(self):
        session = self.store.create_chat_session(self.p.id, "ar")
        self.assertEqual(i18n.resolve_language(self.store, project_id=self.p.id), "ar")
        self.assertEqual(i18n.resolve_language(self.store, session_id=session), "ar")

    def test_la_derniere_conversation_gagne(self):
        self.store.create_chat_session(self.p.id, "ar")
        self.store.create_chat_session(self.p.id, "en")
        self.assertEqual(i18n.resolve_language(self.store, project_id=self.p.id), "en")

    def test_langue_non_traduite_retombe_sur_le_francais(self):
        self.store.create_chat_session(self.p.id, "zgh")
        self.assertEqual(i18n.resolve_language(self.store, project_id=self.p.id), "fr")


class CliLanguageTests(unittest.TestCase):
    """La CLI suit la langue de la conversation en cours, francais par defaut."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="i18n-")
        self.env = mock.patch.dict(os.environ, {
            "AI_COMMANDER_DB": f"{self.tmp}/t.db",
            "AI_COMMANDER_WORKSPACE": f"{self.tmp}/ws",
            "AI_COMMANDER_PRICE_IN": "0",
            "AI_COMMANDER_PRICE_OUT": "0",
        })
        self.env.start()
        import ai_commander.interfaces.cli.main as cli
        import ai_commander.integrations.llm as llm_module
        from ai_commander.integrations.llm import FakeLLM
        self.cli, self.llm_module = cli, llm_module
        self.responses: list[str] = []
        factory = lambda: FakeLLM([self.responses.pop(0)])  # noqa: E731
        self._saved = (cli.make_client, llm_module.make_client)
        cli.make_client = factory
        llm_module.make_client = factory
        i18n.set_language("fr")

    def tearDown(self):
        self.cli.make_client, self.llm_module.make_client = self._saved
        self.env.stop()
        i18n.set_language("fr")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_la_cli_suit_la_langue_de_la_conversation(self):
        self.run_cli("project-create", "App")
        self.run_cli("task-add", "1", "Rediger", "-c", "contient: a")

        self.responses.append(chat_reply("ar", "حسنا."))
        self.run_cli("chat", "1", "أريد إنشاء مهمة")
        code, out, _ = self.run_cli("show", "1")
        self.assertEqual(code, 0)
        self.assertIn("المشروع #1", out)
        self.assertIn("المهام:", out)

        self.responses.append(chat_reply("en", "Sure."))
        self.run_cli("chat", "1", "create a mission")
        code, out, _ = self.run_cli("show", "1")
        self.assertIn("Project #1", out)
        self.assertIn("Tasks:", out)

        code, out, _ = self.run_cli("bilan", "1")
        self.assertIn("=== Report:", out)

    def test_les_erreurs_suivent_la_langue(self):
        self.run_cli("project-create", "App")
        self.responses.append(chat_reply("ar", "حسنا."))
        self.run_cli("chat", "1", "مرحبا")
        code, _, err = self.run_cli("chat", "1", "   ")
        self.assertEqual(code, 1)
        self.assertIn("خطأ:", err)
        self.assertIn("رسالة فارغة", err)

    def test_francais_par_defaut_sans_conversation(self):
        self.run_cli("project-create", "App")
        code, out, _ = self.run_cli("show", "1")
        self.assertIn("=== Projet #1", out)
        self.assertIn("Taches :", out)


if __name__ == "__main__":
    unittest.main()
