"""Airflow discovery through the Python binding and ``scan airflow://``.

The parser itself is unit-tested in ``src/discovery/airflow.rs``; these tests
cover what users run: the compiled ``pyblastradius.AirflowDiscoverer`` and the
CLI source. Discovery only maps DAGs into the dependency graph (tasks, their
order, and the databases and tables they touch) so failures can be traced
downstream. It does not validate DAGs: for that (catchup, retries, sensors,
idempotency, secrets in code, and dozens more rules) use PyAirflowTester.
"""

from __future__ import annotations

import json

from click.testing import CliRunner

import pyblastradius as pbr
from pyblastradius.cli import cli

ORDERS_DAG = """
from datetime import datetime
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.providers.postgres.operators.postgres import PostgresOperator

with DAG(dag_id="orders_daily", start_date=datetime(2024, 1, 1), schedule="@daily") as dag:
    extract = PythonOperator(task_id="extract", python_callable=print)
    load = PostgresOperator(
        task_id="load",
        postgres_conn_id="warehouse",
        sql="INSERT INTO analytics.orders SELECT * FROM raw.orders",
    )
    report = PythonOperator(task_id="report", python_callable=print)
    extract >> load >> report
"""

CHAIN_DAG = """
from airflow import DAG
from airflow.models.baseoperator import chain
from airflow.operators.empty import EmptyOperator

dag = DAG("nightly", schedule=None)
a = EmptyOperator(task_id="a", dag=dag)
b = EmptyOperator(task_id="b", dag=dag)
c = EmptyOperator(task_id="c", dag=dag)
chain(a, b, c)
"""


def _dags(tmp_path, **files):
    folder = tmp_path / "dags"
    folder.mkdir()
    for name, content in files.items():
        (folder / name).write_text(content)
    return folder


def _names(graph):
    return {node.name: node for node in graph.nodes()}


def _edges(graph):
    by_id = {node.id: node.name for node in graph.nodes()}
    return {(by_id[e.source], by_id[e.target]) for e in graph.edges()}


def test_tasks_order_and_external_systems(tmp_path):
    folder = _dags(
        tmp_path, **{"orders.py": ORDERS_DAG, "helpers.py": "def util():\n    return 1\n"}
    )

    graph = pbr.AirflowDiscoverer(dag_folder=str(folder)).discover()
    nodes = _names(graph)

    assert {
        "orders_daily",
        "orders_daily.extract",
        "orders_daily.load",
        "orders_daily.report",
    } <= set(nodes)
    # helpers.py is not a DAG file and adds nothing
    assert not any("util" in name for name in nodes)
    edges = _edges(graph)
    assert ("orders_daily.extract", "orders_daily.load") in edges
    assert ("orders_daily.load", "orders_daily.report") in edges
    assert ("orders_daily.report", "orders_daily.load") not in edges
    # the systems the load task touches become nodes, so a warehouse outage
    # reaches this DAG in the blast radius
    assert str(nodes["warehouse"].node_type) == "NodeType.Database"
    assert {"analytics.orders", "raw.orders"} <= set(nodes)


def test_failure_upstream_reaches_downstream_tasks(tmp_path):
    folder = _dags(tmp_path, **{"orders.py": ORDERS_DAG})
    graph = pbr.AirflowDiscoverer(dag_folder=str(folder)).discover()
    nodes = _names(graph)
    assert graph.has_path(nodes["orders_daily.extract"].id, nodes["orders_daily.report"].id)
    assert not graph.has_path(nodes["orders_daily.report"].id, nodes["orders_daily.extract"].id)


def test_chain_and_several_dags_in_one_folder(tmp_path):
    folder = _dags(tmp_path, **{"orders.py": ORDERS_DAG, "nightly.py": CHAIN_DAG})
    graph = pbr.AirflowDiscoverer(dag_folder=str(folder)).discover()
    edges = _edges(graph)
    assert ("nightly.a", "nightly.b") in edges and ("nightly.b", "nightly.c") in edges
    assert "orders_daily" in _names(graph)


def test_path_alias_and_empty_folder(tmp_path):
    folder = _dags(tmp_path, **{"orders.py": ORDERS_DAG})
    assert pbr.AirflowDiscoverer(path=str(folder)).discover().node_count() > 0
    empty = tmp_path / "empty"
    empty.mkdir()
    assert pbr.AirflowDiscoverer(dag_folder=str(empty)).discover().node_count() == 0


def test_scan_airflow_source_writes_the_graph(tmp_path):
    folder = _dags(tmp_path, **{"orders.py": ORDERS_DAG})
    output = tmp_path / "graph.json"

    result = CliRunner().invoke(
        cli, ["scan", f"airflow://dag_folder={folder}", "--output", str(output)]
    )

    assert result.exit_code == 0, result.output
    graph = pbr.Graph.from_json(output.read_text())
    assert "orders_daily.load" in _names(graph)
    assert json.loads(output.read_text())["nodes"]


def test_scan_reports_a_missing_dag_folder(tmp_path):
    output = tmp_path / "graph.json"
    missing = tmp_path / "no-such-dags"

    result = CliRunner().invoke(
        cli, ["scan", f"airflow://dag_folder={missing}", "--output", str(output)]
    )

    # Reported, not passed off as an Airflow deployment with no DAGs.
    assert "does not exist" in result.output
    assert "no-such-dags" in result.output
    assert result.exit_code == 2, result.output
