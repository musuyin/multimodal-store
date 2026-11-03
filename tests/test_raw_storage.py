from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import download_artifacts  # noqa: E402
import migrate_downloads  # noqa: E402


class RawStorageTests(unittest.TestCase):
    def test_verified_existing_download_does_not_access_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = b"original"
            digest = hashlib.sha256(content).hexdigest()
            raw = root / "raw-data/downloaded"
            existing = raw / "SRC" / digest[:16] / "file.rar"
            existing.parent.mkdir(parents=True)
            existing.write_bytes(content)
            config = root / "targets.json"
            config.write_text(json.dumps([{"target_id": "A", "approved": True, "allow_download": True,
                "url": "https://example.com/file.rar", "filename": "file.rar", "source_id": "SRC",
                "expected_sha256": digest, "max_bytes": len(content)}]))
            with patch.object(download_artifacts, "ROOT", root), patch.object(download_artifacts, "TARGETS", config), \
                 patch.object(download_artifacts, "RECEIPTS", root / "receipts"), \
                 patch.object(sys, "argv", ["download", "--target", "A", "--allow-download", "--raw-root", str(raw)]), \
                 patch.object(download_artifacts, "urlopen") as network, patch("sys.stdout", new=io.StringIO()):
                self.assertEqual(download_artifacts.main(), 0)
                network.assert_not_called()
            receipt = json.loads(next((root / "receipts").glob("*.json")).read_text())
            self.assertTrue(receipt["reused_existing"])

    def test_raw_root_cannot_be_member_delivery(self):
        with patch.object(sys, "argv", ["download", "--target", "X", "--allow-download",
                                       "--raw-root", str(download_artifacts.ROOT / "datasets/new")]):
            with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
                download_artifacts.main()

    def test_migration_keeps_receipt_and_rejects_changed_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            legacy = Path(tmp) / "legacy"
            receipts = legacy / "data/receipts/downloads"
            receipts.mkdir(parents=True)
            source = legacy / "data/raw/downloaded/SRC/hash/file.rar"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"original")
            receipt = {"target_id": "A", "status": "accepted", "raw_path": source.relative_to(legacy).as_posix(),
                       "sha256": hashlib.sha256(b"original").hexdigest()}
            receipt_file = receipts / "A.json"
            receipt_file.write_text(json.dumps(receipt))
            before = receipt_file.read_bytes()
            with patch.object(migrate_downloads, "ROOT", root):
                result = migrate_downloads.migrate(legacy)
                self.assertEqual(result["count"], 1)
                self.assertFalse(source.exists())
                target = root / "raw-data/downloaded/SRC/hash/file.rar"
                self.assertEqual(target.read_bytes(), b"original")
                self.assertEqual(receipt_file.read_bytes(), before)
                self.assertEqual(migrate_downloads.migrate(legacy)["count"], 1)
                target.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "different destination"):
                    migrate_downloads.migrate(legacy)
