#!/usr/bin/env python3
"""Import a validated member-v1 bundle as one atomic retrieval snapshot."""
import argparse
import json
from pathlib import Path

from multimodal.store import import_bundle

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Directory containing the four JSONL files")
    parser.add_argument("--home", type=Path, required=True, help="Independent data/local/ store (one bundle per home)")
    parser.add_argument("--raw-root", type=Path, help="Explicit workspace:/ mapping; omit for metadata and graph only")
    args = parser.parse_args()
    print(json.dumps(import_bundle(args.input, args.home, args.raw_root), ensure_ascii=False, indent=2))
