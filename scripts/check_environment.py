#!/usr/bin/env python3
"""Verify real local storage, optional GPU kernels and a synthetic cleaning recipe."""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-gpu", action="store_true")
    parser.add_argument("--check-cleaning", action="store_true")
    args = parser.parse_args()
    result = {"python": sys.version, "packages": {name: version(name) for name in
              ("lancedb", "pyarrow", "py-data-juicer", "torch")}}
    staging = ROOT / "data/staging"
    staging.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="environment-", dir=staging) as tmp:
        import lancedb
        db = lancedb.connect(str(Path(tmp) / "lance"))
        table = db.create_table("smoke", [{"id": "SMOKE", "value": 1}])
        assert table.count_rows() == 1 and table.search().limit(1).to_list()[0]["value"] == 1
        table = db = None
        with sqlite3.connect(Path(tmp) / "graph.sqlite3") as conn:
            conn.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY)")
            conn.execute("INSERT INTO nodes VALUES ('SMOKE')")
            assert conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 1
        result.update(lancedb_read_write=True, sqlite_read_write=True)
    if args.check_gpu:
        import torch
        assert torch.cuda.is_available(), "CUDA unavailable"
        a = torch.ones((32, 32), device="cuda")
        assert float((a @ a)[0, 0].item()) == 32.0
        result["gpu"] = {"name": torch.cuda.get_device_name(0), "cuda_runtime": torch.version.cuda,
                         "kernel_matmul": True}
    if args.check_cleaning:
        directory = staging / "environment-smoke"
        directory.mkdir(exist_ok=True)
        source = directory / "input.jsonl"
        sample = {"text": "hello\u00a0world", "record_id": "SMOKE-1"}
        if source.exists():
            assert json.loads(source.read_text()) == sample, "refusing to replace a different smoke input"
        else:
            source.write_text(json.dumps(sample) + "\n")
        logs = ROOT / "data/local/logs"
        logs.mkdir(parents=True, exist_ok=True)
        with (logs / "cleaning-smoke.log").open("w") as log:
            subprocess.run([sys.executable, "scripts/run_cleaning.py", "--config",
                            "configs/cleaning/smoke.yaml", "--offline"], cwd=ROOT,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        records = [json.loads(line) for line in (directory / "output.jsonl").read_text().splitlines() if line.strip()]
        assert records == [{"text": "hello world", "record_id": "SMOKE-1"}]
        result["cleaning_synthetic_smoke"] = True
    output = ROOT / "data/local/environment_check.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__": main()
