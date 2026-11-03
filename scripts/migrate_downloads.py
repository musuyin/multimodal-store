#!/usr/bin/env python3
"""Move only hash-verified accepted downloads from a legacy job into raw-data."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def migrate(source_job: Path) -> dict:
    source_job = source_job.resolve()
    source_raw = source_job / "data/raw/downloaded"
    destination = ROOT / "raw-data/downloaded"
    log = ROOT / "data/local/migrations/dronerf_downloads.json"
    log.parent.mkdir(parents=True, exist_ok=True)
    result = json.loads(log.read_text()) if log.exists() else {"items": {}}
    for receipt_path in sorted((source_job / "data/receipts/downloads").glob("*.json")):
        receipt = json.loads(receipt_path.read_text())
        if receipt.get("status") != "accepted": continue
        source = (source_job / receipt["raw_path"]).resolve()
        if not source.is_relative_to(source_raw): raise ValueError("receipt escapes legacy raw directory")
        target = destination / source.relative_to(source_raw)
        expected = receipt["sha256"]
        if target.exists():
            if sha(target) != expected: raise ValueError(f"different destination: {target}")
        else:
            if not source.is_file() or sha(source) != expected: raise ValueError(f"source missing or changed: {source.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Atomic rename on the same filesystem; EXDEV fails without deleting the source.
            os.rename(source, target)
            if sha(target) != expected: raise ValueError(f"post-move hash mismatch: {target}")
        result["items"][receipt["target_id"]] = {"old_receipt": str(receipt_path),
            "raw_path": target.relative_to(ROOT).as_posix(), "sha256": expected,
            "size_bytes": target.stat().st_size}
    result["count"] = len(result["items"])
    result["bytes"] = sum(x["size_bytes"] for x in result["items"].values())
    temporary = log.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2) + "\n")
    temporary.replace(log)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-job", type=Path, required=True)
    parser.add_argument("--watch-pid", type=int)
    args = parser.parse_args()
    while True:
        result = migrate(args.source_job)
        print(json.dumps({"migrated": result["count"], "bytes": result["bytes"]}), flush=True)
        if not args.watch_pid: break
        status = Path(f"/proc/{args.watch_pid}/status")
        if not status.exists() or "\nState:\tZ" in status.read_text():
            migrate(args.source_job)
            break
        time.sleep(15)


if __name__ == "__main__": main()
