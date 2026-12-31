import glob
import os
import sqlite3
import tempfile
import unittest

from ai_commander.memory.project_store import ProjectStore


class MigrationTests(unittest.TestCase):
    def make_old_db(self, path):
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                                   description TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
            CREATE TABLE usage_log (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL,
                                    producer_id INTEGER, mission_id INTEGER, cost REAL NOT NULL DEFAULT 0,
                                    estimated INTEGER NOT NULL DEFAULT 0, tokens_in INTEGER NOT NULL DEFAULT 0,
                                    tokens_out INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
            INSERT INTO projects (name, description, created_at) VALUES ('Ancien projet', 'avant v0.5', '2026-12-01');
            INSERT INTO usage_log (project_id, cost, created_at) VALUES (1, 0.25, '2026-12-01');
        """)
        conn.commit()
        conn.close()

    def test_old_database_is_backed_up_then_migrated_without_data_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "old.db")
            self.make_old_db(path)
            store = ProjectStore(path)
            self.assertIsNotNone(store.backup_path)
            self.assertTrue(os.path.isfile(store.backup_path))
            project = store.get_project(1)
            self.assertEqual((project.name, project.budget), ("Ancien projet", None))
            self.assertEqual(store.total_spent(1), 0.25)
            store.add_memory_item("projet", 1, "note", None, "x", "t", "verifie", None, None)
            self.assertEqual(len(store.list_memory_items()), 1)
            store.add_usage(1, None, None, 0.1, False, tokens_estimated=True)
            store.close()
            # la sauvegarde conserve l'ancien etat (sans les nouvelles tables)
            old = sqlite3.connect(glob.glob(path + ".bak-*")[0])
            tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertNotIn("memory_items", tables)
            self.assertEqual(old.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 1)
            old.close()

    def test_no_backup_for_new_or_already_migrated_databases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "new.db")
            first = ProjectStore(path)
            self.assertIsNone(first.backup_path)
            first.create_project("P")
            first.close()
            second = ProjectStore(path)
            self.assertIsNone(second.backup_path)
            second.close()
            self.assertEqual(glob.glob(path + ".bak-*"), [])


if __name__ == "__main__":
    unittest.main()
