"""Smoke tests for all 8 Matplotlib charts.

Ensures each chart can be rendered headlessly with the Agg backend,
including empty/offline/corner cases.
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")  # headless rendering

import pandas as pd
import pytest

from raftviz.charts import (
    topology_figure,
    log_composition_figure,
    log_map_figure,
    replication_figure,
    replication_history_figure,
    session_latency_figure,
    leadership_timeline_figure,
    term_history_figure,
)
from raftviz.models import NodeStatus


# ---- Topology -------------------------------------------------------------------------------------------

def test_topology_figure_renders():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
        3: NodeStatus(node_id=3, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
    }
    verdict = type("V", (), {"severity": "healthy", "title": "Observed healthy", "leader_id": 1, "majority": 2})()
    fig = topology_figure(latest=nodes, verdict=verdict, node_ids=[1, 2, 3], figsize=(8, 4))
    assert fig is not None
    assert fig.get_size_inches()[0] > 0
    assert fig.get_size_inches()[1] > 0


def test_topology_figure_empty():
    verdict = type("V", (), {"severity": "healthy", "title": "Observed healthy", "leader_id": None, "majority": 2})()
    fig = topology_figure(latest={}, verdict=verdict, node_ids=[], figsize=(8, 4))
    assert fig is not None


# ---- Replication ---------------------------------------------------------------------------------------

def test_replication_figure_renders():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2,
                      commit_index=5, last_applied=5, log_length=10),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2,
                      commit_index=3, last_applied=3, log_length=10),
        3: NodeStatus(node_id=3, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2,
                      commit_index=4, last_applied=4, log_length=10),
    }
    verdict = type("V", (), {"severity": "healthy", "title": "Observed healthy", "leader_id": 1, "majority": 2})()
    fig = replication_figure(latest=nodes, node_ids=[1, 2, 3], figsize=(12, 4))
    assert fig is not None


def test_replication_figure_missing_data():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2,
                      commit_index=5, last_applied=5, log_length=10),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=False, role=None, term=None,
                      commit_index=None, last_applied=None, log_length=None),
        3: NodeStatus(node_id=3, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2,
                      commit_index=4, last_applied=4, log_length=10),
    }
    verdict = type("V", (), {"severity": "degraded", "title": "Quorum unconfirmed", "leader_id": 1, "majority": 2})()
    fig = replication_figure(latest=nodes, node_ids=[1, 2, 3], figsize=(12, 4))
    assert fig is not None


# ---- Leadership Timeline -----------------------------------------------------------------------------

def test_leadership_timeline_figure_renders():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
        3: NodeStatus(node_id=3, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
    }
    df = pd.DataFrame({
        "sample_time": [pd.Timestamp.now()] * 3,
        "node_id": [1, 2, 3],
        "role": ["leader", "follower", "follower"],
        "term": [2, 2, 2],
    })
    fig = leadership_timeline_figure(samples_df=df, node_ids=[1, 2, 3], figsize=(12, 4))
    assert fig is not None


def test_leadership_timeline_figure_no_election():
    """No leadership changes should still render."""
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
        3: NodeStatus(node_id=3, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
    }
    df = pd.DataFrame({
        "sample_time": [pd.Timestamp.now()] * 3,
        "node_id": [1, 2, 3],
        "role": ["leader", "follower", "follower"],
        "term": [2, 2, 2],
    })
    fig = leadership_timeline_figure(samples_df=df, node_ids=[1, 2, 3], figsize=(12, 4))
    assert fig is not None


# ---- Term History ------------------------------------------------------------------------------------

def test_term_history_figure_renders():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2),
    }
    df = pd.DataFrame({
        "sample_time": [pd.Timestamp.now()] * 2,
        "node_id": [1, 2],
        "role": ["leader", "follower"],
        "term": [2, 2],
    })
    fig = term_history_figure(samples_df=df, node_ids=[1, 2], figsize=(6, 3))
    assert fig is not None


# ---- Replication History -----------------------------------------------------------------------------

def test_replication_history_figure_renders():
    nodes = {
        1: NodeStatus(node_id=1, sampled_at=pd.Timestamp.now(), reachable=True, role="leader", term=2,
                      commit_index=5, last_applied=5, log_length=10),
        2: NodeStatus(node_id=2, sampled_at=pd.Timestamp.now(), reachable=True, role="follower", term=2,
                      commit_index=3, last_applied=3, log_length=10),
    }
    df = pd.DataFrame({
        "sample_time": [pd.Timestamp.now()] * 2,
        "node_id": [1, 2],
        "commit_index": [5, 3],
        "last_applied": [5, 3],
        "log_length": [10, 10],
    })
    fig = replication_history_figure(samples_df=df, node_ids=[1, 2], figsize=(12, 4))
    assert fig is not None


# ---- Session Latency ---------------------------------------------------------------------------------

def test_latency_figure_renders():
    traces = [
        type("R", (), {"attempt": 1, "duration_ms": 150, "outcome": "success", "http_status": 200, "error": None, "leader_hint": None, "node_id": 1, "endpoint": "/kv/set", "started_at": pd.Timestamp.now()})(),
        type("R", (), {"attempt": 2, "duration_ms": 200, "outcome": "redirect", "http_status": 409, "error": None, "leader_hint": 2, "node_id": 1, "endpoint": "/kv/set", "started_at": pd.Timestamp.now()})(),
        type("R", (), {"attempt": 3, "duration_ms": 180, "outcome": "success", "http_status": 200, "error": None, "leader_hint": None, "node_id": 2, "endpoint": "/kv/set", "started_at": pd.Timestamp.now()})(),
    ]
    fig = session_latency_figure(traces=traces, figsize=(6, 3))
    assert fig is not None


def test_latency_figure_empty():
    traces = []
    fig = session_latency_figure(traces=traces, figsize=(6, 3))
    assert fig is not None


# ---- Log Map ----------------------------------------------------------------------------------------

def test_log_map_figure_renders():
    from raftviz.persistence import ReadOnlyStateInspector
    data_dir = "fixtures/data"
    inspector = ReadOnlyStateInspector(data_dir, [1, 2, 3])
    snaps = inspector.read_all()
    fig = log_map_figure(snapshots=snaps, node_ids=[1, 2, 3], window=40, figsize=(12, 4))
    assert fig is not None


def test_log_map_figure_empty():
    fig = log_map_figure(snapshots={}, node_ids=[], window=40, figsize=(12, 4))
    assert fig is not None


# ---- Log Composition --------------------------------------------------------------------------------

def test_log_composition_figure_renders():
    from raftviz.persistence import ReadOnlyStateInspector
    data_dir = "fixtures/data"
    inspector = ReadOnlyStateInspector(data_dir, [1, 2, 3])
    snaps = inspector.read_all()
    fig = log_composition_figure(snapshots=snaps, node_ids=[1, 2, 3], figsize=(6, 3))
    assert fig is not None


def test_log_composition_figure_empty():
    fig = log_composition_figure(snapshots={}, node_ids=[], figsize=(6, 3))
    assert fig is not None

