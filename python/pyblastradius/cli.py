"""PyBlastRadius CLI - Command-line interface for blast radius analysis."""

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from . import (
    AirflowDiscoverer,
    BlastRadiusAnalyzer,
    CriticalityScorer,
    FailureType,
    Graph,
    KubernetesDiscoverer,
    OpenLineageDiscoverer,
    OtelDiscoverer,
    Simulator,
    TerraformDiscoverer,
    _family,
)
from .discovery import Discoverer
from .family_sources import FAMILY_SCHEMES, merge_graphs
from .family_sources import discoverer_for as family_discoverer

console = Console()


class UriParser:
    """Parse discovery URIs: scheme://key=value,key=value"""

    @staticmethod
    def parse(uri: str) -> tuple[str, dict[str, str]]:
        """Parse URI into scheme and parameters"""
        if "://" not in uri:
            raise ValueError(f"Invalid URI format: {uri}")

        scheme, params_str = uri.split("://", 1)
        params = {}

        if params_str:
            for param in params_str.split(","):
                if "=" not in param:
                    raise ValueError(f"Invalid parameter format: {param}")
                key, value = param.split("=", 1)
                params[key.strip()] = value.strip()

        return scheme, params

    @staticmethod
    def create_discoverer(scheme: str, params: dict[str, str]) -> Discoverer:
        """Create discoverer from scheme and parameters"""
        if scheme == "kubernetes":
            return KubernetesDiscoverer(
                manifests_dir=params.get("manifests_dir"),
                # kubeconfig/context are accepted for interface
                # compatibility but have no effect -- KubernetesDiscoverer
                # parses local manifests, not a live cluster (see README).
                kubeconfig=params.get("kubeconfig"),
                context=params.get("context"),
                namespaces=params.get("namespaces", "").split(";") if params.get("namespaces") else None,
            )
        elif scheme == "terraform":
            return TerraformDiscoverer(
                path=params.get("path", "."),
                backend=params.get("backend", "local"),
            )
        elif scheme == "airflow":
            dag_folder = params.get("dag_folder", params.get("path", "dags"))
            # The parser treats a missing folder as "no DAGs" (auto-discovery
            # relies on that); an explicit airflow:// source with a wrong
            # path must say so instead of reporting an empty graph.
            if not Path(dag_folder).is_dir():
                raise FileNotFoundError(
                    f"DAG folder {dag_folder!r} does not exist; pass "
                    "airflow://dag_folder=/path/to/dags"
                )
            return AirflowDiscoverer(
                # Airflow discovery parses DAG Python files on disk, not a
                # live REST API, so `dag_folder` (alias `path`) is the real
                # input. `host`/`port` are still accepted for backward
                # compatibility with old URIs/configs but have no effect.
                dag_folder=dag_folder,
                host=params.get("host"),
                port=int(params["port"]) if params.get("port") else None,
            )
        elif scheme == "otlp":
            return OtelDiscoverer(
                # Listen/bind address for PyBlastRadius's own OTLP receiver
                # (not a remote collector to connect to) -- must be a
                # literal ip:port, not a hostname like the old "localhost".
                endpoint=params.get("endpoint", "0.0.0.0:4317"),
                duration_minutes=int(params.get("duration", "60")),
            )
        elif scheme == "openlineage":
            return OpenLineageDiscoverer(
                path=params.get("path", "."),
                recursive=params.get("recursive", "true").lower() == "true",
            )
        elif scheme == "paif":
            return PaifDiscoverer(path=params.get("path", "."))
        elif scheme in FAMILY_SCHEMES:
            return family_discoverer(scheme, params)
        elif scheme == "local":
            return LocalDiscoverer(
                path=params.get("path", "."),
                recursive=params.get("recursive", "true").lower() == "true",
            )
        else:
            known = ", ".join(
                ["kubernetes", "terraform", "airflow", "otlp", "openlineage", "paif", "local", *FAMILY_SCHEMES]
            )
            raise ValueError(f"Unknown discovery scheme: {scheme} (known: {known})")


