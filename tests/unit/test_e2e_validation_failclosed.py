"""Unit tests for fail-closed validation gating in RIFTEndToEndRunner (H1).

Enforces the invariant:
A run whose validation stage fails (e.g. 0/3, 1/3, 2/3 probes valid) must NOT
end final_state=PASS, must NOT produce CID evidence or attribution, and must
ABSTAIN with an explicit recorded reason ('VALIDATION_FAILED: k/n probes valid').
Only 3/3 (100% valid probes) may proceed to CID/EBD and reach PASS.
"""
from __future__ import annotations

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from src.rift.pipeline.e2e_runner import RIFTEndToEndRunner


class _ControlledTelemetry:
    """Telemetry double that allows controlling validity of probes 0, 1, 2.

    Graph topology: A -> B, and node C (isolated).
    - Call 1 (OBSERVE): A, B, C all have anomalous spikes after midpoint, so all 3
      are candidate anomalies and selected by MSIS for probing.
    - Calls 2, 3, 4 (probes):
      If probe i is in invalid_probes, all metric streams are shifted by +50.0,
      causing non-descendant checks in clean_window to fail.
      If probe i is valid, streams remain at baseline, satisfying clean_window.
    """
    is_live = False

    def __init__(self, invalid_probes: set[int], seed: int = 42):
        self.invalid_probes = invalid_probes
        self.seed = seed
        self.calls = 0

    def collect(self, services, window_s=300.0, **kw):
        self.calls += 1
        rng = np.random.default_rng(self.seed + self.calls)
        n = int(window_s / 10)
        t = [float(i * 10) for i in range(n)]
        out = {}

        if self.calls == 1:
            # OBSERVE stage: all 3 services are anomalous
            for s in services:
                v = rng.normal(50.0, 5.0, n)
                v[n // 2:] += 60.0
                out[s] = pd.DataFrame({"time": t, "value": v})
            return out

        # Post-probe collection: probe index = self.calls - 2 (0, 1, 2)
        probe_idx = self.calls - 2
        for s in services:
            out[s] = pd.DataFrame({"time": t, "value": rng.normal(50.0, 5.0, n)})

        if probe_idx in self.invalid_probes:
            # Shift all streams to trigger clean_window failure on non-descendants
            for s in services:
                out[s] = pd.DataFrame({"time": t, "value": rng.normal(100.0, 5.0, n)})

        return out


def _make_runner(invalid_probes: set[int]) -> RIFTEndToEndRunner:
    g = nx.DiGraph()
    g.add_edge("A", "B")
    g.add_node("C")
    tele = _ControlledTelemetry(invalid_probes=invalid_probes)
    return RIFTEndToEndRunner(
        telemetry_source=tele,
        services=["A", "B", "C"],
        call_graph=g,
        dry_run=True,
        max_probes=3,
        post_window_s=300.0,
        observe_window_s=600.0,
        safety_kwargs={"max_blast_radius": 1.0, "max_sla_impact": 1.0},
    )


def test_validation_fail_closed_0_of_3_valid_abstains():
    """0/3 valid probes: must ABSTAIN, record reason, no CID stage, not PASS."""
    runner = _make_runner(invalid_probes={0, 1, 2})
    rec = runner.run()

    assert rec.final_state == "ABSTAINED"
    assert rec.final_state != "PASS"
    assert rec.attribution is None
    assert rec.attribution_confidence == "NONE"
    assert "VALIDATION_FAILED: 0/3 probes valid" in rec.notes
    assert "CID" not in [s.stage for s in rec.pipeline_stages]
    assert rec.ebd_results == []


def test_validation_fail_closed_1_of_3_valid_abstains():
    """1/3 valid probes: must ABSTAIN, record reason, no CID stage, not PASS."""
    runner = _make_runner(invalid_probes={0, 1})
    rec = runner.run()

    assert rec.final_state == "ABSTAINED"
    assert rec.final_state != "PASS"
    assert rec.attribution is None
    assert rec.attribution_confidence == "NONE"
    assert "VALIDATION_FAILED: 1/3 probes valid" in rec.notes
    assert "CID" not in [s.stage for s in rec.pipeline_stages]
    assert rec.ebd_results == []


def test_validation_fail_closed_2_of_3_valid_abstains():
    """2/3 valid probes: must ABSTAIN, record reason, no CID stage, not PASS."""
    runner = _make_runner(invalid_probes={0})
    rec = runner.run()

    assert rec.final_state == "ABSTAINED"
    assert rec.final_state != "PASS"
    assert rec.attribution is None
    assert rec.attribution_confidence == "NONE"
    assert "VALIDATION_FAILED: 2/3 probes valid" in rec.notes
    assert "CID" not in [s.stage for s in rec.pipeline_stages]
    assert rec.ebd_results == []


def test_validation_all_3_of_3_valid_reaches_pass():
    """3/3 valid probes: only 100% valid probes may proceed to CID and reach PASS."""
    runner = _make_runner(invalid_probes=set())
    rec = runner.run()

    assert rec.final_state == "PASS"
    assert rec.attribution is not None
    assert rec.attribution_confidence in ("DEFINITIVE", "PROBABLE", "CANDIDATE")
    assert "CID" in [s.stage for s in rec.pipeline_stages]
    assert len(rec.ebd_results) > 0
