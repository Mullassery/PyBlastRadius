"""Readers for the other family tools' outputs, against their real output.

The fixtures in tests/fixtures/family were produced by the tools themselves
(CodeAtlas analyze, pydependencycheck scan --format json, pyapicheck
discover --json, pyairflowtester scan --dags --dbt --format json, dbt's
manifest.json, pyperfguard run --json), with local paths scrubbed.
"""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

import pyblastradius as pbr
from pyblastradius.cli import cli
from pyblastradius.family_sources import (
    SourceError,
    codeatlas_graph,
    dbt_graph,
    merge_graphs,
    pyairflowtester_graph,
    pyapicheck_graph,
    pydependencycheck_graph,
    pyperfguard_graph,
)

FIX = Path(__file__).parent / "fixtures" / "family"


def _by_paif(graph):
    return {n.tags.get("paif_id"): n for n in graph.nodes() if n.tags.get("paif_id")}


def _impact(graph, node):
    r = pbr.BlastRadiusAnalyzer.analyze(graph, node.id, max_depth=5)
    ids = [*r.directly_impacted, *r.indirectly_impacted, *r.tertiary_impacted]
    return {graph.get_node(i).tags.get("paif_id") or graph.get_node(i).name for i in ids}


def test_dbt_manifest_uses_pydbtguard_ids_and_lineage():
    g = dbt_graph(FIX / "manifest.json")
    ids = _by_paif(g)
    assert {
        "dbt.model:orders",
        "dbt.source:raw.raw_orders",
        "dbt.exposure:orders_dashboard",
    } <= set(ids)
    assert ids["dbt.exposure:orders_dashboard"].node_type == pbr.NodeType.Dashboard
    # a source failure flows to staging, marts, then the dashboard
    assert {"dbt.model:stg_orders", "dbt.model:orders", "dbt.exposure:orders_dashboard"} <= _impact(
        g, ids["dbt.source:raw.raw_orders"]
    )


def test_pyairflowtester_tasks_build_and_test_models():
    g = pyairflowtester_graph(FIX / "pyairflowtester.json")
    ids = _by_paif(g)
    run, test = ids["airflow.task:orders_daily.dbt"], ids["airflow.task:orders_daily.dbt_test"]
    assert run.name == "orders_daily.dbt"  # same name as the airflow:// discoverer's task node
    # the run task builds the models; a failing build reaches them
    assert {"dbt.model:stg_orders", "dbt.model:orders"} <= _impact(g, run)
    # the test task reads orders: a broken model reaches the test task
    assert "airflow.task:orders_daily.dbt_test" in _impact(g, ids["dbt.model:orders"])
    assert "airflow.dag:orders_daily" in _impact(g, test)


def test_pydependencycheck_packages_reach_files_and_dags():
    g = pydependencycheck_graph(FIX / "pydependencycheck.json")
    ids = _by_paif(g)
    assert "python.project:depproj" in ids
    reached = _impact(g, ids["pypi.package:pyyaml"])
    assert {"airflow.dag:orders_daily", "file:dags/orders.py", "python.project:depproj"} <= reached


def test_pydependencycheck_needs_format_1_1(tmp_path):
    old = json.loads((FIX / "pydependencycheck.json").read_text())
    old.pop("project")
    p = tmp_path / "old.json"
    p.write_text(json.dumps(old))
    with pytest.raises(SourceError, match="upgrade pydependencycheck"):
        pydependencycheck_graph(p)


def test_codeatlas_component_calls_and_files():
    g = codeatlas_graph(FIX / "codeatlas.json")
    ids = _by_paif(g)
    # dags calls lib: a failure in lib reaches dags
    assert "code.component:dags" in _impact(g, ids["code.component:lib"])
    assert "code.component:dags" in _impact(g, ids["file:dags/job.py"])
    assert not any(k.startswith("code.symbol:") for k in ids)

    sym = codeatlas_graph(FIX / "codeatlas.json", symbols=True)
    sids = _by_paif(sym)
    assert "code.symbol:dags.job.run" in _impact(sym, sids["code.symbol:lib.util.load"])