class PaifDiscoverer(Discoverer):
    """Build graph edges from lineage relations in other tools' PAIF findings."""

    def __init__(self, path: str = "."):
        self.path = path

    def discover(self) -> Graph:
        from .paif_bridge import graph_from_findings, load_findings

        return graph_from_findings(load_findings([self.path]))


class LocalDiscoverer(Discoverer):
    """Discover from local filesystem"""

    def __init__(self, path: str = ".", recursive: bool = True):
        self.path = Path(path)
        self.recursive = recursive

    def discover(self) -> Graph:
        """Auto-discover dependencies in local directory"""
        graph = Graph()

        # Try each discoverer
        discoverers = [
            ("Kubernetes", KubernetesDiscoverer()),
            ("Terraform", TerraformDiscoverer(path=str(self.path))),
            ("Airflow", AirflowDiscoverer(dag_folder=str(self.path))),
            ("OpenLineage", OpenLineageDiscoverer(path=str(self.path))),
        ]

        for name, discoverer in discoverers:
            # Per-discoverer isolation is the point: one failing source must
            # not abort the others, so the try/except has to stay inside the
            # loop (PERF203's suggested hoist would change behavior).
            try:
                sub_graph = discoverer.discover()
                if sub_graph.node_count() > 0:
                    graph.merge(sub_graph)
                    console.print(f"  ✓ {name}: {sub_graph.node_count()} nodes")
            except Exception as e:  # noqa: PERF203
                console.print(f"  ✗ {name}: {e!s}", style="dim")

        return graph


@click.group()
def cli():
    """PyBlastRadius - Operational Blast Radius Intelligence"""


@cli.command()
@click.argument("sources", nargs=-1, required=False)
@click.option("--output", "-o", default="blast-radius.json", help="Output file")
@click.option("--verbose", "-v", is_flag=True, help="Verbose output")
def scan(sources: tuple, output: str, verbose: bool):
    """Discover dependencies and write one merged graph.

    SOURCES are URIs: kubernetes://, terraform://path=, airflow://dag_folder=,
    otlp://, openlineage://path=, paif://path=, local://path=, and the
    family tools' outputs: codeatlas://analysis=, pydependencycheck://scan=,
    pyapicheck://inventory=[,service=NAME], pyairflowtester://report=,
    dbt://manifest=, pyperfguard://results=. The same resource from several
    sources becomes one node. Exits 2 if any source fails (the graph is still
    written from the others).
    """
    failed: list[str] = []
    try:
        graph = Graph()

        if not sources:
            # Auto-discover
            console.print("🔍 Auto-discovering resources in current directory...")
            discoverer = LocalDiscoverer()
            graph = discoverer.discover()
        else:
            # Explicit sources. The same resource seen by several sources
            # (a dbt model in the manifest and in an Airflow task's selector)
            # becomes one node; see family_sources.merge_graphs.
            sub_graphs = []
            with Progress() as progress:
                task = progress.add_task("[cyan]Discovering...", total=len(sources))

                for source_uri in sources:
                    try:
                        scheme, params = UriParser.parse(source_uri)
                        discoverer = UriParser.create_discoverer(scheme, params)
                        sub_graph = discoverer.discover()
                        sub_graphs.append(sub_graph)

                        if verbose:
                            console.print(f"  ✓ {scheme}: {sub_graph.node_count()} nodes")
                    except Exception as e:
                        failed.append(source_uri)
                        console.print(f"  ✗ {source_uri}: {e!s}", style="red")

                    progress.advance(task)
            graph = merge_graphs(sub_graphs)

        # Save graph
        with open(output, "w") as f:
            f.write(graph.to_json())

        mark = "⚠️  Discovery incomplete" if failed else "✅ Discovery complete"
        console.print(f"\n{mark}: {graph.node_count()} nodes")
        console.print(f"📁 Saved to: {output}")
        console.print(f"\n💡 Next: pyblastradius analyze {output}")
        if failed:
            console.print(
                f"\n❌ {len(failed)} of {len(sources)} source(s) failed; the graph above is missing them",
                style="red",
            )
            sys.exit(2)

    except Exception as e:
        console.print(f"\n❌ Error: {e!s}", style="red")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.argument("graph_file", type=click.Path(exists=True))
