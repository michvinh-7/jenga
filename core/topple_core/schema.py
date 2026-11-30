"""The JSON graph contract: models, validation and JSON Schema export."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

Layer = Literal["citation", "claim", "conclusion"]
CitationStatus = Literal["ok", "corrected", "concern", "retracted", "not_found", "unresolved"]
ClaimKind = Literal["cited", "own_data", "not_claim"]
Verdict = Literal["supported", "partly", "contradicted", "cant_verify"]
Role = Literal["central", "context"]
Op = Literal[
    "set_verdict", "set_role", "delete_edge", "add_edge", "reclassify", "exclude", "pin"
]

_CONFIG = ConfigDict(serialize_by_alias=True)
_OUTPUT_ONLY = "output only; ignored by the engine"

# Allowed edge directions: (source layer, target layer).
_ALLOWED = {("citation", "claim"), ("claim", "conclusion")}


class GraphError(ValueError):
    """The graph violates the contract."""


class Node(BaseModel):
    model_config = _CONFIG

    id: str
    layer: Layer
    label: str | None = None
    text: str | None = None
    page: StrictInt | None = None
    doi: str | None = None
    status: CitationStatus | None = None
    kind: ClaimKind | None = None
    evidence: dict | None = None
    excluded: StrictBool = False
    health: StrictFloat | None = Field(default=None, description=f"Citation health ({_OUTPUT_ONLY}).")

    @model_validator(mode="after")
    def _default_kind(self) -> Node:
        if self.layer == "claim" and self.kind is None:
            self.kind = "cited"
        return self


class Edge(BaseModel):
    model_config = _CONFIG  # only the "from" key is accepted, as in the JSON Schema

    from_: str = Field(alias="from")
    to: str
    role: Role
    verdict: Verdict | None = None
    evidence: dict | None = None


class Override(BaseModel):
    model_config = ConfigDict(**_CONFIG, extra="forbid")

    op: Op
    by: Literal["user", "claude"]
    node: str | None = None
    edge: tuple[str, str] | None = None
    value: StrictFloat | StrictStr | None = None  # bools rejected, as in JSON Schema
    role: Role | None = None
    verdict: Verdict | None = None
    reason: str | None = None


class Graph(BaseModel):
    model_config = _CONFIG

    paper: dict
    integrity: dict
    nodes: list[Node]
    edges: list[Edge]
    overrides: list[Override] = []
    pulled: list[str] = []
    model: str | None = None
    stability: dict[str, StrictFloat | None] | None = Field(
        default=None, description=f"Block scores by node id ({_OUTPUT_ONLY})."
    )


def validate_graph(g: Graph) -> None:
    """Raise GraphError naming the first offending node or edge."""
    layers: dict[str, str] = {}
    for n in g.nodes:
        if n.id in layers:
            raise GraphError(f"duplicate node id {n.id!r}")
        layers[n.id] = n.layer
        if n.layer == "citation" and n.status is None:
            raise GraphError(f"citation {n.id!r} requires a status")
        if n.layer != "citation" and n.status is not None:
            raise GraphError(f"{n.layer} {n.id!r} must not have a status (only citations do)")

    seen: set[tuple[str, str]] = set()
    for e in g.edges:
        name = f"{e.from_}->{e.to}"
        for end in (e.from_, e.to):
            if end not in layers:
                raise GraphError(f"edge {name} references missing node {end!r}")
        if (layers[e.from_], layers[e.to]) not in _ALLOWED:
            raise GraphError(
                f"edge {name} goes {layers[e.from_]}->{layers[e.to]}; "
                "only citation->claim and claim->conclusion are allowed"
            )
        if (e.from_, e.to) in seen:
            raise GraphError(f"duplicate edge {name}")
        seen.add((e.from_, e.to))
        if layers[e.from_] == "citation" and e.verdict is None:
            raise GraphError(f"edge {name} from a citation requires a verdict")
        if layers[e.from_] != "citation" and e.verdict is not None:
            raise GraphError(f"edge {name} must not have a verdict (source is not a citation)")


def parse_graph(data: object) -> Graph:
    """Strictly parse and validate graph data (a dict, already-decoded JSON).

    Goes through JSON-mode strict validation so "3" is not an int, 1 is not a
    bool and so on, as in the JSON Schema; JSON arrays still become tuples.
    """
    try:
        g = Graph.model_validate_json(json.dumps(data), strict=True)
    except (ValidationError, TypeError, ValueError) as exc:
        raise GraphError(f"invalid graph: {exc}") from exc
    validate_graph(g)
    return g


def load_graph(path: str | Path) -> Graph:
    """Parse and validate a graph file (bare graph or {"graph": ...} wrapper)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "graph" in data:
        data = data["graph"]
    return parse_graph(data)


def export_json_schema() -> dict:
    return Graph.model_json_schema(by_alias=True)


if __name__ == "__main__":
    json.dump(export_json_schema(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
