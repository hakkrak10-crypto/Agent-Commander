import tempfile
import unittest

from ai_commander.core import multifile
from ai_commander.core.commander import Commander
from ai_commander.core.models import ValidationStatus
from ai_commander.execution.command_gateway import ACTION_RUN, CommandGateway
from ai_commander.execution.sandbox import Sandbox
from ai_commander.intelligence.evaluation import VerificationEngine
from ai_commander.memory.project_store import ProjectStore


class MultiFileEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore(":memory:")
        self.cmd = Commander(self.store)
        self.tmp = tempfile.TemporaryDirectory()
        self.verifier = VerificationEngine(self.cmd, CommandGateway(self.cmd, Sandbox(self.tmp.name, timeout=5)))
        self.p = self.cmd.create_project("P")
        self.store.add_producer("prod", "simulated", [], 0.0)
        a = self.cmd.request_authorization(self.p.id, ACTION_RUN)
        self.cmd.decide_authorization(a.id, True)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def evaluate(self, criteria, files):
        task = self.cmd.add_task(self.p.id, "T", criteria)
        mid = self.store.create_mission(self.p.id, task.id, 1, "b")
        self.store.add_deliverable(mid, 1, multifile.pack(files) if isinstance(files, dict) else files, True)
        return self.verifier.evaluate(mid)

    def test_file_criterion(self):
        files = {"main.py": "print(1)\n", "util.py": "x = 1\n"}
        self.assertEqual(self.evaluate("fichier: util.py", files).status, ValidationStatus.CONTROLES_REUSSIS)
        self.assertEqual(self.evaluate("fichier: absent.py", files).status, ValidationStatus.ECHEC)

    def test_python_syntax_checks_every_file(self):
        good = {"main.py": "print(1)\n", "util.py": "x = 1\n"}
        bad = {"main.py": "print(1)\n", "util.py": "def (:\n"}
        self.assertEqual(self.evaluate("python_valide", good).status, ValidationStatus.CONTROLES_REUSSIS)
        self.assertEqual(self.evaluate("python_valide", bad).status, ValidationStatus.ECHEC)

    def test_multifile_execution_with_imports(self):
        files = {"main.py": "import util\nprint(util.v())\n", "util.py": "def v():\n    return 42\n"}
        self.assertEqual(self.evaluate("executer_ok", files).status, ValidationStatus.CONTROLES_REUSSIS)

    def test_package_subfolders_are_supported(self):
        files = {"main.py": "from pkg import mod\nprint(mod.v())\n", "pkg/__init__.py": "", "pkg/mod.py": "def v():\n    return 1\n"}
        self.assertEqual(self.evaluate("executer_ok", files).status, ValidationStatus.CONTROLES_REUSSIS)

    def test_REGRESSION_incomplete_deliverable_is_not_masked_by_leftover_files(self):
        complete = {"main.py": "import helper\nprint(helper.hello())\n", "helper.py": "def hello():\n    return 'ok'\n"}
        incomplete = {"main.py": "import helper\nprint(helper.hello())\n"}           # helper.py absent
        self.assertEqual(self.evaluate("executer_ok", complete).status, ValidationStatus.CONTROLES_REUSSIS)
        ev = self.evaluate("executer_ok", incomplete)
        self.assertEqual(ev.status, ValidationStatus.ECHEC)
        self.assertIn("ModuleNotFoundError", ev.report["controles"][1]["observation"])

    def test_no_python_file_to_run_is_a_failure(self):
        self.assertEqual(self.evaluate("executer_ok", {"notes.txt": "hello\n"}).status, ValidationStatus.ECHEC)

    def test_unsafe_file_names_from_a_producer_are_refused(self):
        ev = self.evaluate("executer_ok", {"main.py": "print(1)\n", "../evil.py": "x=1\n"})
        self.assertEqual(ev.status, ValidationStatus.ECHEC)
        self.assertIn("refuse", ev.report["controles"][1]["observation"])


if __name__ == "__main__":
    unittest.main()
