import json
from rift.attribution_v4.costs import build_cost_table, load_cost_table, select_by_eig_per_cost
from rift.optimizer.cost_model import InterventionCandidate, InterventionCost


def _ic(svc, typ, eig):
    c = InterventionCandidate(svc, "v", typ, 1.0, 0.0)
    return InterventionCost(c, 0, 0, 0, 0, eig, eig, 1, 0, 0, True, "AUTONOMOUS")


def test_empty_table_flags_and_falls_back(tmp_path):
    cs = [_ic("a", "LATENCY", 0.5), _ic("b", "LATENCY", 0.9)]
    for tbl in (None, load_cost_table(str(tmp_path / "missing.json")),
                load_cost_table("artifacts/v4/costs/measured_costs.json")):
        r = select_by_eig_per_cost(cs, tbl)
        assert "costs_unmeasured" in r.flags and r.mode == "eig_only_fallback"
        assert r.selected.cost_item.candidate.service_id == "b"


def test_measured_costs_change_ranking(tmp_path):
    runs = [
        {"intervention_type": "LATENCY", "service": "a", "slo_latency_delta_ms": 10, "duration_s": 5, "rollback_s": 2, "unsafe_events": 0},
        {"intervention_type": "LATENCY", "service": "b", "slo_latency_delta_ms": 400, "duration_s": 120, "rollback_s": 60, "unsafe_events": 1},
        {"intervention_type": "LATENCY", "service": "b", "slo_latency_delta_ms": 600, "duration_s": 100, "rollback_s": 80, "unsafe_events": 0},
    ]
    f = tmp_path / "r.json"; f.write_text(json.dumps(runs))
    t = build_cost_table([str(f)])
    out = tmp_path / "t.json"; out.write_text(json.dumps(t))
    t = load_cost_table(str(out))
    assert {e["service"]: e["n_runs"] for e in t["entries"]} == {"a": 1, "b": 2}
    cs = [_ic("a", "LATENCY", 0.5), _ic("b", "LATENCY", 0.9), _ic("c", "LATENCY", 0.99)]
    r = select_by_eig_per_cost(cs, t)
    assert r.selected.cost_item.candidate.service_id == "a"   # cheaper wins despite lower EIG
    assert r.flags == ["partial_costs_unmeasured"] and r.ranked[-1].cost_source == "unmeasured"
    assert [x.cost_item.candidate.service_id for x in r.ranked] == [x.cost_item.candidate.service_id for x in select_by_eig_per_cost(cs, t).ranked]
