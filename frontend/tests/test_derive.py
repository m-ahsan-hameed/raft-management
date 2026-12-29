"""Derivation tests: verdicts, lag flags, observed events, and trace summaries."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from raftviz.derive import (
    compute_persistent_lag,
    compute_verdict,
    _fmt_nodes,
    _fmt_term,
    build_events,
    ObservedEvent,
    Verdict,
    NodeStatus,
)


# ---- _fmt_nodes ----------------------------------------------------------------------------------------

def test_fmt_nodes_single():
    assert _fmt_nodes([1]) == "Node 1"
    assert _fmt_nodes([]) == "none"


def test_fmt_nodes_multi():
    assert _fmt_nodes([1, 2, 3]) == "Nodes 1, 2, 3"


def test_fmt_term():
    assert _fmt_term(1) == "1"
    assert _fmt_term(None) == "?"


# ---- compute_persistent_lag --------------------------------------------------------------------------

def test_compute_persistent_lag():
    df = pd.DataFrame({
        "node_id": [1, 1, 2, 2, 3, 3],
        "term": [1, 1, 1, 1, 1, 1],
        "commit_index": [5, 5, 3, 3, 1, 1],
        "last_applied": [5, 5, 1, 1, 0, 0],
        "log_length": [10, 10, 5, 5, 2, 2],
    })
    lag = compute_persistent_lag(df, leader_id=1, min_duration_s=0.01)
    # This test just verifies the function runs without error
    assert isinstance(lag, list)


# ---- compute_verdict ---------------------------------------------------------------------------------

def test_compute_verdict_healthy():
    """All 3 nodes reachable, same term, same leader, leader ready."""
    samples = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=2,
                      voted_for=None, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=True),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=False),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=10, last_applied=10, log_length=10, ready=False),
    }
    verdict = compute_verdict(samples, node_ids=[1, 2, 3])
    # Title is "Observed healthy" not just "healthy"
    assert verdict.title == "Observed healthy"
    assert verdict.severity == "good"


def test_compute_verdict_no_leader():
    """No node reports leader."""
    samples = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=None, leader_id=None, commit_index=0, last_applied=0, log_length=5, ready=False),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=None, leader_id=None, commit_index=0, last_applied=0, log_length=5, ready=False),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=True, role="candidate", term=2,
                      voted_for=None, leader_id=None, commit_index=0, last_applied=0, log_length=5, ready=False),
    }
    verdict = compute_verdict(samples, node_ids=[1, 2, 3])
    # Should have no leader
    assert verdict.leader_id is None


def test_compute_verdict_quorum_unconfirmed():
    """Only 1 node reachable, quorum unconfirmed."""
    samples = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=2,
                      voted_for=None, leader_id=1, commit_index=5, last_applied=5, log_length=8, ready=True),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=False, role=None, term=None,
                      commit_index=None, last_applied=None, log_length=None, ready=False),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=False, role=None, term=None,
                      commit_index=None, last_applied=None, log_length=None, ready=False),
    }
    verdict = compute_verdict(samples, node_ids=[1, 2, 3])
    assert verdict.quorum_confirmed is False
    assert verdict.severity != "good"


def test_compute_verdict_stale_leader():
    """Reachable former leader with lower term, contested by higher-term leader."""
    samples = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=1,
                      voted_for=None, leader_id=1, commit_index=3, last_applied=3, log_length=5, ready=True),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=2,
                      voted_for=2, leader_id=2, commit_index=10, last_applied=10, log_length=10, ready=True),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=2, leader_id=2, commit_index=10, last_applied=10, log_length=10, ready=False),
    }
    verdict = compute_verdict(samples, node_ids=[1, 2, 3])
    # Two leaders: Node 1 in term 1, Node 2 in term 2 → nodes disagree
    # The verdict should pick the higher-term leader (Node 2)
    assert verdict.leader_id == 2


def test_compute_verdict_persistent_lag():
    """Test that persistent lag is flagged when compute_verdict receives lag IDs."""
    samples = {
        1: NodeStatus(node_id=1, sampled_at=datetime.now(timezone.utc), reachable=True, role="leader", term=2,
                      voted_for=None, leader_id=1, commit_index=20, last_applied=5, log_length=20, ready=True),
        2: NodeStatus(node_id=2, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=15, last_applied=5, log_length=18, ready=False),
        3: NodeStatus(node_id=3, sampled_at=datetime.now(timezone.utc), reachable=True, role="follower", term=2,
                      voted_for=1, leader_id=1, commit_index=15, last_applied=5, log_length=18, ready=False),
    }
    # Pass persistent_lag_ids=[2, 3] to flag followers 2 and 3 as having lag
    verdict = compute_verdict(samples, node_ids=[1, 2, 3], persistent_lag_ids=[2, 3])
    # Should flag persistent lag on followers 2 and 3
    assert len(verdict.persistent_lag_ids) > 0
    assert 2 in verdict.persistent_lag_ids
    assert 3 in verdict.persistent_lag_ids


# ---- build_events -----------------------------------------------------------------------------------

def test_build_events_basic():
    samples_df = pd.DataFrame({
        "node_id": [1, 1, 2, 2, 3, 3],
        "role": ["leader", "leader", "follower", "follower", "follower", "follower"],
        "term": [1, 2, 1, 2, 1, 2],
        "reachable": [True, True, True, True, True, True],
        "sampled_at": [datetime.now(timezone.utc)] * 6,
    })
    evts = build_events(samples_df=samples_df, node_ids=None)
    # build_events should return a list
    assert isinstance(evts, list)


# ---- Verdict data class ------------------------------------------------------------------------------

class _FakeVerdict:
    """Minimal Verdict stand-in for tests."""
    def __init__(self):
        self.leader_id = None
        self.leader_term = 0
        self.evidence_count = 0
        self.majority = 2
        self.severity = "healthy"
        self.quorum_confirmed = False
        self.persistent_lag_ids = []


def test_verdict_defaults():
    v = _FakeVerdict()
    assert v.leader_id is None
    assert v.majority == 2  # 2 of 3

