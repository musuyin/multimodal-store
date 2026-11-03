#!/usr/bin/env python3
"""Isolated DroneRF small-batch reproduction: real DJ -> v1 JSONL -> vectors + graph."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import uuid
from collections import defaultdict
from pathlib import Path

from lancedb_app.records import ROOT, checked_home
from multimodal.contract import ident, load_bundle, read_jsonl, sha_file, write_json, write_jsonl
from multimodal.rf import encode, windows
from multimodal.store import Retrieval, import_bundle

VERSION = "data-juicer-1.6.1-local-adapter-v1"
SOURCE_ID = "SRC-DRONERF-1C11757D5B"
OPERATOR = ROOT / "scripts/cleaning_ops/sensor_mappers.py"


def verify_handoff(folder: Path) -> dict:
    manifest = folder / "HANDOFF_SHA256.json"
    record = json.loads(manifest.read_text("utf-8"))
    for relative, expected in record["files"].items():
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder.resolve()) or sha_file(path) != expected:
            raise ValueError("handoff SHA-256 mismatch: " + relative)
    if sha_file(OPERATOR) != record["files"]["scripts/ops/sensor_mappers.py"]:
        raise ValueError("local sensor operator differs from reviewed handoff")
    return {"files_verified": len(record["files"]), "manifest_sha256": sha_file(manifest),
            "operator_sha256": sha_file(OPERATOR)}


def make_demo(root: Path) -> None:
    """Authored synthetic values, no licensed dataset payload is redistributed."""
    root.mkdir(parents=True)
    for bui, frequency in [("90000", 3), ("90001", 9), ("90002", 5)]:
        for band in ["L", "H"]:
            sample = [f"{math.sin(2 * math.pi * frequency * i / 32):.12f}" for i in range(64)]
            if bui == "90002" and band == "L":
                sample[3] = "bad"
            (root / f"{bui}{band}_0.csv").write_text(",".join(sample), encoding="utf-8")


def export_rf(cleaned: list[dict], output: Path, license_status: str, synthetic: bool) -> None:
    bundle = {name: [] for name in ["assets", "chunks", "associations", "anomalies"]}
    groups = defaultdict(list)
    for row in cleaned:
        inspection = json.loads(row["result_json"])
        aid = ident("asset", "DroneRF/" + row["path"])
        base = {"schema_version": "1.0", "dataset_id": "DroneRF", "asset_id": aid, "modality": "rf",
                "source_uri": "workspace:/" + row["path"], "source_sha256": row["sha256"],
                "quality_flags": inspection["quality_tags"], "transform_version": VERSION}
        # No BUI -> drone identity inference. Full label codebook is not in this delivery.
        asset = {**base, "source_id": SOURCE_ID, "license_status": license_status, "size_bytes": row["size_bytes"],
                 "bui": row["bui"], "band": row["band"], "segment_id": row["segment_id"],
                 "sample_rate": "UNKNOWN", "band_semantics": "UNKNOWN", "drone_model": "UNKNOWN",
                 "synthetic": synthetic, "inspection": {k: v for k, v in inspection.items() if k != "windows"}}
        bundle["assets"].append(asset)
        groups[(row["bui"], row["segment_id"])].append(asset)
        for window in inspection["windows"]:
            flags = [] if window["finite_count"] == window["length"] else ["NONFINITE_VALUES"]
            bundle["chunks"].append({**base, **window, "chunk_id": ident("chunk", aid + "/" + str(window["start"])),
                                      "quality_flags": flags, "segment_id": row["segment_id"]})
    for (bui, segment), assets in groups.items():
        bands = [a["band"] for a in assets]
        if len(bands) != len(set(bands)):
            raise ValueError("ambiguous BUI/segment: duplicate band across input directories")
        flags = [] if set(bands) == {"L", "H"} else ["MISSING_RF_PAIR"]
        if any(a["quality_flags"] for a in assets):
            flags.append("SOURCE_QUALITY_WARNING")
        bundle["associations"].append({"schema_version": "1.0", "dataset_id": "DroneRF",
            "association_id": ident("assoc", "DroneRF/" + bui + "/" + str(segment)), "bui": bui,
            "segment_id": segment, "members": [{"modality": a["band"], "asset_id": a["asset_id"]} for a in assets],
            "association_method": "bui_segment_id", "quality_flags": flags, "transform_version": VERSION})
    for kind in ["assets", "chunks", "associations"]:
        id_key = {"assets": "asset_id", "chunks": "chunk_id", "associations": "association_id"}[kind]
        bundle["anomalies"].extend({"record_type": kind, "record_id": r[id_key], "quality_flags": r["quality_flags"]}
                                   for r in bundle[kind] if r["quality_flags"])
    for kind, rows in bundle.items():
        write_jsonl(output / f"{kind}.jsonl", rows)
    load_bundle(output)


def run(workspace: Path, input_root: Path | None = None, window_size=32, license_status="unknown",
        handoff: Path | None = None) -> dict:
    workspace = checked_home(workspace)
    if input_root and (workspace.is_relative_to(input_root.resolve()) or input_root.resolve().is_relative_to(workspace)):
        raise ValueError("workspace must not overlap input root")
    if window_size < 4:
        raise ValueError("window_size must be >= 4")
    verification = verify_handoff(handoff) if handoff else {"operator_sha256": sha_file(OPERATOR)}
    workspace.mkdir(parents=True, exist_ok=True)
    run_root = workspace / ("run-" + uuid.uuid4().hex)
    run_root.mkdir()
    synthetic = input_root is None
    if synthetic:
        input_root = run_root / "synthetic-input"
        make_demo(input_root)
    input_root = input_root.resolve()
    inputs = []
    for path in sorted(input_root.rglob("*.csv")):
        if not path.resolve().is_relative_to(input_root):
            raise ValueError("input symlink escapes root")
        match = re.fullmatch(r"(\d{5})([LH])_(\d+)\.csv", path.name, re.I)
        if not match:
            raise ValueError("unrecognized DroneRF filename: " + path.name)
        bui, band, segment = match.groups()
        relative = path.relative_to(input_root).as_posix()
        inputs.append({"text": relative, "file_path": str(path.resolve()), "path": relative, "sha256": sha_file(path),
                       "size_bytes": path.stat().st_size, "bui": bui, "band": band.upper(), "segment_id": int(segment)})
        if len(inputs) > 32:
            raise ValueError("local pilot supports at most 32 CSV assets; split production batches explicitly")
    if not inputs:
        raise ValueError("no CSV inputs")
    write_jsonl(run_root / "input.jsonl", inputs)
    recipe = {"project_name": "local-rf-pilot",
              "dataset": {"configs": [{"type": "local", "path": (run_root / "input.jsonl").as_posix()}]},
              "export_path": (run_root / "cleaned.jsonl").as_posix(), "work_dir": (run_root / "dj-work").as_posix(),
              "custom_operator_paths": [OPERATOR.as_posix()], "np": 1, "use_cache": False,
              "auto_op_parallelism": False, "skip_op_error": False,
              "process": [{"dronerf_stream_mapper": {"window_size": window_size}}]}
    # JSON is valid YAML; avoid a second dependency only for config serialization.
    write_json(run_root / "recipe.yaml", recipe)
    env = dict(os.environ)
    # Windows spawn must be able to import the dynamically registered operator by module name.
    env["PYTHONPATH"] = str(OPERATOR.parent) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    with (run_root / "cleaning.log").open("w", encoding="utf-8") as log:
        subprocess.run([sys.executable, str(ROOT / "scripts/run_cleaning.py"), "--offline", "--config",
                        str(run_root / "recipe.yaml")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                       timeout=300, check=True, env=env)
    cleaned = read_jsonl(run_root / "cleaned.jsonl")
    if {r["path"] for r in cleaned} != {r["path"] for r in inputs} or len(cleaned) != len(inputs):
        raise ValueError("Data-Juicer did not preserve input coverage")
    export_rf(cleaned, run_root / "bundle", license_status, synthetic)
    home = run_root / "retrieval"
    receipt = import_bundle(run_root / "bundle", home, input_root)
    repeat = import_bundle(run_root / "bundle", home, input_root)
    result = {"nodes": [], "batch": [], "hits": []}
    bundle = load_bundle(run_root / "bundle")
    # Pick the first eligible actual window; an anomalous first asset must not break a successful import.
    for source in inputs:
        aid = ident("asset", "DroneRF/" + source["path"])
        chunks = [chunk for chunk in bundle["chunks"] if chunk["asset_id"] == aid]
        for _, payload in windows(input_root / source["path"], chunks):
            try:
                encode(payload)
            except ValueError:
                continue
            result = Retrieval(home).search_rf(payload.tolist(), top_k=1, depth=4)
            break
        if result["hits"]:
            break
    write_json(run_root / "retrieval_result.json", result)
    report = {"synthetic": synthetic, "handoff": verification, "cleaning_executed": True,
              "receipt": receipt, "repeat_reused": repeat["reused"],
              "retrieved_nodes": len(result["nodes"]), "retrieved_batch_records": len(result["batch"]),
              "nearest_distance": result["hits"][0]["_distance"] if result["hits"] else None,
              "run_directory": str(run_root), "retrieval_home": str(home),
              "recipe_sha256": sha_file(run_root / "recipe.yaml"), "cleaned_sha256": sha_file(run_root / "cleaned.jsonl")}
    write_json(run_root / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT / "data/staging/local-rf-pilot")
    parser.add_argument("--input-root", type=Path, help="Read-only CSV tree; omit to generate an authored synthetic fixture")
    parser.add_argument("--window-size", type=int, default=32, help="Use 10000 for the teammate's production convention")
    parser.add_argument("--license-status", default="unknown", help="Preserve reviewed license; never inferred from URL")
    parser.add_argument("--handoff", type=Path, help="Optionally verify the complete handoff SHA-256 manifest first")
    args = parser.parse_args()
    print(json.dumps(run(args.workspace, args.input_root, args.window_size, args.license_status, args.handoff),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
