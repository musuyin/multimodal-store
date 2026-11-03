"""Local retrieval interface, separate from the existing metadata CRUD store."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .store import Retrieval


class ExpandRequest(BaseModel):
    seeds: list[str] = Field(min_length=1, max_length=100)
    depth: int = Field(default=3, ge=0, le=6)
    max_nodes: int = Field(default=200, ge=1, le=10000)
    edge_types: list[Literal["derived_from", "member_of"]] | None = None


class RFRequest(BaseModel):
    samples: list[Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=4, max_length=1000000)
    top_k: int = Field(default=5, ge=1, le=100)
    depth: int = Field(default=3, ge=0, le=6)
    max_nodes: int = Field(default=200, ge=1, le=10000)


def create_app(home: Path) -> FastAPI:
    app = FastAPI(title="Multimodal pilot retrieval", version="0.1")

    @app.get("/health")
    def health():
        return Retrieval(home).receipt

    @app.post("/expand")
    def expand(request: ExpandRequest):
        try:
            return Retrieval(home).expand(**request.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/search/rf")
    def search(request: RFRequest):
        try:
            return Retrieval(home).search_rf(**request.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app
