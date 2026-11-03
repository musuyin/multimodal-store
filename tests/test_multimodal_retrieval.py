from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from multimodal.api import create_app  # noqa: E402
from multimodal.contract import load_bundle, read_jsonl, resolve_uri, write_jsonl  # noqa: E402
from multimodal.rf import encode  # noqa: E402
from multimodal.store import Retrieval, import_bundle  # noqa: E402
from run_rf_pipeline import export_rf, make_demo, run  # noqa: E402


class MultimodalRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = self.root / "raw"
        make_demo(self.raw)
        # Independent numerical fixture: produce the member-shaped results without invoking DJ.
        cleaned = []
        for path in sorted(self.raw.glob("*.csv")):
            numbers = []
            for token in path.read_text("utf-8").split(","):
                try:
                    numbers.append(float(token))
                except ValueError:
                    numbers.append(float("nan"))
            array = np.asarray(numbers, dtype="<f8")
            bad = not np.isfinite(array).all()
            windows = [{"start": i, "length": 32, "finite_count": int(np.isfinite(array[i:i+32]).sum()),
                        "values_sha256_float64_le": hashlib.sha256(array[i:i+32].tobytes()).hexdigest()}
                       for i in (0, 32)]
            cleaned.append({"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            "size_bytes": path.stat().st_size, "bui": path.name[:5], "band": path.name[5],
                            "segment_id": 0, "result_json": json.dumps({"windows": windows,
                            "quality_tags": ["INVALID_VALUES", "NONFINITE_VALUES"] if bad else []})})
        self.bundle = self.root / "bundle"
        export_rf(cleaned, self.bundle, "unknown", True)
        self.home = self.root / "db"

    def test_real_vector_search_then_graph_pair_expansion_and_limits(self):
        receipt = import_bundle(self.bundle, self.home, self.raw)
        self.assertEqual((receipt["vectors"], receipt["edges"]), (11, 18))
        self.assertEqual(len(receipt["skipped_vectors"]), 1)
        self.assertTrue(import_bundle(self.bundle, self.home, self.raw)["reused"])
        query = [float(v) for v in (self.raw / "90000L_0.csv").read_text().split(",")][:32]
        result = Retrieval(self.home).search_rf(query, top_k=1, depth=4)
        self.assertAlmostEqual(result["hits"][0]["_distance"], 0, places=5)
        assets = [n["record"] for n in result["nodes"] if n["kind"] == "asset"]
        self.assertEqual({a["band"] for a in assets}, {"L", "H"})
        self.assertEqual({a["bui"] for a in assets}, {"90000"})
        self.assertEqual(len(result["batch"]), 6)
        self.assertEqual({a["license_status"] for a in assets}, {"unknown"})
        seed = result["hits"][0]["chunk_id"]
        retrieval = Retrieval(self.home)
        self.assertEqual(len(retrieval.expand([seed], depth=0)["nodes"]), 1)
        self.assertTrue(retrieval.expand([seed], depth=4, max_nodes=2)["truncated"])
        self.assertEqual(len(retrieval.expand([seed], depth=4, edge_types=[])["nodes"]), 1)
        only_source = retrieval.expand([seed], depth=6, edge_types=["derived_from"])
        self.assertFalse(any(n["kind"] == "association" for n in only_source["nodes"]))

    def test_bad_payload_or_orphan_never_replaces_published_generation(self):
        import_bundle(self.bundle, self.home, self.raw)
        pointer = (self.home / "CURRENT.json").read_bytes()
        source = self.raw / "90000L_0.csv"
        original = source.read_bytes()
        source.write_text("1,2,3,4", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source hash mismatch"):
            import_bundle(self.bundle, self.home, self.raw)
        self.assertEqual((self.home / "CURRENT.json").read_bytes(), pointer)
        source.write_bytes(original)
        chunks = read_jsonl(self.bundle / "chunks.jsonl")
        chunks[0]["asset_id"] = "asset:missing"
        write_jsonl(self.bundle / "chunks.jsonl", chunks)
        with self.assertRaisesRegex(ValueError, "parent asset"):
            import_bundle(self.bundle, self.home, self.raw)
        self.assertEqual((self.home / "CURRENT.json").read_bytes(), pointer)

    def test_failure_between_graph_and_vectors_keeps_previous_snapshot(self):
        import_bundle(self.bundle, self.home, self.raw)
        pointer = (self.home / "CURRENT.json").read_bytes()
        assets = read_jsonl(self.bundle / "assets.jsonl")
        assets[0]["review_note"] = "new revision"
        write_jsonl(self.bundle / "assets.jsonl", assets)
        with patch("multimodal.store.lancedb.connect", side_effect=RuntimeError("injected failure")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                import_bundle(self.bundle, self.home, self.raw)
        self.assertEqual((self.home / "CURRENT.json").read_bytes(), pointer)
        self.assertFalse((self.home / "import.lock").exists())

    def test_rejects_payload_window_tampering_and_unsafe_uri(self):
        chunks = read_jsonl(self.bundle / "chunks.jsonl")
        chunks[0]["values_sha256_float64_le"] = "0" * 64
        write_jsonl(self.bundle / "chunks.jsonl", chunks)
        with self.assertRaisesRegex(ValueError, "window payload hash"):
            import_bundle(self.bundle, self.home, self.raw)
        self.assertFalse(self.home.exists())
        for uri in ["workspace:/../outside", "workspace:/C:/file", "file:///private", "workspace:/a\\b"]:
            with self.assertRaises(ValueError):
                resolve_uri(uri, self.raw)

    def test_mmaud_metadata_keeps_nearest_match_uncertainty(self):
        base = {"schema_version": "1.0", "dataset_id": "MMAUD", "source_sha256": "a" * 64,
                "source_id": "SRC-MMAUD-1896B2B368", "license_status": "unknown", "quality_flags": [],
                "transform_version": "synthetic-test", "sequence_id": "sequence-test"}
        assets = [{**base, "asset_id": "asset:" + mod, "modality": mod, "source_uri": "workspace:/" + mod}
                  for mod in ["camera", "radar"]]
        association = {"schema_version": "1.0", "dataset_id": "MMAUD", "association_id": "assoc:nearest",
                       "quality_flags": ["SYNC_UNCONFIRMED"], "transform_version": "synthetic-test",
                       "association_method": "nearest_timestamp_no_threshold", "synchronization": "NOT_CONFIRMED",
                       "members": [{"asset_id": a["asset_id"], "modality": a["modality"], "delta_seconds": 0.15}
                                   for a in assets]}
        for kind, rows in {"assets": assets, "chunks": [], "associations": [association], "anomalies": []}.items():
            write_jsonl(self.bundle / f"{kind}.jsonl", rows)
        receipt = import_bundle(self.bundle, self.home)
        self.assertFalse(receipt["raw_payloads_verified"])
        self.assertEqual(receipt["vectors"], 0)
        result = Retrieval(self.home).expand(["asset:camera"], depth=2)
        assoc = next(n for n in result["nodes"] if n["kind"] == "association")["record"]
        self.assertEqual(assoc["synchronization"], "NOT_CONFIRMED")
        self.assertEqual(assoc["members"][1]["delta_seconds"], 0.15)

    def test_api_search_and_bad_parameters(self):
        import_bundle(self.bundle, self.home, self.raw)
        with TestClient(create_app(self.home)) as client:
            query = [float(v) for v in (self.raw / "90000L_0.csv").read_text().split(",")][:32]
            response = client.post("/search/rf", json={"samples": query, "top_k": 1, "depth": 4})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["batch"]), 6)
            self.assertEqual(client.post("/expand", json={"seeds": ["missing"]}).status_code, 422)
            self.assertEqual(client.post("/expand", json={"seeds": ["x"], "depth": 100}).status_code, 422)
            self.assertEqual(client.post("/search/rf", json={"samples": [0, 0, 0, 0]}).status_code, 422)

    def test_validation_requires_registered_source_and_preserves_flags(self):
        assets = read_jsonl(self.bundle / "assets.jsonl")
        assets[0]["source_id"] = "unregistered"
        write_jsonl(self.bundle / "assets.jsonl", assets)
        with self.assertRaisesRegex(ValueError, "source_id"):
            load_bundle(self.bundle)
        with self.assertRaises(ValueError):
            encode([float("nan"), 1, 2, 3])


@unittest.skipUnless(os.environ.get("RUN_DJ_INTEGRATION") == "1", "set RUN_DJ_INTEGRATION=1 for actual DJ subprocess")
class DataJuicerEndToEndTests(unittest.TestCase):
    def test_independent_cli_to_retrieval(self):
        with tempfile.TemporaryDirectory() as folder:
            report = run(Path(folder) / "isolated")
            self.assertTrue(report["cleaning_executed"])
            self.assertEqual(report["receipt"]["vectors"], 11)
            self.assertEqual(report["retrieved_batch_records"], 6)
            self.assertTrue(report["repeat_reused"])


if __name__ == "__main__":
    unittest.main()
