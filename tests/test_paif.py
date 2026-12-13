"""PAIF in and out: lineage from other tools' findings, impact of each finding."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

import pyblastradius as pbr
from pyblastradius.cli import cli
from pyblastradius.paif_bridge import (
    FindingsError,
    aliases,
    assess,
    graph_from_findings,
    load_findings,
)

SCHEMA = json.loads((Path(__file__).parent / "paif-1.0.schema.json").read_text())


def _finding(tool_rule, rid, related=(), fp="sha256:" + "0" * 64):
    return {
        "rule_id": tool_rule,
        "severity": "high",
        "category": "data_quality",
        "resource": {"id": rid, "type": rid.split(":")[0], "name": rid.split(":", 1)[1]},
        "message": "m",
        "fingerprint": fp,
        "related_resources": list(related),
    }


def _doc(tool, findings):
    return {"paif_version": "1.0", "tool": {"name": tool, "version": "1"}, "findings": findings}


DBT = _doc(
    "PyDBTGuard",
    [
        _finding(
            "DBT.TEST.DANGEROUS",
            "dbt.model:stg_orders",
            [
                {"id": "dataset:stg_orders", "relation": "same_as"},
                {"id": "dbt.model:orders", "relation": "downstream", "distance": 1},
                {"id": "dbt.exposure:revenue", "relation": "exposure", "distance": 2},
            ],
        ),
        _finding(
            "DBT.MODEL.X",
            "dbt.model:orders",
            [
                {"id": "dataset:orders", "relation": "same_as"},
                {"id": "dbt.exposure:revenue", "relation": "exposure"},
            ],
        ),
    ],
)
SG = _doc("StatGuardian", [_finding("SG.COUNT.MISMATCH", "dataset:stg_orders")])


def _validate(doc):
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(doc, SCHEMA)


def test_lineage_from_findings_merges_same_as_names():
    graph = graph_from_findings([DBT, SG])
    names = sorted(n.name for n in graph.nodes())
    # dbt.model:stg_orders and dataset:stg_orders are one node
    assert names == ["orders", "revenue", "stg_orders"]
    assert graph.edge_count() == 3
    assert aliases([DBT])["dbt.model:stg_orders"] == "dataset:stg_orders"


def test_assess_reports_one_impact_per_node_across_tools():
    graph = graph_from_findings([DBT, SG])
    doc = assess(graph, [DBT, SG]).to_dict()
    _validate(doc)
    impacts = {f["resource"]["id"]: f for f in doc["findings"] if f["rule_id"] == "BLAST.IMPACT"}
    stg = impacts["dataset:stg_orders"]
    assert stg["evidence"]["tools"] == ["PyDBTGuard", "StatGuardian"]
    assert stg["evidence"]["total_impacted"] == 2
    assert 0 < stg["evidence"]["blast_radius_score"] <= 1
    assert 0 < stg["evidence"]["criticality"] <= 1
    downstream = {r["id"] for r in stg["related_resources"] if r["relation"] == "downstream"}
    assert downstream == {"dataset:orders", "dbt.exposure:revenue"}
    assert {"id": "dbt.model:stg_orders", "relation": "same_as"} in stg["related_resources"]
    # impact is evidence, never a verdict on other tools' findings
    assert all(f["severity"] == "info" for f in doc["findings"])


def test_assess_reuses_scanned_nodes(tmp_path):
    base = pbr.Graph()
    dag = base.add_node(pbr.Node("orders_daily", pbr.NodeType.Pipeline))
    task = base.add_node(pbr.Node("orders_daily.load", pbr.NodeType.Pipeline))
    base.add_edge(pbr.Edge(pbr.EdgeType.Feeds, dag, task))
    afw = _doc("PyAirflowTester", [_finding("AIRFLOW.AFW016", "airflow.dag:orders_daily")])
    graph = graph_from_findings([afw], into=base)
    assert graph.node_count() == 2  # no duplicate orders_daily node
    doc = assess(graph, [afw]).to_dict()
    impact = next(f for f in doc["findings"] if f["rule_id"] == "BLAST.IMPACT")
    assert impact["evidence"]["total_impacted"] == 1


def test_load_findings_errors_are_descriptive(tmp_path):
    bad = tmp_path / "bad.paif.json"
    bad.write_text("{not json")
    with pytest.raises(FindingsError, match=r"bad\.paif\.json: not readable JSON"):
        load_findings([str(bad)])
    other = tmp_path / "other.json"
    other.write_text("[]")
    with pytest.raises(FindingsError, match="no 'findings' list"):
        load_findings([str(other)])
    (tmp_path / "empty").mkdir()
    with pytest.raises(FindingsError, match="contains no"):
        load_findings([str(tmp_path / "empty")])


def test_cli_assess_and_paif_discovery(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "dbt.paif.json").write_text(json.dumps(DBT))
    (inbox / "sg.paif.json").write_text(json.dumps(SG))
    out = tmp_path / "blast.paif.json"
    runner = CliRunner()
    result = runner.invoke(cli, ["assess", "--findings", str(inbox), "--output", str(out)])
    assert result.exit_code == 0, result.output
    doc = json.loads(out.read_text())
    _validate(doc)
    assert doc["tool"]["name"] == "PyBlastRadius"
    stg = next(f for f in doc["findings"] if f["resource"]["id"] == "dataset:stg_orders")
    # stg_orders is the only input of orders: a single point of failure for it
    assert stg["evidence"]["sole_input_of"] == ["dataset:orders"]
    assert stg["evidence"]["single_point_of_failure"] is True
    assert "only input of 1" in stg["message"]
    assert all(f["rule_id"] == "BLAST.IMPACT" for f in doc["findings"])
    assert (
        runner.invoke(
            cli, ["assess", "--findings", str(inbox), "--output", str(out), "--fail-on", "info"]
        ).exit_code
        == 1
    )

    missing = runner.invoke(cli, ["assess", "--findings", str(tmp_path / "nope.json")])
    assert missing.exit_code == 2
    assert "no such file" in missing.output

    graph_out = tmp_path / "g.json"
    scanned = runner.invoke(cli, ["scan", f"paif://path={inbox}", "-o", str(graph_out)])
    assert scanned.exit_code == 0, scanned.output
    assert len(json.loads(graph_out.read_text())["nodes"]) == 3


def test_scores_are_presented_on_a_0_to_1_scale(tmp_path):
    graph = graph_from_findings([DBT])
    path = tmp_path / "g.json"
    path.write_text(graph.to_json())
    result = CliRunner().invoke(cli, ["criticality", str(path), "--format", "json"])
    assert result.exit_code == 0, result.output
    assert all(0 <= s["score"] <= 1 for s in json.loads(result.output))
    stg = graph.find_node_by_name("stg_orders")
    raw = pbr.BlastRadiusAnalyzer.analyze(graph, stg.id).blast_radius_score
    assert raw > 1  # engine scale is 0-100: two impacted nodes are not "0.1%"
