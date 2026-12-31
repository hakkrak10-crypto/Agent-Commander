import unittest

from ai_commander.core import multifile


class MultifileTests(unittest.TestCase):
    def test_pack_unpack_roundtrip(self):
        files = {"main.py": "print('ok')\n", "pkg/util.py": "x = 1\n"}
        self.assertEqual(multifile.unpack(multifile.pack(files)), files)

    def test_simple_deliverable_is_not_multifile(self):
        self.assertFalse(multifile.is_multifile("print('ok')"))
        self.assertEqual(multifile.unpack("print('ok')"), {})


if __name__ == "__main__":
    unittest.main()
