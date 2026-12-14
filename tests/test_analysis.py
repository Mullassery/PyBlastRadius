"""End-to-end tests of the real Rust analysis engine via the Python bindings.

Every assertion here is checking output produced by the actual petgraph-
backed Rust implementations in src/analysis/ (blast_radius.rs,
criticality.rs, simulator.rs) through src/python.rs - nothing here is
computed in Python.
"""

import pytest

import pyblastradius as pbr


def test_blast_radius_analyzer_direct_and_indirect_impact(sample_graph):
    graph, ids = sample_graph

    # api-server calls auth-service, which calls postgresql: a postgresql
    # failure reaches auth-service, then api-server.
    result = pbr.BlastRadiusAnalyzer.analyze(graph, ids["postgresql"])

    directly = {graph.get_node(n).name for n in result.directly_impacted}
    indirectly = {graph.get_node(n).name for n in result.indirectly_impacted}

    assert directly == {"auth-service"}
    assert indirectly == {"api-server"}
    assert result.total_impacted == 2
    assert result.blast_radius_score > 0
    assert result.source_node == ids["postgresql"]

    redis = pbr.BlastRadiusAnalyzer.analyze(graph, ids["redis"])
    assert {graph.get_node(n).name for n in redis.directly_impacted} == {"api-server"}


def test_blast_radius_analyzer_caller_failure_reaches_nothing_it_calls(sample_graph):
    """api-server calls the others but nothing calls api-server, so its own
    failure reaches nothing: a "calls" edge means the caller depends on the
    callee, and failures travel from callee to caller. Pinned so a change
    to traversal direction shows up as a test failure.
    """
    graph, ids = sample_graph
    result = pbr.BlastRadiusAnalyzer.analyze(graph, ids["api-server"])
    assert result.total_impacted == 0


def test_blast_radius_follows_data_flow_forward():
    """Feeds/Produces/ExportsTo carry data A -> B, so a failure at A reaches B."""
    graph = pbr.Graph()
    job = graph.add_node(pbr.Node("load_orders", pbr.NodeType.Pipeline))
    table = graph.add_node(pbr.Node("orders", pbr.NodeType.Table))
    dash = graph.add_node(pbr.Node("revenue", pbr.NodeType.Dashboard))
    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, job, table))
    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, table, dash))
    result = pbr.BlastRadiusAnalyzer.analyze(graph, job)
    assert [graph.get_node(n).name for n in result.directly_impacted] == ["orders"]
    assert [graph.get_node(n).name for n in result.indirectly_impacted] == ["revenue"]
    assert graph.impacted(table) == [dash]
    assert graph.impacted_by(table) == [job]
    assert pbr.BlastRadiusAnalyzer.analyze(graph, dash).total_impacted == 0


def test_blast_radius_analyzer_respects_max_depth(sample_graph):
    graph, ids = sample_graph
    result = pbr.BlastRadiusAnalyzer.analyze(graph, ids["postgresql"], max_depth=1)
    # depth=1 reaches auth-service (its direct caller), not api-server
    assert result.total_impacted == 1
    assert result.indirectly_impacted == []


def test_blast_radius_analyzer_rejects_invalid_node_id(sample_graph):
    graph, _ids = sample_graph
    with pytest.raises(ValueError):
        pbr.BlastRadiusAnalyzer.analyze(graph, "not-a-uuid")


def test_criticality_scorer_flags_single_point_of_failure(sample_graph):
    graph, _ids = sample_graph
    scores = pbr.CriticalityScorer.score_all(graph)

    by_name = {s.node_name: s for s in scores}
    assert set(by_name) == {"api-server", "auth-service", "postgresql", "redis"}

    # postgresql is auth-service's only dependency -> a postgresql outage
    # takes auth-service down with no alternative: SPOF.
    assert by_name["postgresql"].is_single_point_of_failure is True
    # api-server depends on two things, so neither alone is its only cause;
    # and nothing depends on api-server.
    assert by_name["redis"].is_single_point_of_failure is False
    assert by_name["auth-service"].is_single_point_of_failure is False
    assert by_name["api-server"].is_single_point_of_failure is False

    # scores come back sorted descending by criticality_score
    ordered = [s.criticality_score for s in scores]
    assert ordered == sorted(ordered, reverse=True)


def test_criticality_scorer_spof_detection_on_branching_topology():
    """Regression test for a false-negative SPOF bug: a node was only
    flagged as a single point of failure if its sole predecessor *also* had
    no other outgoing edges. That misses real SPOFs whenever the
    predecessor branches to other nodes too.

    `sample_graph`'s linear chain (api-server -> auth-service ->
    postgresql) doesn't exercise this: auth-service has exactly one
    outgoing edge, so even the buggy implementation got it right there.
    This fixture adds a genuine branch so the predecessor fans out while
    the node under test still has only one way in.

    Topology (Feeds edges, so failures travel along the arrows):
        root -> a -> leaf   (leaf's only source is a)
        root -> b
        a    -> b           (b has two sources: root and a)
    """
    graph = pbr.Graph()

    root = pbr.Node("root", pbr.NodeType.Service)
    a = pbr.Node("a", pbr.NodeType.Service)
    b = pbr.Node("b", pbr.NodeType.Service)
    leaf = pbr.Node("leaf", pbr.NodeType.Service)

    ids = {
        "root": graph.add_node(root),
        "a": graph.add_node(a),
        "b": graph.add_node(b),
        "leaf": graph.add_node(leaf),
    }

    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, ids["root"], ids["a"]))
    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, ids["root"], ids["b"]))
    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, ids["a"], ids["b"]))
    graph.add_edge(pbr.Edge(pbr.EdgeType.Feeds, ids["a"], ids["leaf"]))

    scores = {s.node_name: s for s in pbr.CriticalityScorer.score_all(graph)}

    # `a` is leaf's only source, even though `a` also feeds `b` -> SPOF.
    assert scores["a"].is_single_point_of_failure is True
    # root is a's only source -> SPOF.
    assert scores["root"].is_single_point_of_failure is True
    # `b` has two sources, so it does not make either one a SPOF; sinks
    # (b, leaf) reach nothing and are never SPOFs.
    assert scores["b"].is_single_point_of_failure is False
    assert scores["leaf"].is_single_point_of_failure is False


def test_criticality_scorer_score_node_matches_score_all(sample_graph):
    graph, ids = sample_graph
    single = pbr.CriticalityScorer.score_node(graph, ids["postgresql"])
    all_scores = {s.node_id: s.criticality_score for s in pbr.CriticalityScorer.score_all(graph)}
    assert single.criticality_score == all_scores[ids["postgresql"]]


def test_simulator_outage_produces_recovery_estimate(sample_graph):
    graph, ids = sample_graph
    result = pbr.Simulator.simulate(graph, ids["postgresql"], pbr.FailureType.Outage)

    assert result.source_node == ids["postgresql"]
    assert result.failure_type
    assert result.estimated_recovery_time_minutes >= 0
    assert result.business_impact_score >= 0
    assert "postgresql" in result.affected_services
    # the outage cascades to its callers
    assert {"auth-service", "api-server"} <= set(result.affected_services)


def test_simulator_different_failure_types_produce_results(sample_graph):
    graph, ids = sample_graph
    for failure_type in (
        pbr.FailureType.Outage,
        pbr.FailureType.Degradation,
        pbr.FailureType.HighLatency,
        pbr.FailureType.HighErrorRate,
        pbr.FailureType.DataQualityIssue,
    ):
        result = pbr.Simulator.simulate(graph, ids["api-server"], failure_type)
        assert result.estimated_impact_nodes >= 1
