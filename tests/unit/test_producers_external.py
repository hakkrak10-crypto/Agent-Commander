import json
import os
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ai_commander.core import multifile
from ai_commander.core.errors import ProducerError
from ai_commander.integrations.llm import (
    AnthropicClient, FakeLLM, GeminiClient, LLMError, make_client,
)
from ai_commander.memory.project_store import ProjectStore
from ai_commander.producers.adapters import KiroProducer, LLMProducer, MuseProducer
from ai_commander.producers.contracts import MissionRequest
from ai_commander.producers.registry import ProducerRegistry


def fake_http(payload: dict):
    resp = mock.MagicMock()
    resp.__enter__.return_value.read.return_value = json.dumps(payload).encode()
    return resp


class GeminiTests(unittest.TestCase):
    def test_api_path_uses_real_token_counts_and_system_instruction(self):
        payload = {"candidates": [{"content": {"parts": [{"text": "bonjour"}]}}],
                   "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 7}}
        with mock.patch("ai_commander.integrations.llm.urllib.request.urlopen", return_value=fake_http(payload)) as m:
            r = GeminiClient(api_key="k", model="gemini-test").complete("SYS", "USER", 50)
        self.assertEqual((r.text, r.tokens_in, r.tokens_out, r.estimated), ("bonjour", 120, 7, False))
        sent = json.loads(m.call_args[0][0].data.decode())
        self.assertEqual(sent["systemInstruction"]["parts"][0]["text"], "SYS")
        self.assertEqual(m.call_args[0][0].headers["X-goog-api-key"], "k")

    def test_claude_model_name_is_replaced_by_a_gemini_default(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_MODEL": "claude-sonnet-5-5"}):
            self.assertTrue(GeminiClient(api_key="k").model.startswith("gemini"))

    def test_missing_key_and_no_helper_is_an_error(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}), \
                mock.patch.object(GeminiClient, "MUSE_HELPER", "/nonexistent/gemini.py"):
            with self.assertRaises(LLMError):
                GeminiClient()

    def test_helper_path_flags_tokens_as_estimated(self):
        with tempfile.TemporaryDirectory() as tmp:
            helper = Path(tmp) / "gemini.py"
            helper.write_text("print('reponse du helper')\n")
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}), \
                    mock.patch.object(GeminiClient, "MUSE_HELPER", str(helper)):
                r = GeminiClient().complete("SYS", "un deux trois", 50)
        self.assertEqual(r.text, "reponse du helper")
        self.assertTrue(r.estimated)
        self.assertEqual(r.tokens_in, 3)             # nombre de mots du message utilisateur : une ESTIMATION

    def test_http_error_becomes_llm_error(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 429, "x", {}, None)
        err.read = lambda: b"quota"
        with mock.patch("ai_commander.integrations.llm.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(LLMError):
                GeminiClient(api_key="k").complete("s", "u")

    def test_make_client_selects_provider(self):
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}):
            self.assertIsInstance(make_client(), GeminiClient)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "k"}):
            self.assertIsInstance(make_client(), AnthropicClient)
        with mock.patch.dict(os.environ, {"AI_COMMANDER_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": ""}):
            with self.assertRaises(LLMError):
                make_client()

    def test_llm_producer_reports_estimated_tokens(self):
        result = LLMProducer(FakeLLM(["livrable"])).send(MissionRequest(1, "brief", ""))
        self.assertTrue(result.tokens_estimated)
        self.assertEqual(result.content, "livrable")


class KiroTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def binary(self, body: str) -> str:
        path = self.root / "fake-kiro"
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return str(path)

    def producer(self, body: str, timeout: int = 10) -> KiroProducer:
        return KiroProducer(binary=self.binary(body), work_root=str(self.root / "work"), timeout=timeout)

    def test_multifile_result_is_packed(self):
        p = self.producer("printf 'import util\\nprint(util.v())\\n' > main.py\nprintf 'def v():\\n    return 1\\n' > util.py\n")
        r = p.send(MissionRequest(3, "brief", "criteres"))
        self.assertEqual(sorted(multifile.unpack(r.content)), ["main.py", "util.py"])
        self.assertTrue((self.root / "work" / "mission-3" / "MISSION.md").is_file())
        self.assertEqual(r.cost, 0.0)

    def test_single_file_result_stays_simple(self):
        r = self.producer("echo 'print(1)' > main.py\n").send(MissionRequest(4, "b", ""))
        self.assertEqual(r.content, "print(1)")
        self.assertFalse(multifile.is_multifile(r.content))

    def test_failures_become_producer_errors(self):
        with self.assertRaises(ProducerError):
            self.producer("echo oups >&2\nexit 3\n").send(MissionRequest(5, "b", ""))
        with self.assertRaises(ProducerError):
            self.producer("true\n").send(MissionRequest(6, "b", ""))             # aucun fichier produit
        with self.assertRaises(ProducerError):
            KiroProducer(binary="/nonexistent/kiro", work_root=str(self.root / "w")).send(MissionRequest(7, "b", ""))
        with self.assertRaises(ProducerError):
            self.producer("sleep 5\n", timeout=1).send(MissionRequest(8, "b", ""))

    def test_hidden_files_are_not_reported(self):
        r = self.producer("echo 'x=1' > main.py\necho secret > .hidden\n").send(MissionRequest(9, "b", ""))
        self.assertEqual(r.content, "x=1")


class MuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def deliver_later(self, mission_id: int, files: dict, delay: float = 0.3):
        def work():
            time.sleep(delay)
            folder = self.root / f"mission-{mission_id}"
            for name, body in files.items():
                (folder / name).write_text(body)
            (folder / "DONE").write_text("")
        threading.Thread(target=work, daemon=True).start()

    def test_waits_for_done_and_packs_multifile(self):
        self.deliver_later(7, {"main.py": "print(1)\n", "helper.py": "x=1\n"})
        p = MuseProducer(work_root=str(self.root), timeout=5, poll_interval=0.05)
        r = p.send(MissionRequest(7, "brief", "criteres"))
        self.assertEqual(sorted(multifile.unpack(r.content)), ["helper.py", "main.py"])
        self.assertTrue((self.root / "mission-7" / "MISSION.md").is_file())

    def test_timeout_is_reported_with_where_the_mission_waits(self):
        p = MuseProducer(work_root=str(self.root), timeout=0.3, poll_interval=0.05)
        with self.assertRaises(ProducerError) as ctx:
            p.send(MissionRequest(8, "b", ""))
        self.assertIn("MISSION.md", str(ctx.exception))

    def test_emergency_stop_interrupts_the_wait(self):
        p = MuseProducer(work_root=str(self.root), timeout=30, poll_interval=0.05)
        start = time.monotonic()
        with self.assertRaises(ProducerError) as ctx:
            p.send(MissionRequest(9, "b", "", should_stop=lambda: True))
        self.assertIn("Arret d'urgence", str(ctx.exception))
        self.assertLess(time.monotonic() - start, 3)

    def test_done_without_files_is_an_error(self):
        self.deliver_later(10, {})
        p = MuseProducer(work_root=str(self.root), timeout=5, poll_interval=0.05)
        with self.assertRaises(ProducerError):
            p.send(MissionRequest(10, "b", ""))


class RegistryKindsTests(unittest.TestCase):
    def test_all_kinds_build_the_right_adapter(self):
        store = ProjectStore(":memory:")
        reg = ProducerRegistry(store, llm_factory=lambda: FakeLLM(["x"]))
        for name, kind, cls in (("k", "kiro", KiroProducer), ("m", "muse", MuseProducer), ("l", "llm", LLMProducer)):
            reg.register(name, kind, [])
            self.assertIsInstance(reg.adapter_for(name), cls)
        store.close()


if __name__ == "__main__":
    unittest.main()