@click.option("--service", "-s", required=True, help="Target service")
@click.option("--max-depth", "-d", default=3, type=int, help="Max depth")
@click.option("--format", "-f", default="table", type=click.Choice(["table", "json", "csv"]))
def analyze(graph_file: str, service: str, max_depth: int, format: str):
    """Analyze blast radius for a service"""
    try:
        # Load graph
        with open(graph_file) as f:
            graph = Graph.from_json(f.read())

        # Resolve the human-readable --service name to the node id the
        # Rust engine keys on.
        node = graph.find_node_by_name(service)
        if node is None:
            raise ValueError(f"No node named '{service}' found in {graph_file}")

        # Run analysis (real Rust engine, via pyblastradius._core)
        result = BlastRadiusAnalyzer.analyze(graph, node.id, max_depth=max_depth)
        score = result.blast_radius_score / 100.0

        def resolve_names(node_ids):
            names = []
            for nid in node_ids:
                n = graph.get_node(nid)
                names.append(n.name if n else nid)
            return names

        directly_impacted = resolve_names(result.directly_impacted)
        indirectly_impacted = resolve_names(result.indirectly_impacted + result.tertiary_impacted)

        # Output
        if format == "json":
            click.echo(json.dumps({
                "service": service,
                "score": score,
                "directly_impacted": directly_impacted,
                "indirectly_impacted": indirectly_impacted,
                "total_impacted": result.total_impacted,
                "critical_path_count": result.critical_path_count,
            }, indent=2))
        elif format == "csv":
            # CSV output
            click.echo("service,score,directly_impacted,indirectly_impacted")
            click.echo(f"{service},{score:.2f},{len(directly_impacted)},{len(indirectly_impacted)}")
        else:
            # Table output
            table = Table(title=f"Blast Radius Analysis: {service}")
            table.add_column("Metric", style="cyan")
            table.add_column("Value", style="green")

            table.add_row("Blast Radius Score", f"{score:.1%}")
            table.add_row("Risk Level", get_risk_level(score))
            table.add_row("Directly Impacted", str(len(directly_impacted)))
            table.add_row("Indirectly Impacted", str(len(indirectly_impacted)))

            console.print(table)

            if directly_impacted:
                console.print("\n[bold]Directly Impacted Services:[/bold]")
                for name in directly_impacted[:5]:
                    console.print(f"  • {name}")

    except Exception as e:
        console.print(f"❌ Error: {e!s}", style="red")
        sys.exit(1)


@cli.command()
@click.argument("graph_file", type=click.Path(exists=True))
@click.option("--limit", "-l", default=10, type=int, help="Number of services to show")
@click.option("--format", "-f", default="table", type=click.Choice(["table", "json"]))
def criticality(graph_file: str, limit: int, format: str):
    """Rank services by criticality"""
    try:
        # Load graph
        with open(graph_file) as f:
            graph = Graph.from_json(f.read())

        # Score (real Rust engine, via pyblastradius._core). score_all()
        # already returns results sorted by criticality_score descending.
        #
        # The Rust engine scores 0-100 (src/analysis/criticality.rs); the CLI
        # and API present 0-1, like blast_radius_score and the alert config.
        scores = CriticalityScorer.score_all(graph)[:limit]

        # Output
        if format == "json":
            data = [
                {"service": s.node_name, "score": s.criticality_score / 100.0}
                for s in scores
            ]
            click.echo(json.dumps(data, indent=2))
        else:
            table = Table(title="Service Criticality Ranking")
            table.add_column("Service", style="cyan")
            table.add_column("Criticality Score", style="green")
            table.add_column("Risk Level", style="yellow")

            for s in scores:
                table.add_row(
                    s.node_name,
                    f"{s.criticality_score / 100.0:.1%}",
                    get_risk_level(s.criticality_score / 100.0),
                )

            console.print(table)

    except Exception as e:
        console.print(f"❌ Error: {e!s}", style="red")
        sys.exit(1)


