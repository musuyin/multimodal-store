#!/usr/bin/env python3
"""Serve an existing multimodal snapshot on localhost."""
import argparse
from pathlib import Path

import uvicorn
from multimodal.api import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    uvicorn.run(create_app(args.home), host="127.0.0.1", port=args.port)
