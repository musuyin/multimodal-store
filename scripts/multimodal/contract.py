"""Validate member v1 exports without changing their path-derived identities."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator
from lancedb_app.records import ROOT, canonical

KINDS = {"assets": "asset", "chunks": "chunk", "associations": "association"}


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def ident(kind: str, value: str) -> str:
    return kind + ":" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as stream:
        rows = []
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
            if len(rows) > 200000:
                raise ValueError("pilot limit: split bundles into <=200000 records per JSONL")
        return rows


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(canonical(row) + "\n" for row in rows), encoding="utf-8")


def resolve_uri(uri: str, raw_root: Path) -> Path:
    """Explicit workspace:/ prefix mapping; never interpret upstream absolute paths."""
    if not uri.startswith("workspace:/"):
        raise ValueError("only workspace:/ URIs are supported; supply an explicit --raw-root mapping")
    relative = uri.removeprefix("workspace:/")
    parts = PurePosixPath(relative)
    if not relative or parts.is_absolute() or ".." in parts.parts or "\\" in relative or ":" in relative:
        raise ValueError("unsafe source URI")
    path = (raw_root.resolve() / relative).resolve()
    if not path.is_relative_to(raw_root.resolve()) or not path.is_file():
        raise ValueError("source URI is outside raw root or missing")
    return path


def load_bundle(folder: Path) -> dict[str, list[dict]]:
    rows = {kind: read_jsonl(folder / f"{kind}.jsonl") for kind in KINDS}
    rows["anomalies"] = read_jsonl(folder / "anomalies.jsonl")
    known_sources = {r["source_id"] for r in json.loads((ROOT / "configs/sources/sources.json").read_text("utf-8"))}
    seen: dict[str, dict] = {}
    for plural, singular in KINDS.items():
        schema = json.loads((ROOT / f"schemas/multimodal_{singular}.v1.schema.json").read_text("utf-8"))
        validator = Draft202012Validator(schema)
        for row in rows[plural]:
            validator.validate(row)
            canonical(row)  # reject JSON NaN / Infinity, even in extension fields
            key = row[f"{singular}_id"]
            if key in seen:
                raise ValueError("duplicate node ID: " + key)
            seen[key] = row
    assets = {r["asset_id"]: r for r in rows["assets"]}
    chunks = {r["chunk_id"]: r for r in rows["chunks"]}
    if not assets:
        raise ValueError("empty asset bundle")
    if len({r["dataset_id"] for r in seen.values()}) != 1:
        raise ValueError("one dataset per import generation")
    for asset in assets.values():
        if asset.get("source_id") not in known_sources or not asset.get("license_status"):
            raise ValueError("asset requires registered source_id and explicit license_status")
    for chunk in chunks.values():
        asset = assets.get(chunk["asset_id"])
        if not asset or any(chunk[k] != asset[k] for k in ("source_uri", "source_sha256", "modality", "dataset_id")):
            raise ValueError("chunk has missing or mismatched parent asset")
        if chunk["modality"] == "rf":
            for field in ("start", "length", "finite_count"):
                if type(chunk.get(field)) is not int or chunk[field] < (1 if field == "length" else 0):
                    raise ValueError("RF window requires valid " + field)
            if chunk["finite_count"] > chunk["length"] or not isinstance(chunk.get("values_sha256_float64_le"), str):
                raise ValueError("invalid RF window count or payload hash")
    for assoc in rows["associations"]:
        members = set()
        for member in assoc["members"]:
            aid, cid = member["asset_id"], member.get("chunk_id")
            if aid not in assets or (cid and (cid not in chunks or chunks[cid]["asset_id"] != aid)):
                raise ValueError("association has orphan or mismatched member")
            if (aid, cid) in members:
                raise ValueError("duplicate association member")
            members.add((aid, cid))
    for anomaly in rows["anomalies"]:
        if anomaly.get("record_id") not in seen or anomaly.get("record_type") not in KINDS:
            raise ValueError("orphan anomaly")
        if anomaly.get("quality_flags") != seen[anomaly["record_id"]]["quality_flags"]:
            raise ValueError("anomaly flags do not match referenced record")
    return rows