_SCENARIO_TO_FAILURE_TYPE = {
    "cascade": FailureType.Outage,
    "outage": FailureType.Outage,
    "degradation": FailureType.Degradation,
    "high-latency": FailureType.HighLatency,
    "high-error-rate": FailureType.HighErrorRate,
    "data-quality": FailureType.DataQualityIssue,
}


@cli.command()
@click.argument("graph_file", type=click.Path(exists=True))
@click.option("--target", "-t", required=True, help="Service to fail")
@click.option("--scenario", "-s", default="cascade", help="Failure scenario")
def simulate(graph_file: str, target: str, scenario: str):
    """Simulate service failure and cascade"""
    try:
        # Load graph
        with open(graph_file) as f:
            graph = Graph.from_json(f.read())

        node = graph.find_node_by_name(target)
        if node is None:
            raise ValueError(f"No node named '{target}' found in {graph_file}")

        failure_type = _SCENARIO_TO_FAILURE_TYPE.get(scenario.lower())
        if failure_type is None:
            raise ValueError(
                f"Unknown scenario '{scenario}'. Choose one of: "
                f"{', '.join(sorted(_SCENARIO_TO_FAILURE_TYPE))}"
            )

        console.print(f"🔴 Simulating {target} failure...")
        console.print(f"📊 Scenario: {scenario}")

        # Real Rust engine cascade simulation (pyblastradius._core.Simulator)
        result = Simulator.simulate(graph, node.id, failure_type)

        console.print(f"\n⚠️  Impacted Services: {result.estimated_impact_nodes}")
        for service in sorted(result.affected_services):
            console.print(f"  • {service}")

        console.print(
            f"\n⏱️  Estimated Recovery Time: {result.estimated_recovery_time_minutes} minutes"
        )
        console.print(f"💰 Business Impact Score: {result.business_impact_score:.1f}")

    except Exception as e:
        console.print(f"❌ Error: {e!s}", style="red")
        sys.exit(1)


@cli.command()
@click.argument("graph_file", type=click.Path(exists=True))
@click.option("--output", "-o", default="blast-radius.html", help="Output file")
@click.option("--format", "-f", default="interactive", type=click.Choice(["interactive", "dot", "json"]))
def visualize(graph_file: str, output: str, format: str):
    """Generate graph visualization"""
    try:
        # Load graph
        with open(graph_file) as f:
            graph = Graph.from_json(f.read())

        console.print(f"📊 Generating {format} visualization...")

        if format == "json":
            with open(output, "w") as f:
                f.write(graph.to_json())
        elif format == "dot":
            dot = graph.to_dot()
            with open(output, "w") as f:
                f.write(dot)
        else:
            # Generate interactive HTML
            html = generate_interactive_html(graph)
            with open(output, "w") as f:
                f.write(html)

        console.print(f"✅ Visualization saved to: {output}")

    except Exception as e:
        console.print(f"❌ Error: {e!s}", style="red")
        sys.exit(1)


