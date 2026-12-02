"""The library: finished papers anyone can search and open. Pure helpers; the routes are in api.py."""
from topple_core.schema import Graph


def summarize(paper_id: str, graph: Graph, created_at: str, source: str = "doi") -> dict:
    """What the list shows about one paper. Never the graph itself."""
    layers = [n.layer for n in graph.nodes]
    paper = graph.paper
    title = paper.get("title")
    doi = paper.get("doi")
    return {
        "id": paper_id,
        "title": title.strip() if isinstance(title, str) and title.strip() else "Untitled paper",
        "doi": doi if isinstance(doi, str) else None,
        "created_at": created_at,
        "source": source if source in ("doi", "pdf", "text") else "pdf",
        "model": graph.model,
        "sources": layers.count("citation"),
        "claims": layers.count("claim"),
        "conclusions": layers.count("conclusion"),
        "retracted": sum(1 for n in graph.nodes if n.layer == "citation" and n.status == "retracted"),
    }


def matches(summary: dict, query: str) -> bool:
    """Every word of the query appears somewhere in the title or DOI, ignoring case."""
    words = query.lower().split()
    hay = f"{summary.get('title') or ''} {summary.get('doi') or ''}".lower()
    return all(w in hay for w in words)
