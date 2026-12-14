use crate::error::Result;
use crate::graph::node::NodeId;
use crate::graph::Graph;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CriticalityScore {
    pub node_id: NodeId,
    pub node_name: String,
    pub criticality_score: f32, // 0-100
    pub downstream_count: usize,
    pub upstream_count: usize,
    pub is_single_point_of_failure: bool,
}

pub struct CriticalityScorer;

impl CriticalityScorer {
    pub fn score_all(graph: &Graph) -> Result<Vec<CriticalityScore>> {
        let mut scores = Vec::new();

        for node in graph.nodes() {
            let downstream = graph.get_impacted(&node.id)?.len();
            let upstream = graph.get_impacted_by(&node.id)?.len();

            let is_single_point_of_failure = Self::is_single_point_of_failure(graph, node.id)?;

            // Criticality formula:
            // (downstream_count × 0.4) + (node_criticality × 0.3) + (recovery_complexity × 0.2) + (business_exposure × 0.1)
            let downstream_score = (downstream as f32 / 10.0).min(1.0) * 0.4 * 100.0;
            let criticality_score = node.properties.criticality * 0.3 * 100.0;
            let recovery_score =
                (node.properties.recovery_time_minutes as f32 / 60.0).min(1.0) * 0.2 * 100.0;
            let business_score = node.properties.business_exposure * 0.1 * 100.0;

            // Each weighted component above is already scaled onto the 0-100
            // axis (e.g. criticality_score maxes at 0.3 * 100 = 30), so their
            // sum already lands in 0-100. Dividing by 100 again was
            // collapsing the documented 0-100 scale down to ~0-1.
            let total = downstream_score + criticality_score + recovery_score + business_score;

            scores.push(CriticalityScore {
                node_id: node.id,
                node_name: node.name.clone(),
                criticality_score: total,
                downstream_count: downstream,
                upstream_count: upstream,
                is_single_point_of_failure,
            });
        }

        // Sort by criticality descending
        scores.sort_by(|a, b| {
            b.criticality_score
                .partial_cmp(&a.criticality_score)
                .unwrap()
        });

        Ok(scores)
    }

    pub fn score_node(graph: &Graph, node_id: NodeId) -> Result<CriticalityScore> {
        let node = graph
            .get_node(&node_id)
            .ok_or_else(|| crate::error::Error::not_found("Node not found"))?;

        let downstream = graph.get_impacted(&node_id)?.len();
        let upstream = graph.get_impacted_by(&node_id)?.len();
        let is_single_point_of_failure = Self::is_single_point_of_failure(graph, node_id)?;

        let downstream_score = (downstream as f32 / 10.0).min(1.0) * 0.4 * 100.0;
        let criticality_score = node.properties.criticality * 0.3 * 100.0;
        let recovery_score =
            (node.properties.recovery_time_minutes as f32 / 60.0).min(1.0) * 0.2 * 100.0;
        let business_score = node.properties.business_exposure * 0.1 * 100.0;

        // See score_all(): components are already on the 0-100 scale, so no
        // further division is needed here.
        let total = downstream_score + criticality_score + recovery_score + business_score;

        Ok(CriticalityScore {
            node_id,
            node_name: node.name.clone(),
            criticality_score: total,
            downstream_count: downstream,
            upstream_count: upstream,
            is_single_point_of_failure,
        })
    }

    fn is_single_point_of_failure(graph: &Graph, node_id: NodeId) -> Result<bool> {
        // A node is a single point of failure when it is the only thing whose
        // failure reaches some other node, over a critical edge with no
        // fallback: that dependent has no alternative, so losing this node
        // takes it down. Directions follow failure flow (see
        // `Graph::get_impacted`): `api --Queries--> db` makes db the SPOF for
        // api; `job --Feeds--> table` makes job the SPOF for table.
        //
        // A dependent reached from several nodes (a table fed by two jobs)
        // has a redundant way in, so none of its sources is a SPOF for it.
        // A node that fans out to many dependents is a SPOF as soon as one of
        // them relies on it alone.
        for dependent in graph.get_impacted(&node_id)? {
            if graph.get_impacted_by(&dependent)?.len() != 1 {
                continue;
            }
            if graph
                .get_impact_edges(&node_id, &dependent)
                .iter()
                .any(|e| e.properties.is_critical && !e.properties.has_fallback)
            {
                return Ok(true);
            }
        }
        Ok(false)
    }

    pub fn get_critical_nodes(graph: &Graph, threshold: f32) -> Result<Vec<CriticalityScore>> {
        let scores = Self::score_all(graph)?;
        Ok(scores
            .into_iter()
            .filter(|s| s.criticality_score >= threshold * 100.0)
            .collect())
    }

