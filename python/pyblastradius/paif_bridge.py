"""PAIF in and out: blast radius for the rest of the family's findings.

PyBlastRadius owns the *cross-system dependency graph and failure cascades*
in the Data Pipeline Reliability & Quality family. This module connects it to
the other tools in both directions:

* **graph from findings** (``paif://`` discovery): lineage relations other
  tools put on their findings (PyDBTGuard's ``downstream``/``exposure``
  edges, StatGuardian's ``upstream`` inputs, ``same_as`` names) become graph
  nodes and ``Feeds`` edges, merged with any other discovery source;
* **impact of findings** (``pyblastradius assess``): every resource another
  tool reported on is matched to a graph node, and PyBlastRadius reports how
  far a failure there reaches (``BLAST.IMPACT``: blast-radius score,
  criticality, impacted nodes as ``downstream`` relations). A team report
  can then rank the same finding higher on a critical table than on a leaf.
  Single points of failure are reported as ``BLAST.SINGLE_POINT_OF_FAILURE``.

It reads PAIF documents, or PyTaskWireCheck's merged report (which has the
same ``findings`` list). It never changes another tool's severity: impact is
evidence next to the finding, not a new verdict on it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ._paif import PaifDocument, scope_from

# Scores in evidence are 0-1 (the engine's 0-100 divided by 100), like the
# CLI's JSON output and the alert conditions in pyblastradius.yaml.

TOOL = "PyBlastRadius"
_TABLE_TYPES = {"dataset", "table", "dbt.model", "dbt.source", "dbt.snapshot", "dbt.seed", "stream"}
_PIPELINE_TYPES = {"airflow.dag", "airflow.task", "pipeline", "job", "dbt.test"}


class FindingsError(ValueError):
    """A findings file could not be read; the message says which and why."""


def load_findings(paths: Iterable[str]) -> list[dict[str, Any]]:
    """Read PAIF documents (a file, or every ``*.paif.json`` in a directory)."""
    docs: list[dict[str, Any]] = []
    for raw in paths:
        path = Path(raw)
        files = sorted(path.glob("*.paif.json")) if path.is_dir() else [path]
        if path.is_dir() and not files:
            raise FindingsError(f"{path} contains no *.paif.json files")
        for file in files:
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except FileNotFoundError as exc:
                raise FindingsError(f"{file}: no such file") from exc
            except (OSError, json.JSONDecodeError) as exc:
                raise FindingsError(f"{file}: not readable JSON ({exc})") from exc
            if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
                raise FindingsError(
                    f"{file}: not a PAIF document or merged report (no 'findings' list)"
                )
            docs.append(data)
    return docs


def _findings(docs: Iterable[Mapping[str, Any]]) -> Iterable[tuple[str, Mapping[str, Any]]]:
    for doc in docs:
        tool = (doc.get("tool") or {}).get("name", "")
        for finding in doc.get("findings", []):
            yield finding.get("tool") or tool, finding


def _split(resource_id: str) -> tuple[str, str]:
    kind, _, name = resource_id.partition(":")
    return (kind, name) if name else ("unknown", resource_id)


def _node_type(kind: str) -> Any:
    from . import NodeType

    if kind in _TABLE_TYPES:
        return NodeType.Table
    if kind == "dbt.exposure":
        return NodeType.Dashboard
    if kind in _PIPELINE_TYPES:
        return NodeType.Pipeline
    if kind == "topic":
        return NodeType.Topic
    return NodeType.Service


def aliases(docs: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """``same_as`` names, each mapped to the ``dataset:`` id it is the same as."""
    alias: dict[str, str] = {}
    for _, finding in _findings(docs):
        rid = finding["resource"]["id"]
        for rel in finding.get("related_resources") or []:
            if isinstance(rel, Mapping) and rel.get("relation") == "same_as":
                other = rel.get("id", "")
                keep, drop = (other, rid) if other.startswith("dataset:") else (rid, other)
                alias[drop] = keep
    return alias


class _NodeIndex:
    """Match PAIF resource ids to graph nodes: by PAIF id, by name, then by
    a unique last name segment (``warehouse.public.orders`` for ``orders``).
    Where several nodes share a name, the one with most edges wins, so a
    scanned node is preferred to a bare one built from findings."""

    def __init__(self, graph: Any, alias: Mapping[str, str] | None = None) -> None:
        self.alias = dict(alias or {})
        self.by_name: dict[str, Any] = {}
        self.by_suffix: dict[str, list[Any]] = {}
        degree: dict[str, int] = {}
        for edge in graph.edges():
            for nid in (edge.source, edge.target):
                degree[nid] = degree.get(nid, 0) + 1

        def keep(key: str, node: Any) -> None:
            current = self.by_name.get(key)
            if current is None or degree.get(node.id, 0) > degree.get(current.id, 0):
                self.by_name[key] = node

        for node in graph.nodes():
            keep(node.name, node)
            tags = node.tags or {}
            if tags.get("paif_id"):
                keep(tags["paif_id"], node)
            for sep in (".", ":", "/"):
                if sep in node.name:
                    self.by_suffix.setdefault(node.name.rsplit(sep, 1)[-1], []).append(node)
                    break

    def match(self, resource_id: str) -> Any:
        for rid in dict.fromkeys((self.alias.get(resource_id, resource_id), resource_id)):
            _, name = _split(rid)
            for key in (rid, name):
                if key in self.by_name:
                    return self.by_name[key]
            candidates = {n.id: n for n in self.by_suffix.get(name, [])}
            if len(candidates) == 1:
                return next(iter(candidates.values()))
        return None


def graph_from_findings(docs: Sequence[Mapping[str, Any]], into: Any = None) -> Any:
    """Add the lineage relations on other tools' findings to a graph.

    With ``into``, resources that already are nodes there (from a scan) are
    reused, so findings extend the scanned graph instead of duplicating it.
    """
    from . import EdgeType
    from .openlineage import _GraphAccumulator

    acc = _GraphAccumulator()
    alias = aliases(docs)
    index = None
    if into is not None:
        acc.graph = into
        index = _NodeIndex(into, alias)

    def node(resource_id: str) -> str:
        resource_id = alias.get(resource_id, resource_id)
        if index is not None:
            found = index.match(resource_id)
            if found is not None:
                return found.id
        kind, name = _split(resource_id)
        return acc.node(name, _node_type(kind), source="paif", paif_id=resource_id)

    for tool, finding in _findings(docs):
        source = node(finding["resource"]["id"])
        for rel in finding.get("related_resources") or []:
            if not isinstance(rel, Mapping):
                continue
            relation, other = rel.get("relation"), rel.get("id", "")
            if relation in ("downstream", "exposure", "contains"):
                acc.edge(source, node(other), EdgeType.Feeds, via=tool)
            elif relation in ("upstream", "part_of"):
                acc.edge(node(other), source, EdgeType.Feeds, via=tool)
    return acc.graph


def _paif_id(node: Any) -> str:
    tags = node.tags or {}
    if tags.get("paif_id"):
        return tags["paif_id"]
    kind = str(node.node_type).rsplit(".", 1)[-1].lower()
    return f"{kind}:{node.name}"


def assess(
    graph: Any,
    docs: Sequence[Mapping[str, Any]],
    *,
    max_depth: int = 3,
    command: Sequence[str] = (),
    inputs: Sequence[str] = (),
) -> PaifDocument:
    from . import BlastRadiusAnalyzer, CriticalityScorer

    doc = PaifDocument(
        TOOL,
        _version(),
        rule_set_version=_version(),
        command=list(command),
        inputs=list(inputs),
        scope=scope_from(mode="snapshot"),
    )
    alias = aliases(docs)
    index = _NodeIndex(graph, alias)
    # One result per graph node: dbt.model:orders and dataset:orders are the
    # same table, so they share one impact (named by the dataset: id).
    by_node: dict[str, dict[str, Any]] = {}
    unmatched: set[str] = set()
    for tool, finding in _findings(docs):
        if tool in (TOOL, "PyTaskWireCheck"):
            continue  # our own earlier output, and the orchestrator's meta-findings
        rid = finding["resource"]["id"]
        node = index.match(rid)
        if node is None:
            unmatched.add(rid)
            continue
        entry = by_node.setdefault(
            node.id,
            {"node": node, "ids": set(), "tools": set(), "rules": set(), "fingerprints": []},
        )
        entry["ids"].add(rid)
        entry["ids"].add(alias.get(rid, rid))
        entry["tools"].add(tool)
        entry["rules"].add(finding.get("rule_id"))
        if finding.get("fingerprint"):
            entry["fingerprints"].append(finding["fingerprint"])

    nodes = {n.id: n for n in graph.nodes()}
    for entry in sorted(by_node.values(), key=lambda e: e["node"].name):
        node = entry["node"]
        ids = sorted(entry["ids"])
        rid = next((i for i in ids if i.startswith("dataset:")), ids[0])
        result = BlastRadiusAnalyzer.analyze(graph, node.id, max_depth=max_depth)
        crit = CriticalityScorer.score_node(graph, node.id)
        blast, criticality = result.blast_radius_score / 100.0, crit.criticality_score / 100.0
        impacted = [
            (nid, distance)
            for distance, ids in enumerate(
                (result.directly_impacted, result.indirectly_impacted, result.tertiary_impacted),
                start=1,
            )
            for nid in ids
        ]
        related = [
            {"id": _paif_id(nodes[nid]), "relation": "downstream", "distance": distance}
            for nid, distance in impacted
            if nid in nodes
        ][:50]
        related += [{"id": other, "relation": "same_as"} for other in ids if other != rid]
        doc.add(
            "BLAST.IMPACT",
            "info",
            "blast_radius",
            rid,
            f"A failure at {node.name} reaches {result.total_impacted} node(s) "
            f"(blast radius {blast:.0%}, criticality {criticality:.0%}); "
            f"{len(entry['fingerprints'])} finding(s) from {', '.join(sorted(entry['tools']))} sit here",
            evidence={
                "node": node.name,
                "blast_radius_score": round(blast, 4),
                "criticality": round(criticality, 4),
                "single_point_of_failure": bool(crit.is_single_point_of_failure),
                "total_impacted": result.total_impacted,
                "critical_paths": result.critical_path_count,
                "downstream_count": crit.downstream_count,
                "findings_here": entry["fingerprints"][:100],
                "tools": sorted(entry["tools"]),
                "resources": ids,
                "rules": sorted(r for r in entry["rules"] if r),
            },
            recommendation="Fix findings here before those on less critical nodes; "
            "the impacted nodes are listed as downstream relations.",
            related=related,
            discriminator="impact",
        )
    for score in CriticalityScorer.get_single_points_of_failure(graph):
        node = nodes.get(score.node_id)
        if node is None:
            continue
        spof_id = next(
            (
                min(e["ids"], key=lambda i: not i.startswith("dataset:"))
                for e in by_node.values()
                if e["node"].id == node.id
            ),
            _paif_id(node),
        )
        doc.add(
            "BLAST.SINGLE_POINT_OF_FAILURE",
            "medium",
            "blast_radius",
            spof_id,
            f"{node.name} is a single point of failure: {score.downstream_count} node(s) depend on it "
            "with no alternative path",
            evidence={
                "criticality": round(score.criticality_score / 100.0, 4),
                "downstream_count": score.downstream_count,
                "upstream_count": score.upstream_count,
            },
            recommendation="Add redundancy, a fallback source, or an alert with a short recovery runbook.",
            discriminator="spof",
        )
    doc.provenance["matched_resources"] = sum(len(e["ids"]) for e in by_node.values())
    doc.provenance["unmatched_resources"] = sorted(unmatched)[:200]
    return doc


def _version() -> str:
    from . import __version__

    return __version__