@cli.command()
@click.option(
    "--graph",
    "graph_file",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Graph from `pyblastradius scan` (default: build it from the findings' lineage)",
)
@click.option(
    "--findings",
    "findings",
    multiple=True,
    required=True,
    help="PAIF document, PyTaskWireCheck merged report, or a directory of *.paif.json (repeatable)",
)
@click.option("--max-depth", "-d", default=3, type=int, help="Max cascade depth")
@click.option("--output", "-o", default=None, help="PAIF output path (default: stdout)")
@click.option(
    "--fail-on",
    type=click.Choice(["critical", "high", "medium", "low", "info", "never"]),
    default="never",
    show_default=True,
    help="Exit 1 when a finding is at least this severe",
)
def assess(graph_file, findings, max_depth, output, fail_on):
    """Blast radius of every resource other tools reported on, as PAIF.

    Reads the other tools' PAIF findings, matches each resource to a graph
    node, and reports how far a failure there reaches (BLAST.IMPACT), plus
    single points of failure. Exit codes: 0 ok, 1 --fail-on reached,
    2 unreadable input.
    """
    from ._paif import SEVERITIES, otel_span
    from .paif_bridge import FindingsError, graph_from_findings, load_findings
    from .paif_bridge import assess as run_assess

    try:
        docs = load_findings(findings)
        base = None
        if graph_file:
            with open(graph_file) as f:
                base = Graph.from_json(f.read())
        graph = graph_from_findings(docs, into=base)
    except (FindingsError, OSError, ValueError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(2)
    inputs = [str(p) for p in findings] + ([graph_file] if graph_file else [])
    doc = run_assess(graph, docs, max_depth=max_depth, command=["pyblastradius", *sys.argv[1:]], inputs=inputs)
    with otel_span("pyblastradius.assess", doc):
        pass
    try:
        doc.write(output)
    except OSError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(2)
    click.echo(
        f"{len(doc.findings)} finding(s); {doc.provenance['matched_resources']} resource(s) matched to "
        f"graph nodes, {len(doc.provenance['unmatched_resources'])} not in the graph",
        err=True,
    )
    if fail_on != "never":
        limit = SEVERITIES.index(fail_on)
        if any(SEVERITIES.index(f["severity"]) <= limit for f in doc.findings):
            sys.exit(1)


def get_risk_level(score: float) -> str:
    """Get risk level from score"""
    if score < 0.2:
        return "🟢 Low"
    elif score < 0.5:
        return "🟡 Medium"
    elif score < 0.8:
        return "🟠 High"
    else:
        return "🔴 Critical"


def generate_interactive_html(graph: Graph) -> str:
    """Generate interactive HTML visualization"""
    # Simple HTML with graph data
    nodes = [{"id": node.id, "label": node.name} for node in graph.nodes()]
    edges = [{"source": e.source, "target": e.target} for e in graph.edges()]

    return f"""<!DOCTYPE html>
<html>
<head>
    <title>Blast Radius Graph</title>
    <style>
        body {{ font-family: sans-serif; margin: 20px; }}
        #graph {{ border: 1px solid #ccc; width: 100%; height: 600px; }}
        .info {{ margin-top: 20px; }}
    </style>
</head>
<body>
    <h1>Blast Radius Graph</h1>
    <p>Services: {len(nodes)} | Dependencies: {len(edges)}</p>
    <div id="graph"></div>
    <div class="info">
        <h2>Graph Data</h2>
        <pre>{json.dumps({"nodes": nodes, "edges": edges}, indent=2)}</pre>
    </div>
</body>
</html>"""


@cli.command()
@click.option("--host", "-h", default="127.0.0.1", help="Server host")
@click.option("--port", "-p", default=8080, type=int, help="Server port")
def server(host: str, port: int):
    """Start REST API server"""
    try:
        from pyblastradius.server import run_server
        console.print("🚀 Starting PyBlastRadius server...")
        console.print(f"📡 Listening on {host}:{port}")
        console.print(f"📚 API docs: http://{host}:{port}/docs")
        run_server(host, port)
    except ImportError:
        console.print(
            "❌ FastAPI is required for REST API. Install with:\n"
            "   pip install fastapi uvicorn",
            style="red"
        )
        sys.exit(1)
    except Exception as e:
        console.print(f"❌ Error: {e!s}", style="red")
        sys.exit(1)


@cli.command("family")
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
@click.option(
    "--inbox", metavar="DIR", help="Findings inbox to read (default: PAIF_OUTPUT_DIR)."
)
@click.option(
    "--no-probe",
    is_flag=True,
    help="Do not run '<tool> --version' for tools found only on PATH.",
)
def family_command(as_json: bool, inbox: "str | None", no_probe: bool) -> None:
    """Show which family tools are installed, what they cover, and their latest reports."""
    code = _family.run("PyBlastRadius", inbox=inbox, as_json=as_json, probe=not no_probe)
    click.get_current_context().exit(code)


def main():
    """Entry point"""
    cli()


if __name__ == "__main__":
    main()
