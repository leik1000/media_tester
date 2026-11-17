import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import migrate_to_r2 as migration


class MigrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = self.root / "config.db"
        self.manifest_path = self.root / "manifest.json"
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE media_tasks (id TEXT PRIMARY KEY, local_url TEXT, thumbnail_url TEXT, "
                     "remote_url TEXT, raw TEXT, request_payload TEXT, logs TEXT)")
        conn.execute("CREATE TABLE configs (name TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO media_tasks VALUES (?,?,?,?,?,?,?)", (
            "task", "/downloads/image.png", "/downloads/thumbs/image.jpg", "https://upstream.test/image.png",
            json.dumps({"data": [{"b64_json": "A" * 10000}]}),
            json.dumps({"image_urls": ["http://old.test/downloads/image.png"]}), "[]"))
        conn.execute("INSERT INTO configs VALUES (?,?)", ("default", json.dumps({
            "config": {"publicMediaBaseUrl": "http://old.test"},
            "referenceImages": {"image": [{"url": "/downloads/image.png",
                                          "thumbnailUrl": "/downloads/thumbs/image.jpg"}]},
        })))
        conn.commit()
        conn.close()
        patcher = patch.object(migration.r2, "settings", return_value={
            "prefix": "media-tester", "public_base_url": "https://media.example.com",
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.entries = {name: {"object_key": f"media-tester/legacy/{name}",
                              "url": f"https://media.example.com/media-tester/legacy/{name}",
                              "sha256": "digest", "size": 42}
                        for name in ("image.png", "thumbs/image.jpg")}

    def test_database_rewrite_keeps_history_and_uses_r2_references_on_rerun(self):
        manifest = {"files": self.entries}
        migration.update_database(self.db, manifest, self.manifest_path)
        migration.update_database(self.db, manifest, self.manifest_path)
        result = migration.verify_database(self.db)
        self.assertEqual(result["legacy_urls"], 0)
        self.assertEqual(result["legacy_config_references"], 0)
        conn = sqlite3.connect(self.db)
        row = conn.execute("SELECT local_url,object_key,raw,request_payload,remote_url FROM media_tasks").fetchone()
        config = json.loads(conn.execute("SELECT value FROM configs").fetchone()[0])
        conn.close()
        self.assertEqual(row[0], self.entries["image.png"]["url"])
        self.assertEqual(row[1], self.entries["image.png"]["object_key"])
        self.assertLess(len(row[2]), 200)
        self.assertIn("https://media.example.com", row[3])
        self.assertEqual(row[4], "https://upstream.test/image.png")
        self.assertEqual(config["referenceImages"]["image"][0]["url"], row[0])
        backup = sqlite3.connect(manifest["database_backup"])
        self.assertEqual(backup.execute("SELECT local_url FROM media_tasks").fetchone()[0], "/downloads/image.png")
        backup.close()

    def test_missing_asset_prevents_database_changes(self):
        with self.assertRaises(RuntimeError):
            migration.update_database(self.db, {"files": {}}, self.manifest_path)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT local_url FROM media_tasks").fetchone()[0], "/downloads/image.png")
        conn.close()

    def test_resume_rejects_changed_remote_object(self):
        source = self.root / "image.png"
        source.write_bytes(b"original")
        previous = {**self.entries["image.png"], "size": source.stat().st_size,
                    "mtime_ns": source.stat().st_mtime_ns, "public_verified": True}
        with patch.object(migration.r2, "head", return_value={"ContentLength": 1}):
            with self.assertRaises(RuntimeError):
                migration.migrate_file(source, self.root, previous, True)


if __name__ == "__main__":
    unittest.main()