def test_pyapicheck_endpoints_and_service_join():
    g = pyapicheck_graph(FIX / "pyapicheck.json", service="orders-api")
    ids = _by_paif(g)
    api = ids["api:Commerce API"]
    assert api.name == "orders-api"
    ep = ids["api.endpoint:POST /api/v1/customers"]
    assert ep.tags["authenticated"] == "true"
    assert int(ep.tags["sensitive_fields"]) > 0
    assert "api:Commerce API" in _impact(g, ep)

    # joins a discovered service of the same name
    svc = pbr.Graph()
    svc.add_node(pbr.Node("orders-api", pbr.NodeType.Service))
    merged = merge_graphs([svc, g])
    assert sum(1 for n in merged.nodes() if n.name == "orders-api") == 1


def test_pyperfguard_benchmark_attaches_to_its_resource():
    g = pyperfguard_graph(FIX / "pyperfguard.json")
    ids = _by_paif(g)
    assert "airflow.dag:orders_daily" in _impact(g, ids["benchmark:example-sleep"])


def test_merge_joins_the_same_resource_across_tools():
    graphs = [
        dbt_graph(FIX / "manifest.json"),
        pyairflowtester_graph(FIX / "pyairflowtester.json"),
        pydependencycheck_graph(FIX / "pydependencycheck.json"),
        pyperfguard_graph(FIX / "pyperfguard.json"),
    ]
    g = merge_graphs(graphs)
    paif = [n.tags.get("paif_id") for n in g.nodes() if n.tags.get("paif_id")]
    assert len(paif) == len(set(paif)), "one node per resource"
    ids = _by_paif(g)
    assert set(ids["dbt.model:orders"].tags["discovered_via"].split(",")) == {
        "dbt",
        "pyairflowtester",
    }
    # a broken package reaches the DAG that imports it and the models it builds
    assert {"airflow.dag:orders_daily", "dbt.model:orders"} <= _impact(
        g, ids["pypi.package:pyyaml"]
    )


def test_merge_never_joins_different_paif_ids():
    a, b = pbr.Graph(), pbr.Graph()
    n1 = pbr.Node("orders", pbr.NodeType.Table)
    n1.add_tag("paif_id", "dbt.model:orders")
    n2 = pbr.Node("orders", pbr.NodeType.Table)
    n2.add_tag("paif_id", "dataset:orders")
    a.add_node(n1)
    b.add_node(n2)
    assert merge_graphs([a, b]).node_count() == 2


def test_missing_and_wrong_files_are_descriptive(tmp_path):
    with pytest.raises(SourceError, match="pyperfguard run --json"):
        pyperfguard_graph(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    with pytest.raises(SourceError, match="no `components` list"):
        codeatlas_graph(bad)
    with pytest.raises(SourceError, match="no `dbt_tasks`"):
        pyairflowtester_graph(bad)


def test_scan_merges_family_sources(tmp_path):
    out = tmp_path / "g.json"
    result = CliRunner().invoke(
        cli,
        [
            "scan",
            f"dbt://manifest={FIX / 'manifest.json'}",
            f"pyairflowtester://report={FIX / 'pyairflowtester.json'}",
            f"pydependencycheck://scan={FIX / 'pydependencycheck.json'}",
            f"codeatlas://analysis={FIX / 'codeatlas.json'}",
            f"pyapicheck://inventory={FIX / 'pyapicheck.json'}",
            f"pyperfguard://results={FIX / 'pyperfguard.json'}",
            "--output",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    g = pbr.Graph.from_json(out.read_text())
    assert g.node_count() > 20


def test_scan_exits_2_when_a_family_source_is_missing(tmp_path):
    out = tmp_path / "g.json"
    result = CliRunner().invoke(
        cli,
        ["scan", f"dbt://manifest={FIX / 'manifest.json'}", "codeatlas://", "--output", str(out)],
    )
    assert result.exit_code == 2, result.output
    assert "needs analysis=PATH" in result.output
    assert out.exists()
