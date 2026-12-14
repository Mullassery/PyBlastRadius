"""Graph readers for the other Data Pipeline Reliability & Quality tools.

Each reader turns one tool's machine-readable output into graph nodes and
edges. Every node carries a ``paif_id`` tag with the resource id that tool
uses in its PAIF findings, so ``pyblastradius assess`` can put those
findings on the right node, and so :func:`merge_graphs` can join the same
resource seen by several tools into one node.

=====================  ====================================================
URI                    Reads
=====================  ====================================================
``codeatlas://``       CodeAtlas ``analysis.json``: components, their call
                       relations, the files they own (``symbols=true`` adds
                       functions and function-level calls).
``pydependencycheck://``  ``pydependencycheck scan --format json``: the
                       project, its packages, and the files and Airflow DAGs
                       that import each package (``used_by``).
``pyapicheck://``      ``pyapicheck discover --json``: the API and its
                       endpoints, with auth and sensitive-field tags.
                       ``service=NAME`` joins the API to an existing node
                       of that name (a Kubernetes or OTLP service).
``pyairflowtester://`` ``pyairflowtester scan --dags DIR --format json``:
                       which Airflow tasks run which dbt models.
``dbt://``             dbt ``target/manifest.json``: models, seeds,
                       snapshots, sources and exposures with their lineage,
                       using PyDBTGuard's ids.
``pyperfguard://``     ``pyperfguard run --json`` results: each benchmark,
                       attached to the resource it measures.
=====================  ====================================================

Edges follow PyBlastRadius's failure rule: ``Feeds`` carries data forward
(a failure at the source reaches the target); ``DependsOn`` and ``Calls``
mean the source relies on the target (a failure at the target reaches the
source).

None of these readers check anything; they only map. The checks belong to
the tools that wrote the files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

try:
    from ._core import EdgeType, Graph, NodeType
except ImportError:  # pragma: no cover - extension not built
    EdgeType = Graph = NodeType = None

from .discovery import Discoverer
from .openlineage import _GraphAccumulator


class SourceError(ValueError):
    """A tool output file is missing, unreadable, or not the expected shape."""


def _load_json(path: str | Path, what: str, produced_by: str) -> Any:
    p = Path(path)
    if not p.is_file():
        raise SourceError(f"{what} not found at {p}; produce it with `{produced_by}`")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SourceError(
            f"{what} at {p} is not valid JSON ({exc}); produce it with `{produced_by}`"
        ) from exc
    except OSError as exc:
        raise SourceError(f"cannot read {what} at {p}: {exc}") from exc


def _require(cond: bool, path: str | Path, what: str, detail: str) -> None:
    if not cond:
        raise SourceError(f"{path} is not {what}: {detail}")


def _type_for(paif_id: str) -> Any:
    """Node type for a PAIF resource id."""
    prefix = paif_id.split(":", 1)[0]
    if prefix in ("airflow.dag", "airflow.task", "dbt.snapshot"):
        return NodeType.Pipeline
    if prefix in ("dataset", "dbt.model", "dbt.source", "dbt.seed"):
        return NodeType.Table
    if prefix == "dbt.exposure":
        return NodeType.Dashboard
    if prefix == "pypi.package":
        return NodeType.ExternalService
    return NodeType.Service


def _pypi(name: str) -> str:
    """PEP 503 name, as PyDependencyCheck and PyDeepMesh write it."""
    return "pypi.package:" + re.sub(r"[-_.]+", "-", name).lower()


# --------------------------------------------------------------------------- CodeAtlas


def codeatlas_graph(path: str | Path, *, symbols: bool = False) -> Any:
    """Graph from a CodeAtlas ``analysis.json`` (or the folder holding it)."""
    p = Path(path)
    if p.is_dir():
        p = p / "analysis.json"
    data = _load_json(p, "CodeAtlas analysis", "codeatlas analyze REPO --output DIR")
    _require(
        isinstance(data, dict) and isinstance(data.get("components"), list),
        p,
        "a CodeAtlas analysis",
        "no `components` list",
    )
    acc = _GraphAccumulator()
    repo = str((data.get("metadata") or {}).get("repo_name") or "")
    methods = data.get("methods_index") or {}

    def component(comp: Mapping[str, Any]) -> str:
        name = str(comp.get("name"))
        return acc.node(
            name,
            NodeType.Service,
            source="codeatlas",
            paif_id=f"code.component:{name}",
            repo=repo,
            kind="code_component",
        )

    def file_node(rel: str) -> str:
        return acc.node(
            rel, NodeType.Service, source="codeatlas", paif_id=f"file:{rel}", kind="file"
        )

    def symbol(key: str) -> str | None:
        meta = methods.get(key) or {}
        qualified = meta.get("qualified_name") or key.split("|", 1)[-1]
        if not qualified:
            return None
        node = acc.node(
            qualified,
            NodeType.Service,
            source="codeatlas",
            paif_id=f"code.symbol:{qualified}",
            kind="code_symbol",
        )
        rel = meta.get("file_path") or key.split("|", 1)[0]
        if rel:
            acc.edge(file_node(rel), node, EdgeType.DependsOn)
        return node

    def walk(comps: Iterable[Mapping[str, Any]], relations: Iterable[Mapping[str, Any]]) -> None:
        by_id: dict[str, str] = {}
        for comp in comps:
            if not isinstance(comp, Mapping) or not comp.get("name"):
                continue
            node = component(comp)
            by_id[str(comp.get("component_id"))] = node
            for fm in comp.get("file_methods") or []:
                rel = fm.get("file_path")
                if not rel:
                    continue
                # A file the component owns: breaking the file breaks it.
                acc.edge(node, file_node(rel), EdgeType.DependsOn)
                if symbols:
                    for qualified in fm.get("methods") or []:
                        sym = symbol(f"{rel}|{qualified}")
                        if sym:
                            acc.edge(node, sym, EdgeType.DependsOn)
            walk(comp.get("components") or [], comp.get("components_relations") or [])
        for rel in relations:
            src = by_id.get(str(rel.get("src_id"))) or (
                component({"name": rel["src_name"]}) if rel.get("src_name") else None
            )
            dst = by_id.get(str(rel.get("dst_id"))) or (
                component({"name": rel["dst_name"]}) if rel.get("dst_name") else None
            )
            if src and dst:
                acc.edge(src, dst, EdgeType.Calls)
            if symbols:
                for call in rel.get("all_edges") or []:
                    a, b = symbol(str(call.get("source", ""))), symbol(str(call.get("target", "")))
                    if a and b:
                        acc.edge(a, b, EdgeType.Calls)

    walk(data["components"], data.get("components_relations") or [])
    return acc.graph


# --------------------------------------------------------------------------- PyDependencyCheck


def pydependencycheck_graph(path: str | Path, *, dev: bool = False) -> Any:
    """Graph from ``pydependencycheck scan --format json``."""
    data = _load_json(
        path, "PyDependencyCheck scan", "pydependencycheck scan PATH --format json --output FILE"
    )
    _require(
        isinstance(data, dict) and isinstance(data.get("dependencies"), list),
        path,
        "a PyDependencyCheck JSON scan",
        "no `dependencies` list",
    )
    project = data.get("project") or {}
    _require(
        bool(project.get("name")),
        path,
        "a PyDependencyCheck 1.1+ JSON scan",
        "no `project` block; upgrade pydependencycheck (format 1.1 adds project and used_by)",
    )
    acc = _GraphAccumulator()
    proj = acc.node(
        str(project["name"]),
        NodeType.Service,
        source="pydependencycheck",
        paif_id=f"python.project:{project['name']}",
        kind="python_project",
    )
    for dep in data["dependencies"]:
        name = dep.get("name")
        if not name or (dep.get("dev") and not dev):
            continue
        pid = _pypi(str(name))
        pkg = acc.node(
            pid.split(":", 1)[1],
            NodeType.ExternalService,
            source="pydependencycheck",
            paif_id=pid,
            kind="pypi_package",
            version=str(dep.get("version") or ""),
            direct=str(bool(dep.get("direct"))).lower(),
        )
        acc.edge(proj, pkg, EdgeType.DependsOn)
        used = dep.get("used_by") or {}
        for rel in used.get("files") or []:
            f = acc.node(
                rel,
                NodeType.Service,
                source="pydependencycheck",
                paif_id=f"file:{rel}",
                kind="file",
            )
            acc.edge(f, pkg, EdgeType.DependsOn)
        for dag in used.get("dags") or []:
            d = acc.node(
                dag, NodeType.Pipeline, source="pydependencycheck", paif_id=f"airflow.dag:{dag}"
            )
            acc.edge(d, pkg, EdgeType.DependsOn)
    return acc.graph


# --------------------------------------------------------------------------- PyAPICheck


def pyapicheck_graph(path: str | Path, *, service: str | None = None) -> Any:
    """Graph from ``pyapicheck discover --json``."""
    data = _load_json(path, "PyAPICheck inventory", "pyapicheck discover SPEC --json > FILE")
    _require(
        isinstance(data, dict) and isinstance(data.get("endpoints"), list),
        path,
        "a PyAPICheck inventory",
        "no `endpoints` list",
    )
    acc = _GraphAccumulator()
    title = str(data.get("title") or data.get("source") or "unknown")
    tags = {
        "paif_id": f"api:{title}",
        "kind": "api",
        "api_version": str(data.get("api_version") or ""),
    }
    # service=NAME names the API node after an existing service, so it joins
    # the Kubernetes/OTLP node of that name when graphs are merged.
    api = acc.node(service or title, NodeType.Service, source="pyapicheck", **tags)
    for ep in data["endpoints"]:
        method, ep_path = str(ep.get("method", "")).upper(), str(ep.get("path", ""))
        if not method or not ep_path:
            continue
        risk = ep.get("risk") or {}
        node = acc.node(
            f"{method} {ep_path}",
            NodeType.Service,
            source="pyapicheck",
            paif_id=f"api.endpoint:{method} {ep_path}",
            kind="api_endpoint",
            authenticated=str(bool(ep.get("authenticated"))).lower(),
            sensitive_fields=str(len(ep.get("sensitive_fields") or [])),
            risk=str(risk.get("level") or ""),
        )
        acc.edge(api, node, EdgeType.DependsOn)
    return acc.graph


# --------------------------------------------------------------------------- PyAirflowTester


_BUILDS = {"run", "build", "seed", "snapshot"}


def pyairflowtester_graph(path: str | Path) -> Any:
    """Graph from ``pyairflowtester scan --dags DIR --dbt DBT_PROJECT --format json``."""
    data = _load_json(
        path,
        "PyAirflowTester report",
        "pyairflowtester scan --dags DIR --dbt DBT_PROJECT --format json --output FILE",
    )
    _require(isinstance(data, dict), path, "a PyAirflowTester JSON report", "not a JSON object")
    _require(
        "dbt_tasks" in data,
        path,
        "a PyAirflowTester report with dbt wiring",
        "no `dbt_tasks`; rerun with --dags, --dbt and --format json",
    )
    acc = _GraphAccumulator()
    for task in data.get("dbt_tasks") or []:
        dag_id, task_id = task.get("dag_id"), task.get("task_id")
        if not dag_id or not task_id:
            continue
        dag = acc.node(
            dag_id, NodeType.Pipeline, source="pyairflowtester", paif_id=f"airflow.dag:{dag_id}"
        )
        # Named like the Rust Airflow discoverer's task nodes (dag.task) so
        # airflow:// scans and this report merge.
        tnode = acc.node(
            f"{dag_id}.{task_id}",
            NodeType.Pipeline,
            source="pyairflowtester",
            paif_id=f"airflow.task:{dag_id}.{task_id}",
            dbt_verbs=",".join(task.get("verbs") or []),
            dbt_selectors=" ".join(task.get("selectors") or []),
            unresolved=",".join(task.get("unresolved") or []),
        )
        # Both ways: a failed task fails the DAG run, and a DAG that does not
        # import or schedule runs none of its tasks (as airflow:// models it).
        acc.edge(dag, tnode, EdgeType.DependsOn)
        acc.edge(dag, tnode, EdgeType.Feeds)
        verbs = set(task.get("verbs") or [])
        for rid in task.get("nodes") or []:
            model = acc.node(
                rid.split(":", 1)[1], _type_for(rid), source="pyairflowtester", paif_id=rid
            )
            if verbs & _BUILDS:
                acc.edge(tnode, model, EdgeType.Feeds)  # the task builds the model
            if "test" in verbs:
                acc.edge(tnode, model, EdgeType.DependsOn)  # the task reads it
    return acc.graph


# --------------------------------------------------------------------------- dbt


def dbt_resource_id(unique_id: str, node: Mapping[str, Any] | None = None) -> str:
    """PAIF id of a dbt node, the same as PyDBTGuard's and PyAirflowTester's."""
    parts = unique_id.split(".")
    if parts[0] == "source":
        return "dbt.source:" + ".".join(parts[-2:])
    name = (node or {}).get("name") or parts[-1]
    return f"dbt.{parts[0]}:{name}"


_DBT_KINDS = {"model", "seed", "snapshot", "source", "exposure"}


def dbt_graph(path: str | Path) -> Any:
    """Graph from dbt ``target/manifest.json`` (or the project / target folder)."""
    p = Path(path)
    for candidate in (p, p / "manifest.json", p / "target" / "manifest.json"):
        if candidate.is_file():
            p = candidate
            break
    data = _load_json(p, "dbt manifest", "dbt compile (or dbt parse) in the dbt project")
    _require(isinstance(data, dict) and "nodes" in data, p, "a dbt manifest", "no `nodes`")
    acc = _GraphAccumulator()
    nodes: dict[str, Mapping[str, Any]] = {
        uid: node
        for section in ("nodes", "sources", "exposures")
        for uid, node in (data.get(section) or {}).items()
        if uid.split(".", 1)[0] in _DBT_KINDS
    }

    def add(uid: str, node: Mapping[str, Any]) -> str:
        rid = dbt_resource_id(uid, node)
        owner = node.get("owner") if isinstance(node.get("owner"), dict) else {}
        return acc.node(
            rid.split(":", 1)[1],
            _type_for(rid),
            source="dbt",
            paif_id=rid,
            dbt_unique_id=uid,
            owner=str(owner.get("name") or ""),
            materialized=str((node.get("config") or {}).get("materialized") or ""),
        )

    ids = {uid: add(uid, node) for uid, node in nodes.items()}
    parents = data.get("parent_map") or {}
    if not parents:
        parents = {
            uid: (node.get("depends_on") or {}).get("nodes") or [] for uid, node in nodes.items()
        }
    for child, ups in parents.items():
        if child not in ids:
            continue
        for parent in ups:
            if parent in ids:
                acc.edge(ids[parent], ids[child], EdgeType.Feeds)
    return acc.graph


# --------------------------------------------------------------------------- PyPerfGuard


def pyperfguard_graph(path: str | Path) -> Any:
    """Graph from ``pyperfguard run --json`` (one result or a list)."""
    data = _load_json(path, "PyPerfGuard results", "pyperfguard run --json > FILE")
    results = data if isinstance(data, list) else [data]
    _require(
        all(
            isinstance(r, dict) and r.get("tool", {}).get("name") == "pyperfguard" for r in results
        ),
        path,
        "PyPerfGuard results",
        "expected objects with tool.name == 'pyperfguard'",
    )
    acc = _GraphAccumulator()
    for r in results:
        bid = r.get("benchmark_id")
        if not bid:
            continue
        bench = acc.node(
            bid,
            NodeType.Service,
            source="pyperfguard",
            paif_id=f"benchmark:{bid}",
            kind="benchmark",
            status=str(r.get("status") or ""),
        )
        resource = r.get("resource")
        if resource:
            target = acc.node(
                resource.split(":", 1)[1],
                _type_for(resource),
                source="pyperfguard",
                paif_id=resource,
            )
            # A regression the benchmark measures is a failure of the resource.
            acc.edge(target, bench, EdgeType.DependsOn)
    return acc.graph


# --------------------------------------------------------------------------- merging


def _paif(node: Mapping[str, Any]) -> str | None:
    return ((node.get("properties") or {}).get("tags") or {}).get("paif_id") or None


def _name_key(node: Mapping[str, Any]) -> str:
    return f"{node.get('node_type')}:{node.get('name')}"


def merge_graphs(graphs: Iterable[Any]) -> Any:
    """Merge graphs, joining nodes that are the same resource.

    Two nodes are the same when they have the same ``paif_id`` tag, or the
    same type and name while at least one of them has no ``paif_id`` (the
    Rust discoverers name nodes but do not tag them). Two nodes with
    different ``paif_id`` tags are never joined. Tags are combined (the
    first graph wins on a conflict), ``discovered_via`` lists every source,
    and duplicate edges collapse to one.
    """
    if Graph is None:  # pragma: no cover
        raise RuntimeError("PyBlastRadius's compiled bindings are not available")
    nodes: list[dict[str, Any]] = []
    by_paif: dict[str, int] = {}
    by_name: dict[str, list[int]] = {}
    remap: dict[str, str] = {}  # node uuid -> kept node uuid
    pending_edges: list[dict[str, Any]] = []
    for graph in graphs:
        doc = json.loads(graph.to_json())
        for node in doc.get("nodes") or []:
            pid = _paif(node)
            hit = by_paif.get(pid) if pid else None
            if hit is None:
                for i in by_name.get(_name_key(node), []):
                    if pid is None or _paif(nodes[i]) is None:
                        hit = i
                        break
            if hit is None:
                hit = len(nodes)
                nodes.append(node)
                remap[node["id"]] = node["id"]
            else:
                keep = nodes[hit]
                remap[node["id"]] = keep["id"]
                props, kprops = node.get("properties") or {}, keep.setdefault("properties", {})
                ktags = kprops.setdefault("tags", {})
                for k, v in (props.get("tags") or {}).items():
                    if k == "discovered_via" and ktags.get(k):
                        if v not in ktags[k].split(","):
                            ktags[k] = f"{ktags[k]},{v}"
                    else:
                        ktags.setdefault(k, v)
                via = kprops.setdefault("discovered_via", [])
                via.extend(x for x in props.get("discovered_via") or [] if x not in via)
                kprops["confidence"] = max(kprops.get("confidence", 0), props.get("confidence", 0))
            kept = nodes[hit]
            if _paif(kept):
                by_paif.setdefault(_paif(kept), hit)
            for key in {_name_key(kept), _name_key(node)}:
                if hit not in by_name.setdefault(key, []):
                    by_name[key].append(hit)
        pending_edges.extend(doc.get("edges") or [])
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for edge in pending_edges:
        src, tgt = remap.get(edge["source"]), remap.get(edge["target"])
        if not src or not tgt or src == tgt:
            continue
        edges.setdefault((src, tgt, edge.get("edge_type")), {**edge, "source": src, "target": tgt})
    return Graph.from_json(json.dumps({"nodes": nodes, "edges": list(edges.values())}))


# --------------------------------------------------------------------------- discoverers


class _FileDiscoverer(Discoverer):
    def __init__(self, fn: Any, path: str, **kwargs: Any) -> None:
        self.fn, self.path, self.kwargs = fn, path, kwargs

    def discover(self) -> Any:
        return self.fn(self.path, **self.kwargs)


def _flag(params: Mapping[str, str], key: str) -> bool:
    return str(params.get(key, "false")).lower() in ("1", "true", "yes")


def discoverer_for(scheme: str, params: Mapping[str, str]) -> Discoverer | None:
    """The discoverer for a family scheme, or None if the scheme is not one."""

    def need(key: str) -> str:
        if not params.get(key):
            raise ValueError(f"{scheme}:// needs {key}=PATH (e.g. {scheme}://{key}=/path/to/file)")
        return params[key]

    if scheme == "codeatlas":
        return _FileDiscoverer(codeatlas_graph, need("analysis"), symbols=_flag(params, "symbols"))
    if scheme == "pydependencycheck":
        return _FileDiscoverer(pydependencycheck_graph, need("scan"), dev=_flag(params, "dev"))
    if scheme == "pyapicheck":
        return _FileDiscoverer(pyapicheck_graph, need("inventory"), service=params.get("service"))
    if scheme == "pyairflowtester":
        return _FileDiscoverer(pyairflowtester_graph, need("report"))
    if scheme == "dbt":
        return _FileDiscoverer(dbt_graph, need("manifest"))
    if scheme == "pyperfguard":
        return _FileDiscoverer(pyperfguard_graph, need("results"))
    return None


FAMILY_SCHEMES = (
    "codeatlas",
    "pydependencycheck",
    "pyapicheck",
    "pyairflowtester",
    "dbt",
    "pyperfguard",
)

__all__ = [
    "FAMILY_SCHEMES",
    "SourceError",
    "codeatlas_graph",
    "dbt_graph",
    "dbt_resource_id",
    "discoverer_for",
    "merge_graphs",
    "pyairflowtester_graph",
    "pyapicheck_graph",
    "pydependencycheck_graph",
    "pyperfguard_graph",
]