    pub fn get_single_points_of_failure(graph: &Graph) -> Result<Vec<CriticalityScore>> {
        let scores = Self::score_all(graph)?;
        Ok(scores
            .into_iter()
            .filter(|s| s.is_single_point_of_failure)
            .collect())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::graph::{Edge, EdgeType, Graph, Node};

    #[test]
    fn test_criticality_scoring() {
        let mut graph = Graph::new();

        let api = graph
            .add_node(Node::service("api").with_criticality(0.9))
            .unwrap();
        let db = graph
            .add_node(Node::database("db").with_criticality(0.95))
            .unwrap();

        graph
            .add_edge(Edge::new(EdgeType::Queries, api, db))
            .unwrap();

        let scores = CriticalityScorer::score_all(&graph).unwrap();
        assert_eq!(scores.len(), 2);

        // DB should have higher criticality
        assert!(scores[0].criticality_score > 0.0);
    }

    #[test]
    fn test_single_point_of_failure() {
        let mut graph = Graph::new();

        let api = graph.add_node(Node::service("api")).unwrap();
        let db = graph.add_node(Node::database("db")).unwrap();
        let cache = graph.add_node(Node::service("cache")).unwrap();

        // The orders table is fed only by the db; the cache is fed by both
        // the db and the api, so it has a second way in.
        let orders = graph.add_node(Node::service("orders")).unwrap();
        graph
            .add_edge(Edge::new(EdgeType::Feeds, db, orders))
            .unwrap();
        graph
            .add_edge(Edge::new(EdgeType::Feeds, db, cache))
            .unwrap();
        graph
            .add_edge(Edge::new(EdgeType::Feeds, api, cache))
            .unwrap();

        // db is the only feed of orders -> SPOF. api only feeds the cache,
        // which the db feeds too -> not a SPOF. Sinks are never SPOFs.
        let db_score = CriticalityScorer::score_node(&graph, db).unwrap();
        assert!(db_score.is_single_point_of_failure);
        let api_score = CriticalityScorer::score_node(&graph, api).unwrap();
        assert!(!api_score.is_single_point_of_failure);
        let orders_score = CriticalityScorer::score_node(&graph, orders).unwrap();
        assert!(!orders_score.is_single_point_of_failure);

        // A dependency edge points the other way: api queries db, so the
        // db's failure is the one thing that reaches api -> db is the SPOF.
        let mut dep = Graph::new();
        let api2 = dep.add_node(Node::service("api")).unwrap();
        let db2 = dep.add_node(Node::database("db")).unwrap();
        dep.add_edge(Edge::new(EdgeType::Queries, api2, db2))
            .unwrap();
        assert!(
            CriticalityScorer::score_node(&dep, db2)
                .unwrap()
                .is_single_point_of_failure
        );
        assert!(
            !CriticalityScorer::score_node(&dep, api2)
                .unwrap()
                .is_single_point_of_failure
        );

        // A fallback on the only edge means the dependent survives.
        let mut fb = Graph::new();
        let api3 = fb.add_node(Node::service("api")).unwrap();
        let db3 = fb.add_node(Node::database("db")).unwrap();
        let mut edge = Edge::new(EdgeType::Queries, api3, db3);
        edge.properties.has_fallback = true;
        fb.add_edge(edge).unwrap();
        assert!(
            !CriticalityScorer::score_node(&fb, db3)
                .unwrap()
                .is_single_point_of_failure
        );
    }

    /// Regression test for the false-negative SPOF bug on branching
    /// topologies: a node fed by a single predecessor must be flagged as a
    /// SPOF even when that predecessor also branches off to other,
    /// unrelated nodes.
    ///
    ///   root -> A -> leaf_via_a   (leaf_via_a's only path in is through A)
    ///   root -> B
    ///   A    -> B                (B is reachable both via root and via A)
    #[test]
    fn test_single_point_of_failure_branching_topology() {
        let mut graph = Graph::new();

        let root = graph.add_node(Node::service("root")).unwrap();
        let a = graph.add_node(Node::service("a")).unwrap();
        let b = graph.add_node(Node::service("b")).unwrap();
        let leaf_via_a = graph.add_node(Node::service("leaf-via-a")).unwrap();

        // Feeds edges: a failure travels along the arrow.
        graph.add_edge(Edge::new(EdgeType::Feeds, root, a)).unwrap();
        graph.add_edge(Edge::new(EdgeType::Feeds, root, b)).unwrap();
        graph.add_edge(Edge::new(EdgeType::Feeds, a, b)).unwrap();
        graph
            .add_edge(Edge::new(EdgeType::Feeds, a, leaf_via_a))
            .unwrap();

        // `a` is the only feed of leaf_via_a -> SPOF, even though `a` also
        // feeds `b`. `b` is fed by root and by a, so neither is a SPOF *for
        // b*; root is still a SPOF because it is a's only feed.
        let a_score = CriticalityScorer::score_node(&graph, a).unwrap();
        assert!(
            a_score.is_single_point_of_failure,
            "sole source of a dependent is a SPOF even when it also branches elsewhere"
        );
        let root_score = CriticalityScorer::score_node(&graph, root).unwrap();
        assert!(root_score.is_single_point_of_failure);

        // `b` and the leaf reach nothing -> not SPOFs.
        for n in [b, leaf_via_a] {
            assert!(
                !CriticalityScorer::score_node(&graph, n)
                    .unwrap()
                    .is_single_point_of_failure
            );
        }
    }
}
