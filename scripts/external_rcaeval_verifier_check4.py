"""Independent verifier recomputation (Subagent D). Does not import repo analysis code."""
import json, glob, os, collections, sys
import numpy as np

ROOT = sys.argv[1]
PC = os.path.join(ROOT, "artifacts/external_rcaeval/per_case")
methods = sorted(os.listdir(PC))
smoke = json.load(open(os.path.join(ROOT, "artifacts/external_rcaeval/smoke_ids.json")))["ids"]
LAM, KAP = 2.0, 0.05

recs = {}
problems = []
for m in methods:
    files = sorted(glob.glob(f"{PC}/{m}/*.json"))
    rr = [json.load(open(f)) for f in files]
    for f, r in zip(files, rr):
        base = os.path.basename(f)[:-5]
        if base != r["case_id"]:
            problems.append(("name!=case_id", m, base, r["case_id"]))
        if r["method"] != m:
            problems.append(("method mismatch", m, base, r["method"]))
        if base in smoke or r["case_id"] in smoke:
            problems.append(("SMOKE IN PER_CASE", m, base))
        # recompute flags from raw predicted/true
        ans = bool(r["answered"])
        corr = ans and (r["predicted_root"] == r["true_root"])
        uns = ans and not corr
        if corr != bool(r["correct"]) or uns != bool(r["unsafe"]):
            problems.append(("flag mismatch", m, base))
    recs[m] = rr
print("methods", methods, "counts", {m: len(v) for m, v in recs.items()})
ids = {m: sorted(r["case_id"] for r in v) for m, v in recs.items()}
print("same case set across methods:", all(ids[m] == ids[methods[0]] for m in methods))
print("problems:", problems)

# numpy smoke-rule check
allids = sorted(set(ids[methods[0]]) | set(smoke))
print("universe size", len(allids))
idx = np.random.default_rng(7).choice(len(allids), size=5, replace=False)
print("smoke rule reproduces:", [allids[i] for i in idx] == smoke, [allids[i] for i in idx])


def per_case_U(r, lam=LAM, kap=KAP):
    ans = bool(r["answered"]); corr = ans and r["predicted_root"] == r["true_root"]
    u = 1.0 if corr else (-lam if ans else 0.0)
    return u - kap * r["n_do"]


out = {}
for m in methods:
    rr = recs[m]; N = len(rr)
    A = sum(bool(r["answered"]) for r in rr)
    C = sum(bool(r["answered"]) and r["predicted_root"] == r["true_root"] for r in rr)
    S = A - C
    U = np.mean([per_case_U(r) for r in rr])
    err = sum(1 for r in rr if r["error"])
    out[m] = dict(N=N, answered=A, correct=C, unsafe=S, cov=A / N, prec=(C / A if A else None), ac1=C / N,
                  unsafe_rate=S / N, U=float(U), errors=err, n_do_nonzero=sum(r["n_do"] != 0 for r in rr))
    print(m, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out[m].items()})

# per system
print("\nPer system U/cov/prec")
for m in ["V3-OBS", "V3-OBS-TOP15", "B0-EARLIEST", "BARO", "CIRCA"]:
    for s in ["ob", "ss", "tt"]:
        rr = [r for r in recs[m] if r["system"] == s]
        A = sum(bool(r["answered"]) for r in rr); C = sum(bool(r["answered"]) and r["predicted_root"] == r["true_root"] for r in rr)
        print(m, s, len(rr), "cov %.3f" % (A / len(rr)), "prec", (round(C / A, 3) if A else None), "U %.3f" % np.mean([per_case_U(r) for r in rr]))

# reasons
for m in ["V3-OBS", "V3-OBS-STRICT", "V3-OBS-TOP15"]:
    c = collections.Counter(r.get("abstain_reason") for r in recs[m])
    print("\nreasons", m, dict(c))
    cs = collections.Counter((r["system"], r.get("abstain_reason")) for r in recs[m])
    print("  by system", dict(sorted(cs.items(), key=lambda kv: str(kv[0]))))
t = recs["V3-OBS-TOP15"]
print("TOP15 true_root_in_passed=False:", sum(r.get("true_root_in_passed") is False for r in t),
      "by system", dict(collections.Counter(r["system"] for r in t if r.get("true_root_in_passed") is False)),
      "n_services>15:", sum(r["n_services"] > 15 for r in t),
      "false among >15:", sum(r["n_services"] > 15 and r.get("true_root_in_passed") is False for r in t),
      "TT n:", sum(r["system"] == "tt" for r in t))
print("system sizes", collections.Counter(r["system"] for r in t))
print("CIRCA errors by system", collections.Counter(r["system"] for r in recs["CIRCA"] if r["error"]),
      collections.Counter(r["error"][:60] for r in recs["CIRCA"] if r["error"]))
# independent check: V3-OBS answered cases are all ob?
print("V3-OBS answered by system", collections.Counter(r["system"] for r in recs["V3-OBS"] if r["answered"]))

# cluster bootstrap (own implementation)
B, SEED = 4000, 7
base = {r["case_id"]: r for r in recs["ALWAYS-ABSTAIN"]}
case_order = sorted(base)
keys = sorted({(base[c]["system"], base[c]["fault_type"]) for c in case_order})
kix = {k: i for i, k in enumerate(keys)}
cl = np.array([kix[(base[c]["system"], base[c]["fault_type"])] for c in case_order])
K = len(keys); print("\nclusters", K)
sizes = np.bincount(cl, minlength=K).astype(float)
rng = np.random.default_rng(SEED)
draw = rng.integers(0, K, size=(B, K))
den = sizes[draw].sum(1)


def Uvec(m, lam=LAM):
    d = {r["case_id"]: per_case_U(r, lam) for r in recs[m]}
    return np.array([d[c] for c in case_order])


def ci(v):
    S = np.bincount(cl, weights=v, minlength=K)
    th = S[draw].sum(1) / den
    return float(S.sum() / sizes.sum()), np.percentile(th, [2.5, 97.5])


for m in methods:
    pt, (lo, hi) = ci(Uvec(m))
    print(f"U {m:16s} {pt:+.3f} [{lo:+.3f},{hi:+.3f}]")
print("paired dU V3-OBS minus X")
for x in methods:
    if x == "V3-OBS":
        continue
    pt, (lo, hi) = ci(Uvec("V3-OBS") - Uvec(x))
    print(f"  vs {x:16s} {pt:+.3f} [{lo:+.3f},{hi:+.3f}]")
print("lambda grid dU vs ALWAYS-ABSTAIN (kappa .05)")
for lam in [0.25, 0.5, 1, 1.5, 2, 3, 4, 5]:
    pt, (lo, hi) = ci(Uvec("V3-OBS", lam) - Uvec("ALWAYS-ABSTAIN", lam))
    print(f"  lam={lam}: {pt:+.3f} lo {lo:+.3f}")
# AC@1 CIs
for m in methods:
    v = np.array([1.0 if (r["answered"] and r["predicted_root"] == r["true_root"]) else 0.0 for r in sorted(recs[m], key=lambda r: r["case_id"])])
    pt, (lo, hi) = ci(v)
    print(f"AC@1 {m:16s} {pt:.3f} [{lo:.3f},{hi:.3f}]")
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "verifier_check4_out.json"), "w"), indent=1)
