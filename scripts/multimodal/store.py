"""Publish a complete LanceDB + SQLite generation with one atomic pointer switch."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path

import lancedb
import pyarrow as pa
from lancedb_app.records import canonical, checked_home, digest

from .contract import KINDS, load_bundle, resolve_uri, sha_file, write_json
from .rf import DIMENSION, ENCODER_ID, encode, windows

VECTOR_SCHEMA = pa.schema([
    pa.field("chunk_id", pa.string()), pa.field("asset_id", pa.string()),
    pa.field("dataset_id", pa.string()), pa.field("encoder_id", pa.string()),
    pa.field("vector", pa.list_(pa.float32(), DIMENSION)),
])


def import_bundle(folder: Path, home: Path, raw_root: Path | None = None) -> dict:
    """Snapshot import, not append: each home serves exactly one bundle generation."""
    home = checked_home(home)
    # Read-only delivery inputs and payload roots cannot become the writable store.
    for source in (folder, raw_root):
        if source and (home.is_relative_to(source.resolve()) or source.resolve().is_relative_to(home)):
            raise ValueError("database home overlaps input or raw root")
    rows = load_bundle(folder)
    vectors, skipped = [], []
    grouped = defaultdict(list)
    for chunk in rows["chunks"]:
        grouped[chunk["asset_id"]].append(chunk)
    if raw_root is not None:
        for asset in rows["assets"]:
            path = resolve_uri(asset["source_uri"], raw_root)
            if sha_file(path) != asset["source_sha256"]:
                raise ValueError("raw source hash mismatch: " + asset["asset_id"])
            chunks = grouped[asset["asset_id"]]
            if asset["dataset_id"] != "DroneRF" or asset["modality"] != "rf":
                continue  # other modalities retain metadata and graph only
            for chunk, payload in windows(path, chunks):
                try:
                    vector = encode(payload)
                except ValueError as exc:
                    skipped.append({"chunk_id": chunk["chunk_id"], "reason": str(exc)})
                    continue
                vectors.append({"chunk_id": chunk["chunk_id"], "asset_id": asset["asset_id"],
                                "dataset_id": asset["dataset_id"], "encoder_id": ENCODER_ID, "vector": vector})
    input_hashes = {f"{kind}.jsonl": sha_file(folder / f"{kind}.jsonl") for kind in (*KINDS, "anomalies")}
    implementation = {p.name: sha_file(p) for p in Path(__file__).parent.glob("*.py")}
    contract_hashes = {name: sha_file(Path(__file__).resolve().parents[2] / "schemas" / name)
                       for name in (f"multimodal_{kind}.v1.schema.json" for kind in KINDS.values())}
    generation = digest({"inputs": input_hashes, "encoder": ENCODER_ID if raw_root else None,
                         "implementation": implementation, "schemas": contract_hashes})
    home.mkdir(parents=True, exist_ok=True)
    lock = home / "import.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ValueError("another import is active; inspect import.lock before retrying") from exc
    try:
        os.close(descriptor)
        current = home / "CURRENT.json"
        pointer = json.loads(current.read_text("utf-8")) if current.exists() else {}
        if pointer.get("fingerprint") == generation:
            return {**json.loads((home / "generations" / pointer["generation"] / "receipt.json").read_text("utf-8")),
                    "reused": True}
        # Never overwrite published data. A UUID suffix permits rebuilding a previously used fingerprint.
        name = generation + "-" + uuid.uuid4().hex[:12]
        target = home / "generations" / name
        target.mkdir(parents=True)
        edges = []
        with closing(sqlite3.connect(target / "graph.sqlite3")) as conn, conn:
            conn.executescript("""
                CREATE TABLE nodes(id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL);
                CREATE TABLE edges(id TEXT PRIMARY KEY, src TEXT NOT NULL REFERENCES nodes(id),
                    dst TEXT NOT NULL REFERENCES nodes(id), kind TEXT NOT NULL, body TEXT NOT NULL);
                CREATE INDEX edges_src ON edges(src);
                CREATE INDEX edges_dst ON edges(dst);
                PRAGMA foreign_keys=ON;
            """)
            for plural, singular in KINDS.items():
                conn.executemany("INSERT INTO nodes VALUES (?,?,?)",
                                 [(r[f"{singular}_id"], singular, canonical(r)) for r in rows[plural]])

            def edge(src, dst, kind, evidence):
                body = {"source": src, "target": dst, "type": kind, "evidence": evidence,
                        "status": "recorded", "meaning": "structural association; physical identity not asserted"}
                eid = "edge:" + digest(body)
                edges.append((eid, src, dst, kind, canonical(body)))

            for chunk in rows["chunks"]:
                edge(chunk["chunk_id"], chunk["asset_id"], "derived_from", {"chunk_id": chunk["chunk_id"]})
            for assoc in rows["associations"]:
                for member in assoc["members"]:
                    edge(member.get("chunk_id") or member["asset_id"], assoc["association_id"], "member_of", assoc)
            conn.executemany("INSERT INTO edges VALUES (?,?,?,?,?)", edges)
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("graph foreign-key check failed")
        db = lancedb.connect(str(target / "lance"))
        table = db.create_table("rf_vectors_v1", schema=VECTOR_SCHEMA)
        if vectors:
            table.add(vectors)
        if table.count_rows() != len(vectors):
            raise ValueError("LanceDB readback count mismatch")
        table, db = None, None
        receipt = {"generation": name, "fingerprint": generation, "counts": {k: len(v) for k, v in rows.items()},
                   "edges": len(edges), "vectors": len(vectors), "skipped_vectors": skipped,
                   "encoder_id": ENCODER_ID, "dimension": DIMENSION, "metric": "cosine",
                   "input_sha256": input_hashes, "implementation_sha256": implementation,
                   "schemas_sha256": contract_hashes, "raw_payloads_verified": raw_root is not None,
                   "scope": "one immutable bundle snapshot; no trained model or physical entity resolution"}
        write_json(target / "receipt.json", receipt)
        pending = home / "CURRENT.pending.json"
        write_json(pending, {"generation": name, "fingerprint": generation})
        os.replace(pending, current)
        return {**receipt, "reused": False}
    finally:
        lock.unlink(missing_ok=True)


class Retrieval:
    def __init__(self, home: Path):
        home = checked_home(home)
        pointer = json.loads((home / "CURRENT.json").read_text("utf-8"))
        self.generation = pointer["generation"]
        self.path = home / "generations" / self.generation
        self.receipt = json.loads((self.path / "receipt.json").read_text("utf-8"))

    def expand(self, seeds: list[str], depth=3, max_nodes=200, edge_types=None) -> dict:
        if not seeds or len(seeds) > 100 or not 0 <= depth <= 6 or not 1 <= max_nodes <= 10000:
            raise ValueError("require 1..100 seeds, depth 0..6 and max_nodes 1..10000")
        types = set(edge_types if edge_types is not None else ["derived_from", "member_of"])
        if not types <= {"derived_from", "member_of"}:
            raise ValueError("unknown edge type")
        if len(set(seeds)) > max_nodes:
            raise ValueError("seed count exceeds max_nodes")
        nodes, edge_rows, queue = {}, {}, deque()
        truncated = False
        with closing(sqlite3.connect(f"{self.path.joinpath('graph.sqlite3').as_uri()}?mode=ro", uri=True)) as conn:
            for seed in dict.fromkeys(seeds):
                row = conn.execute("SELECT kind,body FROM nodes WHERE id=?", (seed,)).fetchone()
                if not row:
                    raise ValueError("unknown seed ID: " + seed)
                nodes[seed] = {"id": seed, "kind": row[0], "depth": 0, "record": json.loads(row[1])}
                queue.append(seed)
            while queue:
                src = queue.popleft()
                level = nodes[src]["depth"]
                if level >= depth:
                    continue
                # SQL LIMIT also bounds work for an asset with millions of chunks.
                candidates = conn.execute(
                    "SELECT id,src,dst,kind,body FROM edges WHERE (src=? OR dst=?) AND kind IN (?,?) "
                    "ORDER BY CASE kind WHEN 'member_of' THEN 0 ELSE 1 END,id LIMIT ?",
                    (src, src, "member_of" if "member_of" in types else "", "derived_from" if "derived_from" in types else "",
                     max_nodes + 1))
                for eid, left, right, kind, body in candidates:
                    if len(edge_rows) >= 20000:
                        truncated = True
                        queue.clear()
                        break
                    if kind not in types:
                        continue
                    dst = right if left == src else left
                    if dst not in nodes:
                        if len(nodes) >= max_nodes:
                            truncated = True
                            continue
                        row = conn.execute("SELECT kind,body FROM nodes WHERE id=?", (dst,)).fetchone()
                        nodes[dst] = {"id": dst, "kind": row[0], "depth": level + 1, "record": json.loads(row[1])}
                        queue.append(dst)
                    edge_rows[eid] = {"id": eid, **json.loads(body)}
        return {"generation": self.generation, "nodes": list(nodes.values()), "edges": list(edge_rows.values()),
                "depth": depth, "truncated": truncated,
                "batch": [r["record"] for r in nodes.values() if r["kind"] in {"asset", "chunk"}]}

    def search_rf(self, samples: list[float], top_k=5, depth=3, max_nodes=200) -> dict:
        if not 1 <= top_k <= 100 or not 4 <= len(samples) <= 1000000:
            raise ValueError("top_k must be 1..100; sample count must be 4..1000000")
        query = encode(samples)
        db = lancedb.connect(str(self.path / "lance"))
        table = db.open_table("rf_vectors_v1")
        hits = table.search(query).distance_type("cosine").limit(top_k).to_list() if table.count_rows() else []
        for hit in hits:
            hit.pop("vector", None)
        result = self.expand([h["chunk_id"] for h in hits], depth, max_nodes) if hits else {
            "generation": self.generation, "nodes": [], "edges": [], "batch": [], "truncated": False}
        return {"encoder_id": ENCODER_ID, "hits": hits, **result}
