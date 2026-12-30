"""Portable setup using synthetic SQLite schema only."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import setup_labwitness as setup


class PortableSetup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "中文目录 project's copy"
        agent = self.root/"agent"/setup.ROLE/"agent.md"
        agent.parent.mkdir(parents=True)
        agent.write_bytes((setup.ROOT/"agent"/setup.ROLE/"agent.md").read_bytes())
        self.data = self.base/"client"/"v2"
        (self.data/"sessions").mkdir(parents=True)
        (self.data/"sqlite").mkdir()
        self.database = self.data/"sqlite"/"runtime-state.sqlite"
        db = sqlite3.connect(self.database)
        try:
            for name, columns in setup.SCHEMA.items():
                db.execute("create table "+name+"("+",".join(columns.split())+")")
            db.commit()
        finally:
            db.close()

    def test_paths_and_workspace(self):
        original = self.database.read_bytes()
        selected = setup.select_data(candidates=[self.data])
        setup.render(self.root, selected)
        setup.render(self.root, selected)
        self.assertEqual(setup.configured(self.root), self.data)
        text = (self.root/".local"/setup.ROLE/"agent.md").read_text("utf8")
        self.assertIn(str(self.root).replace("'", "''"), text)
        self.assertNotIn("{{WORKSPACE}}", text)
        self.assertEqual(original, self.database.read_bytes())
        self.assertEqual(list((self.data/"sessions").iterdir()), [])

    def test_wrong_root_and_ambiguity(self):
        other = self.base/"unrelated"
        (other/"sqlite").mkdir(parents=True)
        (other/"sqlite"/self.database.name).touch()
        for candidates in ([], [self.data, other]):
            with self.assertRaises(ValueError):
                setup.select_data(candidates=candidates)
        self.assertEqual(setup.select_data(self.data), self.data)
        with self.assertRaises(ValueError):
            setup.select_data(other)
        with self.assertRaises(ValueError):
            setup.select_data("relative")

    def test_missing_schema(self):
        (self.data/"sqlite"/self.database.name).write_bytes(b"")
        with self.assertRaises(ValueError):
            setup.select_data(self.data)

    def test_existing_binding(self):
        setup.render(self.root, self.data)
        with self.assertRaises(ValueError):
            setup.render(self.root, self.base/"another-client")
        new = self.base/"moved"
        self.root.rename(new)
        with self.assertRaises(ValueError):
            setup.configured(new)
