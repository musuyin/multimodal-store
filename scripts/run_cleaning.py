#!/usr/bin/env python3
"""Run an explicit Data-Juicer recipe in this project's cleaning environment."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sysconfig
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Disable Hugging Face network lookups for local-data recipes.")
    args = parser.parse_args()
    if not args.config.is_file(): parser.error("recipe file does not exist")
    scripts = Path(sysconfig.get_path("scripts"))
    candidate = scripts / ("dj-process.exe" if (scripts / "dj-process.exe").exists() else "dj-process")
    executable = str(candidate) if candidate.is_file() else shutil.which("dj-process")
    if not executable: parser.error("run uv sync --group cleaning, then uv run --group cleaning python scripts/run_cleaning.py")
    env = dict(os.environ)
    if args.offline:
        env.update(HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    return subprocess.run([executable, "--config", str(args.config.resolve())], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
