import numpy as np
from src.rift.attribution_v4 import topology as T


def test_owner_mapping():
    assert T.owner_of("ss", "carts-db") == "carts-db"
    assert T.owner_of("ss", "front") == "front-end"
    assert T.owner_of("tt", "ts-order-mongo") == "ts-order-service"
    assert T.owner_of("tt", "192-168-25-221-9100") is None
    assert T.owner_of("ob", "main") is None
    assert T.owner_of("ob", "redis") == "redis-cart"


def test_forbidden_and_mediator_rule():
    # adservice and cartservice do not talk directly (both only talk to frontend)
    kept = ["adservice", "cartservice", "frontend"]
    f = T.forbidden_pairs("ob", kept)
    assert frozenset(("adservice", "cartservice")) in f
    assert frozenset(("adservice", "frontend")) not in f
    # with the mediator frontend dropped they are marginally dependent -> allowed
    assert frozenset(("adservice", "cartservice")) not in T.forbidden_pairs("ob", ["adservice", "cartservice"])
    # unmappable nodes constrain nothing
    assert not T.forbidden_pairs("ob", ["adservice", "main"])


def test_apply_forbidden_removes_edge():
    v = ["a", "b", "c"]
    adj = np.array([[0, 2, 2], [2, 0, 2], [2, 2, 0]])
    out = T.apply_forbidden(adj, v, {frozenset(("a", "c"))})
    assert out[0, 2] == 0 and out[2, 0] == 0 and out[0, 1] == 2 and adj[0, 2] == 2


def test_topology_files_flagged_external():
    for s in ("ob", "ss", "tt"):
        t = T.load_topology(s)
        assert t["external_knowledge"] is True and t["sources"] and t["edges"]


def test_forbidden_edge_absent_from_fci_pag():
    import pandas as pd
    from src.rift.attribution_v4.pipeline import V4Config, extract_features
    rng = np.random.default_rng(0)
    n = 200
    t = np.arange(n) * 10.0
    # three services; adservice & cartservice highly dependent (spurious adjacency) -> forbidden by topology
    z = rng.normal(size=n)
    mk = lambda x: pd.DataFrame({"time": 100.0 + t, "value": np.abs(x)})
    metrics = {"adservice": mk(z), "cartservice": mk(z + 0.1 * rng.normal(size=n)), "frontend": mk(rng.normal(size=n))}
    stats = {s: {"mean": 0.0, "std": 1.0} for s in metrics}
    obs = {"metrics": metrics, "baseline_stats": stats, "incident_window": (100.0, 100.0 + t[-1]), "services": sorted(metrics)}
    off = extract_features(obs, "ob", V4Config(k=5, topology=False))
    on = extract_features(obs, "ob", V4Config(k=5, topology=True))
    assert on["n_forbidden"] >= 1 and on["n_edges"] <= off["n_edges"]
    assert off["n_edges"] >= 1


def test_max_mediators_limits_dropped_paths():
    # tt: ts-auth-service -> ts-user-service -> ts-cancel-service chain (user is the mediator)
    kept = ["ts-auth-service", "ts-cancel-service"]
    assert not T.forbidden_pairs("tt", kept, max_mediators=None) & {frozenset(kept)}
    assert frozenset(kept) not in T.forbidden_pairs("tt", kept, max_mediators=1)
    assert frozenset(kept) in T.forbidden_pairs("tt", kept, max_mediators=0)
