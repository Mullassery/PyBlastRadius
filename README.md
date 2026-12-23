# PyBlastRadius

<!-- badges:start -->
[![PyPI Version](https://img.shields.io/pypi/v/pyblastradius?logo=pypi&logoColor=white)](https://pypi.org/project/pyblastradius/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/pyblastradius?label=downloads%2Fmonth&logo=pypi&logoColor=white)](https://pypistats.org/packages/pyblastradius)
[![Python Versions](https://img.shields.io/pypi/pyversions/pyblastradius?logo=python&logoColor=white)](https://pypi.org/project/pyblastradius/)
[![License](https://img.shields.io/github/license/Mullassery/PyBlastRadius)](https://github.com/Mullassery/PyBlastRadius/blob/main/LICENSE)

[![CI](https://github.com/Mullassery/PyBlastRadius/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Mullassery/PyBlastRadius/actions/workflows/ci.yml)
![Rust](https://img.shields.io/badge/rust-1.70+-orange)

[![GitHub Stars](https://img.shields.io/github/stars/Mullassery/PyBlastRadius?style=social)](https://github.com/Mullassery/PyBlastRadius/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/Mullassery/PyBlastRadius?style=social)](https://github.com/Mullassery/PyBlastRadius/forks)
[![Last Commit](https://img.shields.io/github/last-commit/Mullassery/PyBlastRadius)](https://github.com/Mullassery/PyBlastRadius/commits/main)
[![Open Issues](https://img.shields.io/github/issues/Mullassery/PyBlastRadius)](https://github.com/Mullassery/PyBlastRadius/issues)
<!-- badges:end -->

**Operational Blast Radius Intelligence Platform** — Predict cascading failures and quantify business impact across infrastructure, data pipelines, and AI systems.

> **Not to be confused with [PyDBTGuard](../PyDBTGuard), [PyBeamGuard](../PyBeamGuard), or [PyAirflowTester](../PyAirflowTester):** those validate a single pipeline technology; PyBlastRadius simulates cascading-failure blast radius across infrastructure, data pipelines, and AI systems.

## Which project do I need?

Part of the Mullassery open-source family. These tools have similar names — here is the short version of who does what:

| If you need to… | Use |
| --- | --- |
| Build a repository's dependency graph and match it against vulnerability advisories (Python, Rust, Node, containers) | [PyDeepMesh](../PyDeepMesh) |
| Understand *why* a Python dependency exists, who added it, and whether it is actually used | [PyDependencyCheck](../PyDependencyCheck) |
| Statically analyze a **dbt** project (risky tests, test blast radius, cost) | [PyDBTGuard](../PyDBTGuard) |
| Statically analyze **Apache Beam / Dataflow** pipelines (cost, hot keys, reliability) | [PyBeamGuard](../PyBeamGuard) |
| Validate **Airflow** DAGs and dbt runs | [PyAirflowTester](../PyAirflowTester) |
| Simulate cascading-failure **blast radius** across infrastructure, data pipelines, and AI systems | [PyBlastRadius](../PyBlastRadius) |
| Check the **quality of the data itself** at runtime (schema, drift, anomalies) | [StatGuardian](../StatGuardian) |
| Discover **devices, services, and vulnerabilities on a network** | [PyNetworkIntel](../PyNetworkIntel) |
| Discover and score **API security** risk (real traffic, agent/MCP, Cedar policy) | [PyAPICheck](../PyAPICheck) |
| Trace and root-cause **AI agent** failures | [PyAgentHound](../PyAgentHound) |
| Diagnose **RAG retrieval** failures | [PyVectorHound](../PyVectorHound) |
| Orchestrate **local, dependency-aware tasks** (DAG scheduler + content-addressed cache) | [PyTaskWireCheck](../PyTaskWireCheck) |

[Browse all projects →](../Mullassery-profile)

## Features

Working today, backed by the real Rust engine (`pyblastradius._core`):

- **Blast Radius Analysis** — BFS-based impact categorization (direct, indirect, tertiary), via `BlastRadiusAnalyzer`
- **Criticality Scoring** — Risk-weighted ranking using downstream dependencies, recovery time, business exposure, via `CriticalityScorer`
- **Cascade Simulation** — Simulate outage/degradation/high-latency/high-error-rate/data-quality failures and estimate recovery time and business impact, via `Simulator`
- **Graph import/export** — JSON round-trip and Graphviz DOT export
- **REST API server** — FastAPI server with real bearer-token auth and an explicit CORS allowlist (`pyblastradius server`)
- **CLI** — `analyze`, `criticality`, `simulate`, `visualize` commands operate on a graph you build or load from JSON
- **Terraform discovery** — `TerraformDiscoverer` (used by `pyblastradius scan terraform://path=...`, `type: terraform` in `blastradius.yml`, and directly as `pyblastradius.TerraformDiscoverer`) parses real `.tf` files via `hcl-rs`, discovers any `resource "type" "name" { ... }` block (not limited to a handful of hardcoded AWS types), and derives real dependency edges from actual resource references found in each resource's own attribute values (`aws_db_instance.x.endpoint` bare traversals, and `"${aws_db_instance.x.endpoint}"` interpolated strings) — not a hardcoded example dependency list. Benchmarked in `benches/large_graph.rs` on graphs up to 1,000 nodes.
- **Kubernetes discovery** — `KubernetesDiscoverer` (used by `pyblastradius scan kubernetes://manifests_dir=...`, `type: kubernetes` in `blastradius.yml`, and directly as `pyblastradius.KubernetesDiscoverer`) parses real Service/Deployment/StatefulSet/DaemonSet YAML manifests (`---`-separated multi-document files supported) and infers edges from container env var values that reference other discovered workload names. `kubeconfig`/`context` are accepted for interface compatibility but have no effect — there is no live-cluster API client, only local manifest parsing; `namespaces` is likewise accepted but not yet used to filter.
- **OTLP trace discovery** — `OtelDiscoverer` (used by `pyblastradius scan otlp://endpoint=...`, `type: otlp` in `blastradius.yml`, and directly as `pyblastradius.OtelDiscoverer`) runs a real OTLP/gRPC trace *receiver* (the standard `TraceService.Export` RPC) bound to `endpoint`, collects whatever spans instrumented services actually push to it during the collection window, and builds edges from real cross-service parent/child span pairs with observed latency and error status. **This is a receiver you bind, not a client that connects to an existing collector** — `endpoint` must be a literal `ip:port` listen address (e.g. `"0.0.0.0:4317"`), and your services need to be configured to export to it.
- **Airflow DAG discovery** — `AirflowDiscoverer` (used by `pyblastradius scan airflow://dag_folder=...`, `type: airflow` in `blastradius.yml`, and directly as `pyblastradius.AirflowDiscoverer`) parses Python DAG files on disk (`src/discovery/airflow.rs`) to extract DAGs, tasks, `>>`/`<<`/`set_downstream`/`set_upstream`/`chain(...)` dependencies, and external system references (`conn_id`/SQL tables). A DAG folder that does not exist is reported, not scanned as empty. This only maps DAGs into the graph so failures can be traced downstream; it does not check them. For DAG checks (catchup, retries, sensors, idempotency, secrets in code, `airflow.cfg`, and more) use [PyAirflowTester](../PyAirflowTester).
- **Family tool outputs** — `scan` reads what the other Data Pipeline Reliability & Quality tools write, and joins the same resource from every source into one node (by PAIF id, or by type and name for nodes the Rust discoverers find). Each node carries the `paif_id` that tool uses in its findings, so `pyblastradius assess` puts those findings on it. See [Family tool outputs](#family-tool-outputs).

Not yet implemented (present as scaffolding/placeholders, listed here so you don't spend time debugging them):

- **Hidden Dependency Detection / Anomaly Detection** — `HiddenDependencyDetector` and `AnomalyDetector` always return empty results; they are not wired to any metrics/trace source.
- **`pyblastradius.integrations`** — `OtelCollectorClient` and `StatGuardianClient` are placeholders that return empty/fake data; `DbtManifestParser` genuinely parses a dbt `manifest.json` you already have on disk and is real.
- **GraphQL API** — not exposed anywhere; the Rust crate has a query-string builder (`src/api/graphql.rs`) that nothing serves or executes.
- **Chat and incident-management integrations** — the Rust structs (`src/api/integrations.rs`) build correct webhook payloads for chat notifications and incident-management alerting, but never send them (the HTTP calls are commented out), and are not exposed to Python at all yet. The Python placeholder clients in `pyblastradius.integrations` raise `NotImplementedError` rather than returning fabricated empty/fake data.

## Quick Start

### Installation

```bash
# Basic installation
pip install pyblastradius

# With all dependencies
pip install pyblastradius[all]

# For CLI features only
pip install pyblastradius[cli]

# For REST API server
pip install pyblastradius[server]
```

### CLI Usage

`scan`'s `terraform://`, `kubernetes://`, `otlp://` and `airflow://` sources
are all real (see Features above). `airflow://` parses DAG files on disk; it
does not connect to a running Airflow's API, and it maps DAGs rather than
checking them: use [PyAirflowTester](../PyAirflowTester) for that. You can also build a graph with
the Python API below (or hand-write one and export it with
`graph.to_json()`) and feed that JSON file into
`analyze`/`criticality`/`simulate`.

```bash
pyblastradius scan \
  kubernetes://manifests_dir=./k8s \
  terraform://path=./infrastructure \
  airflow://dag_folder=./dags

# Analyze blast radius for a service (graph.json from Graph.to_json())
pyblastradius analyze graph.json --service payment-service

# Rank systems by criticality
pyblastradius criticality graph.json --limit 10

# Simulate failure cascade
pyblastradius simulate graph.json --target postgres

# Generate visualization
pyblastradius visualize graph.json --output blast-radius.html

# Start REST API server
pyblastradius server --host 0.0.0.0 --port 8080
```

### Configuration File

Create `blastradius.yml` in your project:

```yaml
version: 1

discovery:
  sources:
    - type: kubernetes
      manifests_dir: ./k8s
    - type: terraform
      path: ./infrastructure

analysis:
  max-depth: 5

outputs:
  - type: json
    path: blast-radius.json
  - type: html
    path: blast-radius.html
```

Then run:
```bash
pyblastradius analyze
```

### Python API

This example is real and runnable end-to-end against the Rust engine —
build a small graph by hand, then run blast-radius, criticality, and
cascade-simulation analysis on it:

```python
from pyblastradius import (
    Graph, Node, Edge, NodeType, EdgeType, FailureType,
    BlastRadiusAnalyzer, CriticalityScorer, Simulator,
)

graph = Graph()
api = graph.add_node(Node("api-server", NodeType.Service))
auth = graph.add_node(Node("auth-service", NodeType.Service))
db = graph.add_node(Node("postgresql", NodeType.Database))

graph.add_edge(Edge(EdgeType.Calls, api, auth))
graph.add_edge(Edge(EdgeType.Calls, auth, db))

# Blast radius: what does a postgresql failure reach? A Calls/Queries/
# DependsOn edge means the source relies on the target, so failures travel
# against the arrow (postgresql -> auth-service -> api-server). Feeds,
# Produces and ExportsTo carry data, so failures travel with the arrow.
result = BlastRadiusAnalyzer.analyze(graph, db)
print(f"Blast radius score: {result.blast_radius_score:.2f}")
print(f"Directly impacted: {len(result.directly_impacted)} services")
print(f"Indirectly impacted: {len(result.indirectly_impacted)} services")

# Criticality ranking across the whole graph
for score in CriticalityScorer.score_all(graph):
    print(score.node_name, score.criticality_score, score.is_single_point_of_failure)

# Simulate a database outage
sim = Simulator.simulate(graph, db, FailureType.Outage)
print(f"Estimated recovery: {sim.estimated_recovery_time_minutes} min, "
      f"business impact: {sim.business_impact_score:.1f}")

# Persist/reload as JSON (this is what the CLI's `analyze`/`criticality`/
# `simulate` commands read via `Graph.from_json(...)`)
with open("graph.json", "w") as f:
    f.write(graph.to_json())
```

## Architecture

PyBlastRadius orchestrates an open-source observability ecosystem:

```text
┌─────────────────────────────────────────────────┐
│         PyBlastRadius Orchestration Layer        │
├─────────────────────────────────────────────────┤
│                                                   │
│  OpenTelemetry (Traces)  → Runtime Dependencies  │
│  dbt (Manifest)         → Column Lineage         │
│  StatGuardian (Quality) → Data Quality Cascade   │
│                                                   │
│  Discovery Engines:                              │
│  • Kubernetes manifests  • Terraform HCL         │
│  • Airflow DAGs         • OTLP traces            │
│                                                   │
│  Analysis Engines:                               │
│  • Blast radius (BFS)   • Criticality scoring    │
│  • Anomaly detection    • Hidden dependencies    │
│  • Cascade prediction   • Time-to-failure        │
│                                                   │
└─────────────────────────────────────────────────┘
```

This is the intended end-state architecture. As of this release, the
**Analysis Engines** box (blast radius, criticality, cascade simulation)
is real and Rust-backed; the **Discovery Engines** and OpenTelemetry/dbt/
StatGuardian integration boxes are scaffolding that returns empty/fake
data today (see Features above for the exact status of each piece).

## Documentation

- **Quick Start** — see the [Quick Start](#quick-start) section above; it's the
  accurate, current one (the old `docs/QUICK_START.md` described a v0.1 design
  that was never built this way and has been archived — see
  [`docs/archive/README.md`](docs/archive/README.md))
- **Architecture** — see the [Architecture](#architecture) section above (the
  old `docs/ARCHITECTURE.md` described a Rust-only CLI binary that no longer
  exists; also archived)
- **[Contributing](CONTRIBUTING.md)** — Development setup and guidelines
- **[docs/internal/ROADMAP_HONEST.md](docs/internal/ROADMAP_HONEST.md)** — concrete, bucketed status of
  what's tested, untested, broken, and not built

## Why PyBlastRadius?

### Problem
- SRE teams often spend hours manually tracing dependencies during an incident
- Existing tools answer "What broke?" but not "What will break next?"
- Business impact is guesswork, not data-driven
- Data quality issues cascade invisibly through pipelines

### Solution
PyBlastRadius provides:
- **Unified graph** across infrastructure, data, and applications
- **Column-level lineage** (raw data → dashboards → business metrics)
- **Cascade prediction** with quantified business impact
- **Anomaly detection** with time-to-failure estimates
- **Open-source first** — works with any observability backend

### Value (aspirational — not yet measured on real deployments)
- **Faster MTTR** through automated dependency discovery, once discovery is implemented
- **Illustrative cost-of-incident math** (e.g. $705K+ per prevented incident, based on an
  assumed $15K/min of downtime) to help build a business case — not a measured result
- **Lower cost than commercial observability platforms** by building on the open-source
  OpenTelemetry ecosystem instead of a proprietary SaaS backend
- **Zero vendor lock-in** with an open-source stack

These are the goals the project is designed around, not measured results —
Terraform, Kubernetes, and OTLP are the discovery engines wired up to real
parsing so far; the "automated dependency discovery" this depends on more
broadly (Airflow) still isn't. Treat this section as intent, not a full
claim about the current release.

## Platform Support

Discovery source integration status (i.e. what `pyblastradius scan` /
`KubernetesDiscoverer` etc. actually do today):

| Discovery Source | Status | Notes |
|-----------------|--------|----------|
| Kubernetes | **Real** | `discover()` parses real Service/Deployment/StatefulSet/DaemonSet YAML manifests and infers edges from container env var references (see Features above); `kubeconfig`/`context`/live-cluster API access are not implemented |
| Terraform | **Real** | `discover()` parses actual `.tf` files via `hcl-rs` and derives real dependency edges from resource references (see Features above) |
| Airflow | **Real** | `discover()` parses Python DAG files under `dag_folder` and extracts task dependency graphs and external `conn_id`/SQL references (local source analysis; no Airflow REST API client) |
| OpenTelemetry | **Real** | `discover()` runs a real OTLP/gRPC trace receiver and derives edges from actually-observed cross-service span pairs (see Features above) — it's a receiver you bind, not a client connecting to an existing collector |
| dbt | Partial | `DbtManifestParser` genuinely parses a local `manifest.json` for column lineage |
| StatGuardian | Not implemented | `StatGuardianClient` returns empty/hardcoded fake data |

What **is** real and working: build a `Graph` directly via the Python API
(`Graph`, `Node`, `Edge`) or load one from JSON, then run
`BlastRadiusAnalyzer`, `CriticalityScorer`, and `Simulator` on it — that
whole path is backed by real, tested Rust code. See the Python API example
above.

## API Examples

### GraphQL

Not implemented. The Rust crate contains a query-string builder
(`src/api/graphql.rs`) for the intended future schema, but nothing serves
or executes GraphQL queries today — there is no GraphQL endpoint to call.

### Python SDK

```python
from pyblastradius.integrations import DbtManifestParser

# Parse dbt lineage (the one integration in this module that's real)
dbt = DbtManifestParser("./dbt/manifest.json")
lineage = dbt.extract_column_lineage()
```

`OtelCollectorClient` and `StatGuardianClient` also live in
`pyblastradius.integrations` but are placeholders — `discover_dependencies()`
always returns an empty graph and `get_quality_rules()`/
`track_quality_incident()` return empty/hardcoded data, not real results
from a live collector or StatGuardian instance.

## Family tool outputs

`pyblastradius scan` takes these sources next to `airflow://`, `terraform://` and the rest. All of them are files the tools write; PyBlastRadius only maps them into the graph and checks nothing.

| Source | Produce it with | Nodes (PAIF id) | Edges |
|---|---|---|---|
| `dbt://manifest=PATH` (file, `target/` or project) | `dbt parse` / `dbt compile` | `dbt.model:`, `dbt.source:`, `dbt.seed:`, `dbt.snapshot:`, `dbt.exposure:` (the ids PyDBTGuard uses) | parent `Feeds` child |
| `pyairflowtester://report=PATH` | `pyairflowtester scan --dags DIR --dbt DBT_PROJECT --format json` | `airflow.dag:`, `airflow.task:<dag>.<task>`, the dbt nodes each task's `--select` resolves to | `dbt run/build/seed/snapshot` task `Feeds` its models; `dbt test` task `DependsOn` them; DAG and task both ways |
| `pydependencycheck://scan=PATH[,dev=true]` | `pydependencycheck scan PATH --format json` (format 1.1+) | `python.project:`, `pypi.package:`, `file:`, `airflow.dag:` | project, importing files and DAGs `DependsOn` the package |
| `codeatlas://analysis=PATH[,symbols=true]` | CodeAtlas `analysis.json` | `code.component:`, `file:` (`code.symbol:` with `symbols=true`) | caller component `Calls` callee; component `DependsOn` its files |
| `pyapicheck://inventory=PATH[,service=NAME]` | `pyapicheck discover SPEC --json` | `api:<title>`, `api.endpoint:<METHOD> <path>` tagged with auth, sensitive-field count and risk | API `DependsOn` each endpoint; `service=NAME` joins the API to a discovered service of that name |
| `pyperfguard://results=PATH` | `pyperfguard run --json` (benchmarks with `resource =`) | `benchmark:<id>` and the resource it measures | the resource `DependsOn` its benchmark |

```bash
pyblastradius scan \
  dbt://manifest=dbt/target \
  pyairflowtester://report=af.json airflow://dag_folder=dags \
  pydependencycheck://scan=deps.json \
  -o graph.json
pyblastradius analyze graph.json --service pyyaml   # the DAG that imports it, and every model that DAG builds
```

A source that is missing or the wrong shape is reported with the command that produces it, and `scan` exits 2 (the graph is still written from the other sources). File paths join across tools only when the tools ran from the same root.

## Integrations

**Not usable from Python today.** The Rust crate has integration structs
(`src/api/integrations.rs`) that build correct webhook payloads for chat
notifications and incident-management alerting, but:

- neither is exposed to the Python package — the equivalent Python import
  raises `ModuleNotFoundError`, there is no `pyblastradius.api` module
- even on the Rust side, the actual HTTP calls are commented out; every
  method returns `Ok(())` (or a hardcoded fake incident id) without sending
  anything

This is tracked as a known gap, not a working feature. If you need alerting
today, call your chat or incident-management provider's API directly with
the analysis results from `BlastRadiusAnalyzer`/`Simulator`.

## Performance

Numbers below are targets, not verified end-to-end (Python-visible)
measurements — treat them as design goals. `cargo bench` benchmark
scaffolding now exists (`benches/large_graph.rs`; run with `cargo bench`)
and exercises `BlastRadiusAnalyzer`/`CriticalityScorer`/graph construction
on layered graphs up to 1,000 nodes at the Rust level — a spot-check run
put blast-radius analysis at ~10µs and criticality scoring at ~85µs on a
1,000-node graph, comfortably under the targets below, though that's a
core-computation-only number (no pyo3 call overhead, no formal published
run) rather than a rigorous end-to-end benchmark.

| Operation | Target |
|-----------|--------|
| Dependency discovery (1000 nodes) | <2 min |
| Blast radius analysis | <100ms |
| Criticality scoring (all nodes) | <500ms |
| Graph visualization export | <1s |
| End-to-end scan → analyze → alert | <5 min |

## Project Status

| Phase | Release | Status | Delivered |
|-------|---------|--------|-----------|
| Phase 0 | Research & Planning | Complete | Architecture, personas, roadmap |
| Phase 1 | Foundation (Graph + Analysis) | Complete | Core graph engine, algorithms |
| Phase 2 | CLI Implementation | Complete | Full CLI with all commands |
| Phase 3 | Config & YAML | Complete | blastradius.yml support |
| Phase 4 | CI/CD Integration | Complete | GitHub Actions workflow |
| Phase 5 | Examples & Documentation | Complete | Working examples, configs |
| Phase 6 | REST API Server | Complete | FastAPI endpoints + OpenAPI, real API-key auth, explicit CORS allowlist |
| v0.2.0 | Working Rust-Python bindings | Shipped | `pyblastradius._core` extension module, real end-to-end analysis, first-ever working `import pyblastradius`; discovery engines still not implemented (see Platform Support) |
| v0.3.0 | Real Terraform discovery | Shipped | `TerraformDiscoverer` parses real `.tf` files via `hcl-rs` and derives real dependency edges (see Features); other discoverers still stubs |
| v0.4.0 | Real Kubernetes + OTLP discovery | Shipped | `KubernetesDiscoverer`/`OtelDiscoverer` wired to the real Rust parsers the same way Terraform was in v0.3.0 (see Features); Airflow still a stub |
| v1.0.0 | "Enterprise Edition" | Not started | No committed date — see Roadmap below for the concrete gaps this would require closing first |

## What is tested

**Well**: automated tests run the real code, including failures, against the real database or service it needs. **Partly**: only some paths are tested, or a local stand-in replaces the outside service. **No**: no automated test runs it. Try anything not marked **Well** with your own setup before you rely on it.

| Area | Tested | How | Not tested |
|---|---|---|---|
| Impact, criticality, failure simulation | **Well** | 92 Rust tests, and Python tests with known answers | Real outages |
| OpenLineage, results of the other tools | **Well** | Python tests with real file formats | No known gap |
| Airflow, Terraform, Kubernetes files | **Partly** | Sample files | A live Airflow or cluster |
| REST server | **Partly** | Login and main routes | Many users at once; needs the server extra |
| Slack and PagerDuty alerts | **Partly** | A local stand-in | The real services |
| Hidden dependencies, anomalies, `integrations` | **No** | No test | Placeholders: they return nothing |

Last checked: 2026-12-23.

## Known Issues

No issues are currently open in the GitHub tracker. The gaps below are the ones found by
reading the source directly; the Features, Platform Support, API Examples, and Integrations
sections above give the full detail on each. **See [docs/internal/ROADMAP_HONEST.md](docs/internal/ROADMAP_HONEST.md)
for the complete, bucketed list (built-and-tested / built-not-tested / CI-broken / not-built)
with file:line specifics** — this section is a summary, not the full picture:

- Dependency discovery (`pyblastradius scan` and the `*Discoverer` classes): Terraform,
  Kubernetes, OTLP and Airflow discovery are all real (see Features/Platform Support above).
  Airflow discovery parses DAG files on disk (`src/discovery/airflow.rs`); there is no
  connection to a running Airflow's API.
- `HiddenDependencyDetector` is a mix: `detect_from_trace_gaps` (fan-out + async-keyword
  heuristic) and `detect_semantic_coupling` (name-similarity heuristic) are real logic, not
  stubs — but two of its four methods, `detect_from_query_logs` and `detect_from_config`, are
  explicit MVP stubs that always return empty (see their own doc comments). `AnomalyDetector`
  always returns empty results.
- `OtelCollectorClient` and `StatGuardianClient` return empty/hardcoded placeholder data, not
  live results.
- The GraphQL query-string builder in the Rust crate is not served anywhere; there is no
  GraphQL endpoint.
- The chat/incident-management integration structs in the Rust crate build correct payloads
  but never send them, and are not exposed to Python.

**Fixed in the 2026-10-11 error sweep**: `python/pyblastradius/integrations.py` referenced `Graph`
in its type annotations without importing it (`F821`). Because `pyblastradius/__init__.py`
re-exports names from `integrations`, a plain top-level import would introduce a circular import,
so `Graph` is now imported under `typing.TYPE_CHECKING`. `ruff check python/ --select E9,F63,F7,F82`
is clean and `import pyblastradius.integrations` succeeds.

`CriticalityScorer`'s two previously-documented correctness bugs are now fixed:
`criticality_score` no longer divides by 100 twice (it returns the documented 0–100 scale),
and `is_single_point_of_failure` now checks the target node's own in-degree (exactly one
predecessor means no redundant path in, i.e. a SPOF) instead of incorrectly checking whether
that predecessor also has other outgoing edges — branching topologies are now detected
correctly. Both fixes are covered by dedicated branching-topology regression tests in
`src/analysis/criticality.rs` and `tests/test_analysis.py`.

**Fixed: failure direction.** Blast radius, cascade simulation, criticality and SPOF used to walk
every edge from source to target. For `Calls`, `Queries`, `Consumes`, `Retrieves`, `Transforms`
and `DependsOn` that is backwards: `api --Calls--> db` means api relies on db, so a db outage
reached nothing and an api outage "reached" the db. The engine now follows each edge the way a
failure travels along it (`EdgeType::failure_flows_forward`; `Graph.impacted()` /
`Graph.impacted_by()` in Python): with the arrow for `Feeds`, `Produces` and `ExportsTo`,
against it for the rest. `is_single_point_of_failure` now flags the node that is the *only*
failure source of some dependent (over a critical edge without a fallback), not the dependent
itself. Graphs built from Terraform, Kubernetes, OTLP or Airflow give different (correct)
results than before.

The repo's own composite GitHub Action (`action.yml`) — previously non-functional, calling
three nonexistent/incorrect Python APIs and using GitHub's deprecated `::set-output` syntax —
is now fixed and verified end-to-end against a synthetic fixture;
`.github/workflows/example-blast-radius.yml`'s reference to `Mullassery/pyblastradius-action@v1`
was repointed to `Mullassery/PyBlastRadius@main`, the actual repo (the `@v1` tag never existed).
See CHANGELOG.md for details.

**Fixed in the 2026-09-19/20 OSS-standardization pass**: `pyproject.toml`'s `[tool.maturin]`
was missing `include = ["LICENSE"]`, so `maturin sdist` omitted the license file — a recurring
bug across this org's Rust/PyO3 repos that causes PyPI to reject uploads; fixed and verified by
inspecting the built sdist tarball. `Cargo.lock` was gitignored despite this crate shipping a
Python extension module (an application, not a pure library) — this made builds
non-reproducible and silently broke CI's cargo cache key (`hashFiles('**/Cargo.lock')` against
a file that didn't exist in a fresh checkout); now committed. CI's Clippy job used plain
`cargo clippy -- -D warnings`, which skips `#[cfg(test)]` code — 9 real clippy errors (unused
imports, `len_zero`) had been sitting undetected in test modules as a result; fixed the errors
and changed CI to `cargo clippy --all-targets -- -D warnings`. `pyproject.toml`'s `dev` extra
was missing `httpx`, which `fastapi.testclient.TestClient` needs transitively — without it,
4 of 35 pytest tests in `tests/test_server.py` fail with an import error, not a real bug in the
code under test; added. Added a `cargo audit` job to CI (could not run locally — this sandbox
blocks outbound access to github.com, which is where `cargo-audit` fetches its advisory
database from — so its actual result is unverified pending the next CI run). See
[docs/internal/ROADMAP_HONEST.md](docs/internal/ROADMAP_HONEST.md) for the full list including issues found but not fixed.

**Fixed as of an earlier pass**: CI's `Clippy` job (`cargo clippy -- -D warnings`) had been failing
on 14 `doc_lazy_continuation` errors — not in Rust code, but in this README itself (embedded
as the crate's top-level rustdoc via `include_str!`): the Roadmap section's `- [ ]` checklist
items had 6-space-indented continuation lines, which rustdoc's markdown parser treats as
overindented relative to the `- ` marker (2 chars) rather than the visual `[ ] ` width (6
chars). Re-indented to 2 spaces; verified with the exact CI command (`cargo clippy --
-D warnings`), clean. The `Format`/`Coverage`/`Build`/`Test` jobs were already green — this
was the only failing job, not the Rust-internal test-expectation issue an earlier revision of
this note described (that issue is not currently reproducing; if it resurfaces, check the
[Actions tab](../PyBlastRadius/actions) for current status rather
than trusting either this note or the badge at the top of this file in isolation).

## Known issues and deferred work

**Blocked / failed:**
- Airflow discovery (currently empty); narrow PR-impact workflow.

**Rejected / deferred:**
- Service-catalog/incident-management parity.

Full shipped/blocked/rejected detail: [`docs/internal/QUEUE_STATUS.md`](docs/internal/QUEUE_STATUS.md).

## Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for:
- Development setup
- Code style guidelines
- Testing requirements
- Commit message format
- Pull request process

## Code of Conduct

This project adheres to the Contributor Covenant. By participating, you are expected to uphold this code. Please report unacceptable behavior.

## Which family tools are here: `pyblastradius family`

PyBlastRadius is one of the 16 tools of the Data Pipeline Reliability & Quality family, which hand
findings to each other as PAIF 1.0 files ([who owns what](https://github.com/Mullassery/PyTaskWireCheck/blob/main/docs/family/ownership.md)).
`pyblastradius family` shows, from what is on this machine:

- which of the other tools are installed (in this Python environment, or on `PATH`), their
  versions and what each one covers; a tool found on `PATH` that cannot run is reported as
  broken, with the reason;
- which pipeline phases none of the installed tools covers, and which tool would;
- each tool's newest report in the findings inbox (`PAIF_OUTPUT_DIR`, or `--inbox DIR`):
  when it ran, which command, and how many findings of each severity.

```bash
pyblastradius family              # readable report
pyblastradius family --json       # family-report/1 JSON
pyblastradius family --no-probe   # do not run '<tool> --version' on the tools found
```

It exits 0, or 2 when `--inbox` names a directory that does not exist. Every PAIF report PyBlastRadius writes carries the
same view, without running anything, under `provenance.family`; `PAIF_FAMILY=0` leaves it
out.

## License

This project is licensed under the [Apache License 2.0](LICENSE).

## Getting Help

- **Documentation**: [docs/](docs/) (see [Quick Start](#quick-start) and
  [Architecture](#architecture) above for the current, accurate versions)
- **Roadmap / honest status**: [docs/internal/ROADMAP_HONEST.md](docs/internal/ROADMAP_HONEST.md)
- **Issues**: [GitHub Issues](../PyBlastRadius/issues)
- **Security**: [SECURITY.md](SECURITY.md)
- **Email**: mullassery@gmail.com

## Citation

If you use PyBlastRadius in your research or production systems, please cite:

```bibtex
@software{pyblastradius2026,
  title={PyBlastRadius: Operational Blast Radius Intelligence Platform},
  author={Mullassery, Georgi},
  year={2026},
  url={https://github.com/Mullassery/PyBlastRadius}
}
```

## Roadmap

Earlier versions of this section described a Q4 2026 "v0.1 public MVP
release" and a Q1 2027 "v1.0 enterprise release" — both stale: v0.1 is
long past (the repo is at v0.3.0 with real Rust-backed analysis and real
Terraform discovery already shipped, per Project Status above), and no
enterprise release is scheduled. This rewrite replaces calendar-committed
phases with the concrete gaps that are actually next, grounded in the
Known Issues / Platform Support sections above.

### Near-term (no committed dates — concrete, code-grounded)
- [x] ~~A second real discovery engine beyond Terraform~~ **Done**:
  Kubernetes and OTLP are both now wired up the way `TerraformDiscoverer`
  was in v0.3.0 — `src/python.rs`'s `PyKubernetesDiscoverer`/
  `PyOtelDiscoverer` expose the real Rust parsing
  (`src/discovery/kubernetes.rs`, `src/discovery/otlp.rs`) to
  `pyblastradius.KubernetesDiscoverer`/`OtelDiscoverer`. See Features /
  Platform Support above.
- [ ] Resolve `HiddenDependencyDetector`'s two remaining MVP stubs
  (`detect_from_query_logs`, `detect_from_config`) — either implement
  them for real or remove them from the public surface so the class
  doesn't imply four working detection methods when two are real.
- [ ] Wire the already-correct chat/incident-management webhook payloads
  in `src/api/integrations.rs` to actually send HTTP (currently
  commented out) and expose that module to Python — right now it's
  not reachable from `pyblastradius` at all.

### Medium-term (dependent on the near-term items above, not scheduled)
- [ ] `AnomalyDetector` — currently always returns empty results; needs a
  real trace/metrics data source wired in, the same underlying gap as
  OpenTelemetry discovery.
- [ ] A served GraphQL endpoint — `src/api/graphql.rs` has a query-string
  builder but nothing executes it today; decide whether to build a
  server around it or drop it rather than leave it half-built.
- [ ] Airflow discovery — no real Rust-level parsing exists for this one
  yet (unlike Kubernetes/OTLP above), so this one genuinely needs building
  from scratch.

### Directional ideas (not scheduled, not committed to)
Multi-region cascade analysis, autonomous remediation recommendations,
industry-specific impact templates, and GDPR/data-residency support are
plausible future directions but have no code, design doc, or timeline
behind them yet — listed here only so they aren't lost, not as promises.

## Authors

**Georgi Mammen Mullassery**
- GitHub: [@Mullassery](https://github.com/Mullassery)
- Email: mullassery@gmail.com

## Acknowledgments

Built on proven open-source foundations:
- [petgraph](https://github.com/petgraph/petgraph) — Graph algorithms
- [serde](https://serde.rs/) — Serialization
- [tokio](https://tokio.rs/) — Async runtime
- [OpenTelemetry](https://opentelemetry.io/) — Distributed tracing
- [dbt](https://www.getdbt.com/) — Data lineage standard

---

**Made by Georgi Mammen Mullassery**

[GitHub](../PyBlastRadius) · [Documentation](docs/) · [Issues](../PyBlastRadius/issues)

## OpenLineage runtime lineage

Static Terraform/Kubernetes graphs miss actual data/task dependencies. Ingest
OpenLineage events emitted by Airflow, dbt or Spark:

```bash
pyblastradius scan openlineage://path=lineage.ndjson
```

```python
from pyblastradius import OpenLineageDiscoverer

graph = OpenLineageDiscoverer(path="lineage.ndjson").discover()
```

Each event becomes `input dataset --Feeds--> job --Feeds--> output dataset`.
Inputs/outputs are `Table` nodes and jobs are `Pipeline` nodes, so existing
blast-radius/criticality analysis works unchanged. JSON arrays, single JSON
events and newline-delimited JSON are supported. This is an adapter over the
Apache-2.0 OpenLineage event schema, not a fork of the OpenLineage project.

