"""Streaming RF payload reads and a deterministic, untrained spectral baseline."""
from __future__ import annotations

import hashlib
import math
from itertools import islice
from pathlib import Path

import numpy as np

ENCODER_ID = "rf-relative-spectrum-17-v1"
DIMENSION = 17


def values(path: Path):
    pending = ""
    with path.open(encoding="utf-8", newline=None) as stream:
        while block := stream.read(1024 * 1024):
            parts = (pending + block).replace("\n", ",").split(",")
            pending = parts.pop()
            for token in parts:
                try:
                    yield float(token.strip())
                except ValueError:
                    yield float("nan")
        if pending.strip():
            try:
                yield float(pending.strip())
            except ValueError:
                yield float("nan")


def windows(path: Path, chunks: list[dict]):
    """Read each source once; require complete, contiguous upstream windows."""
    source = iter(values(path))
    cursor = 0
    for chunk in sorted(chunks, key=lambda c: c["start"]):
        if chunk["start"] != cursor:
            raise ValueError("RF windows have a gap or overlap")
        window = np.fromiter(islice(source, chunk["length"]), dtype="<f8")
        if len(window) != chunk["length"]:
            raise ValueError("RF source is shorter than declared window")
        actual = hashlib.sha256(window.astype("<f8").tobytes()).hexdigest()
        if actual != chunk["values_sha256_float64_le"]:
            raise ValueError("RF window payload hash mismatch")
        if int(np.isfinite(window).sum()) != chunk["finite_count"]:
            raise ValueError("RF finite count mismatch")
        cursor += chunk["length"]
        yield chunk, window
    if next(source, None) is not None:
        raise ValueError("RF windows do not cover the complete source")


def encode(window) -> list[float]:
    data = np.asarray(window, dtype=np.float64)
    if data.ndim != 1 or len(data) < 4 or not np.isfinite(data).all():
        raise ValueError("RF window must contain at least four finite values")
    scale = float(np.abs(data).max())
    if not math.isfinite(scale) or scale == 0:
        raise ValueError("uninformative zero RF window")
    # Scale to avoid overflow; no physical sample rate or L/H frequency semantics are inferred.
    power = np.abs(np.fft.rfft(data / scale)) ** 2
    bands = [power[0], *(part.sum() for part in np.array_split(power[1:], 16))]
    vector = np.asarray(bands, dtype=np.float64)
    vector /= np.linalg.norm(vector)
    if not np.isfinite(vector).all():
        raise ValueError("nonfinite RF feature vector")
    return vector.astype(np.float32).tolist()
