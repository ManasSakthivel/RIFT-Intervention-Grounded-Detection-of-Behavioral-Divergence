"""Leave-one-cluster-out CV harness for v4.1 decision rules (clusters = system x fault_type over the pooled dev data)."""
from __future__ import annotations

import datetime
import glob
import json
import os
from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from .rule import LAM, DecisionRule, cluster_of, config_hash, config_id

CACHE = "/root/testproj/cache/v4_1_features"


def load_records(cache: str = CACHE, suites=("RE1", "RE2")) -> List[Dict[str, Any]]:
    out = []
    for s in suites:
        for f in sorted(glob.glob(os.path.join(cache, s, "*.json"))):
            out.append(json.load(open(f)))
    return out


def _top1_ok(r) -> bool:
    return bool(r["ranking"]) and r["ranking"][0] == r["true_root"]


def v4_reference_decisions(train: Sequence[Mapping], test: Sequence[Mapping], C: float = 0.1) -> List[bool]:
    """Frozen v4 abstainer (src.rift.attribution_v4.abstain.calibrate, C=0.1) refitted on `train` instead of the 120 RE1 calib cases."""
    from src.rift.attribution_v4.abstain import calibrate
    ab, _, _ = calibrate([r["conf"] for r in train], [_top1_ok(r) for r in train], C=C)
    return [bool(ab.decide(r["conf"])) and not r.get("error") for r in test]


def loco(records: Sequence[Mapping], config: Mapping[str, Any] = None, reference: bool = False, lam: float = LAM) -> Dict[str, Any]:
    cl = np.asarray([cluster_of(r) for r in records])
    ans = np.zeros(len(records), bool)
    for c in sorted(set(cl)):
        te = np.where(cl == c)[0]
        tr = np.where(cl != c)[0]
        train, test = [records[i] for i in tr], [records[i] for i in te]
        if reference:
            dec = v4_reference_decisions(train, test)
        else:
            rule = DecisionRule(config).fit(train)
            dec = [rule.decide(r)["answer"] for r in test]
        ans[te] = dec
    return metrics(records, ans, cl, lam)


def metrics(records, ans, cl, lam=LAM) -> Dict[str, Any]:
    ok = np.asarray([_top1_ok(r) for r in records])
    cor = ans & ok
    wrong = ans & ~ok
    u = cor.astype(float) - lam * wrong
    per = {}
    for c in sorted(set(cl)):
        m = cl == c
        per[c] = {"n": int(m.sum()), "U": float(u[m].mean()), "cov": float(ans[m].mean()), "ncorrect": int(cor[m].sum()), "nanswered": int(ans[m].sum())}
    na = int(ans.sum())
    return {"n": len(records), "utility": float(u.mean()), "utility_cluster_avg": float(np.mean([v["U"] for v in per.values()])),
            "coverage": float(ans.mean()), "precision": float(cor.sum() / na) if na else None, "n_answered": na, "n_correct": int(cor.sum()),
            "n_wrong": int(wrong.sum()), "top1_acc_all": float(ok.mean()), "per_cluster": per}


def log_config(path: str, config: Mapping[str, Any], res: Mapping[str, Any], arm: str = "candidate") -> None:
    """Append-only config log (one JSON per line)."""
    rec = {"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "arm": arm, "config": config,
           "config_id": config_id(config) if arm == "candidate" else "v4_reference_refit", "config_hash": config_hash(config) if config else None,
           "cv_utility": res["utility"], "cv_utility_cluster_avg": res["utility_cluster_avg"], "cv_coverage": res["coverage"],
           "cv_precision": res["precision"], "cv_n_answered": res["n_answered"], "cv_n_correct": res["n_correct"], "cv_n_wrong": res["n_wrong"],
           "n_cases": res["n"], "per_cluster": {k: [round(v["U"], 4), round(v["cov"], 4)] for k, v in res["per_cluster"].items()}}
    with open(path, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
