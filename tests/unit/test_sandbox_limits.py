"""Plafonds du bac a sable : lecture des reglages et mesure des limites.

Ces tests ne lancent pas bwrap : ils verifient la lecture des variables
d'environnement, la mesure du dossier surveille, le comptage de l'arbre de
processus et le refus d'executer sans isolation. Les tests d'evasion eux-memes
sont dans tests/safety/test_safety.py, avec bwrap.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ai_commander.config import settings
from ai_commander.core.errors import SandboxError
from ai_commander.execution.sandbox import (
    ExecResult,
    Sandbox,
    _UsageWatch,
    descendants,
    tree_usage,
)


class SandboxSettingsTest(unittest.TestCase):
    def _with(self, name: str, raw: str, read):
        previous = os.environ.get(name)
        os.environ[name] = raw
        try:
            return read()
        finally:
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous

    def test_process_limit(self):
        self.assertEqual(settings.sandbox_max_processes(), settings.DEFAULT_SANDBOX_MAX_PROCESSES)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MAX_PROCESSES", "12",
                                    settings.sandbox_max_processes), 12)
        for raw in ("", "0", "-3", "douze"):
            self.assertEqual(
                self._with("AI_COMMANDER_SANDBOX_MAX_PROCESSES", raw, settings.sandbox_max_processes),
                settings.DEFAULT_SANDBOX_MAX_PROCESSES,
                f"{raw!r} devrait retomber sur le defaut")

    def test_disk_limit(self):
        self.assertEqual(settings.sandbox_max_disk_mb(), settings.DEFAULT_SANDBOX_MAX_DISK_MB)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MAX_DISK_MB", "64",
                                    settings.sandbox_max_disk_mb), 64)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MAX_DISK_MB", "-1",
                                    settings.sandbox_max_disk_mb),
                         settings.DEFAULT_SANDBOX_MAX_DISK_MB)

    def test_file_limit(self):
        self.assertEqual(settings.sandbox_max_files(), settings.DEFAULT_SANDBOX_MAX_FILES)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MAX_FILES", "50",
                                    settings.sandbox_max_files), 50)

    def test_free_space_floor(self):
        self.assertEqual(settings.sandbox_min_free_mb(), settings.DEFAULT_SANDBOX_MIN_FREE_MB)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MIN_FREE_MB", "2048",
                                    settings.sandbox_min_free_mb), 2048)
        self.assertEqual(self._with("AI_COMMANDER_SANDBOX_MIN_FREE_MB", "0",
                                    settings.sandbox_min_free_mb),
                         settings.DEFAULT_SANDBOX_MIN_FREE_MB)


class UsageWatchTest(unittest.TestCase):
    """Le chien de garde nomme la limite atteinte, et rien d'autre."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _watch(self, **options):
        reglages = {"max_bytes": 10 ** 9, "max_files": 1000, "min_free_bytes": 0, "max_processes": 8}
        reglages.update(options)
        return _UsageWatch(self.root, **reglages)

    def test_tree_usage_counts_bytes_and_files(self):
        (self.root / "a.bin").write_bytes(b"x" * 100)
        (self.root / "sub").mkdir()
        (self.root / "sub" / "b.bin").write_bytes(b"y" * 50)
        used, files = tree_usage(self.root)
        self.assertEqual(files, 2)
        self.assertEqual(used, 150)

    def test_nothing_reached(self):
        self.assertIsNone(self._watch().measure())

    def test_disk_cap_is_named(self):
        (self.root / "a.bin").write_bytes(b"x" * 200)
        self.assertEqual(self._watch(max_bytes=100).measure(), "disque")

    def test_file_cap_is_named(self):
        for index in range(3):
            (self.root / f"f{index}.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self._watch(max_files=2).measure(), "fichiers")

    def test_free_space_floor_is_named(self):
        self.assertEqual(self._watch(min_free_bytes=10 ** 18).measure(), "espace_libre")

    def test_our_own_tree_is_counted(self):
        children = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
                    for _ in range(2)]
        for child in children:
            self.addCleanup(child.kill)
            self.addCleanup(child.wait)
        self.assertGreaterEqual(descendants(os.getpid()), 2)
        watch = self._watch(max_processes=3)
        watch.pid = os.getpid()
        self.assertEqual(watch.measure(), "processus")


class ExecResultTest(unittest.TestCase):
    def test_a_limit_is_not_a_success(self):
        result = ExecResult(argv=["python3", "x.py"], returncode=-9, stdout="", stderr="",
                            timed_out=False, duration=0.2, limit_reached="disque")
        self.assertFalse(result.ok)
        self.assertIn("disque", result.limit_text.lower())

    def test_no_limit_keeps_the_old_behaviour(self):
        result = ExecResult(argv=["python3", "x.py"], returncode=0, stdout="ok", stderr="",
                            timed_out=False, duration=0.1)
        self.assertTrue(result.ok)
        self.assertEqual(result.limit_text, "")


class IsolationRequiredTest(unittest.TestCase):
    def test_execution_is_refused_without_bwrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("ai_commander.execution.sandbox.shutil.which", return_value=None):
                sb = Sandbox(tmp)
            self.assertFalse(sb.isolated)
            sb.write_file("ok.py", "print('bonjour')\n")
            with self.assertRaises(SandboxError) as caught:
                sb.run(["python3", "ok.py"])
            self.assertIn("Isolation indisponible", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
