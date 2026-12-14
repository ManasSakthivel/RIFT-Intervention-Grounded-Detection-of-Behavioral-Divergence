#!/usr/bin/env python3
"""Regenerate every v4 paper table/figure from per-case artifacts (DRAFT; new file, not part of the frozen hash set).

  v4_report.py [--out artifacts/v4/report] [--skip-test] [--skip-live] [--live-dirs D ...]

Steps (each independent; a missing input is reported, never invented):
  1. test split:  scripts/v4_analyze.py --split test            -> artifacts/v4/analysis/test/
  2. live:        scripts/v4_live_analyze.py <live dirs>        -> artifacts/v4/live/analysis/confirmatory/ (default dir artifacts/v4/live/matrix)
  3. ablations:   artifacts/v4/config_log.jsonl + baseline_config_log.jsonl + live/config_log.jsonl (dev/calib only)
  4. failure analysis: per-system / per-fault (from test per_system.csv / per_fault.csv), Train Ticket abstention, socket (unseen fault),
                       n_services / error / fci status counts for H-A(iii)
  5. runtime/cost: runtime_s and n_do from per-case records, per method
Output: <out>/*.csv, <out>/report.md. Running step 1 on the test split needs RIFT_V4_TEST_UNLOCK=1 only through the runners, not here.
"""
from __future__ import annotations

import argparse, csv, json, subprocess, sys
from collections import defaultdict
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4"
sys.path.insert(0, str(REPO / "scripts"))


def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    return subprocess.run([sys.executable, *map(str, cmd)], cwd=REPO).returncode


def wcsv(path, rows):
    if not rows:
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); w.writerows(rows)


def md_table(rows, cols=None):
    if not rows:
        return "_no data_\n"
    cols = cols or list(dict.fromkeys(k for r in rows for k in r))
    f = lambda x: f"{x:.3f}" if isinstance(x, float) else str(x)
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] +
                     ["| " + " | ".join(f(r.get(c, "")) for c in cols) + " |" for r in rows]) + "\n"


def jl(p):
    return [json.loads(x) for x in open(p) if x.strip()] if Path(p).exists() else []


def flat(d, pre=""):
    o = {}
    for k, v in d.items():
        if isinstance(v, dict):
            o.update(flat(v, f"{pre}{k}."))
        elif isinstance(v, (int, float, str, bool)) or v is None:
            o[pre + k] = v
        else:
            o[pre + k] = json.dumps(v)
    return o


# ------------------------------------------------------------------ ablations (dev/calib only)
def ablations(out):
    rows = [flat({k: v for k, v in r.items()}) for r in jl(ART / "config_log.jsonl") if r.get("config_id")]
    wcsv(out / "ablation_v4_dev.csv", rows)
    brow = [flat(r) for r in jl(ART / "baseline_config_log.jsonl") if r.get("method")]
    wcsv(out / "ablation_baselines_dev.csv", brow)
    lrow = [flat(r) for r in jl(ART / "live" / "config_log.jsonl")]
    wcsv(out / "ablation_live_dev.csv", lrow)
    n_cfg = {"v4": len(rows)}
    for r in brow:
        n_cfg[r.get("method")] = n_cfg.get(r.get("method"), 0) + 1
    return rows, brow, lrow, n_cfg


# ------------------------------------------------------------------ per-case failure analysis and runtime
def load_cases(split="test"):
    from v4_analyze import method_dirs
    out = {}
    for lab, d in method_dirs(split).items():
        out[lab] = [json.load(open(f)) for f in sorted(d.glob("*.json"))]
    return out


def failure_and_runtime(cases, out, v4="v4"):
    rt, ha = [], []
    for lab, recs in cases.items():
        r_s = np.array([float(r["runtime_s"]) for r in recs if r.get("runtime_s") is not None])
        nd = np.array([float(r.get("n_do", 0) or 0) for r in recs])
        rt.append({"method": lab, "n": len(recs), "runtime_mean_s": float(r_s.mean()) if r_s.size else None,
                   "runtime_median_s": float(np.median(r_s)) if r_s.size else None,
                   "runtime_p95_s": float(np.percentile(r_s, 95)) if r_s.size else None,
                   "runtime_total_s": float(r_s.sum()) if r_s.size else None, "mean_n_do": float(nd.mean()) if nd.size else None})
    wcsv(out / "runtime_cost.csv", rt)
    v = cases.get(v4, [])
    fa = defaultdict(lambda: defaultdict(int))
    for r in v:
        for key in ("system", "fault_type"):
            g = fa[(key, r.get(key))]
            g["n"] += 1; g["answered"] += bool(r.get("answered")); g["correct"] += bool(r.get("correct") or r.get("top1_ok") and r.get("answered"))
            g["error"] += bool(r.get("error")); g["subgraph_too_large"] += "SubgraphTooLarge" in str(r.get("error")) + str(r.get("fci"))
    fail = [{"group": k[0], "value": k[1], **dict(g), "coverage": g["answered"] / g["n"]} for k, g in sorted(fa.items(), key=str)]
    wcsv(out / "failure_v4_by_group.csv", fail)
    ha = {"n_v4_cases": len(v), "n_abstain": sum(not r.get("answered") for r in v),
          "n_error": sum(bool(r.get("error")) for r in v), "fci_status": {s: sum(r.get("fci") == s for r in v) for s in {r.get("fci") for r in v}},
          "n_subgraph_too_large": sum("SubgraphTooLarge" in str(r.get("error")) + str(r.get("fci")) for r in v)}
    tt = [r for r in v if str(r.get("system")) in ("tt", "train-ticket", "ts", "trainticket")]
    ha["train_ticket_n"] = len(tt); ha["train_ticket_answered"] = sum(bool(r.get("answered")) for r in tt)
    sock = [r for r in v if r.get("fault_type") == "socket"]
    ha["socket_n"] = len(sock); ha["socket_answered"] = sum(bool(r.get("answered")) for r in sock)
    ha["socket_correct"] = sum(bool(r.get("answered") and r.get("predicted_root") == r.get("true_root")) for r in sock)
    ha["socket_rank_top1_any"] = sum(bool(r.get("ranking") and r["ranking"][0] == r.get("true_root")) for r in sock)
    (out / "failure_summary.json").write_text(json.dumps(ha, indent=1))
    return rt, fail, ha


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ART / "report"))
    ap.add_argument("--skip-test", action="store_true")
    ap.add_argument("--skip-live", action="store_true")
    ap.add_argument("--live-dirs", nargs="+", default=[str(ART / "live" / "matrix")])
    ap.add_argument("--hc-p", type=float, help="live H-C one-sided p, forwarded to v4_analyze for the Holm family")
    ap.add_argument("--B", type=int, default=10000)
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    L = ["# v4 report (generated by scripts/v4_report.py)", ""]
    status = {}
    if not a.skip_test:
        cmd = ["scripts/v4_analyze.py", "--split", "test", "--B", a.B] + (["--hc-p", a.hc_p] if a.hc_p is not None else [])
        status["test_analysis"] = run(cmd)
        tdir = ART / "analysis" / "test"
        if (tdir / "report.md").exists():
            L += ["## Test split (RE2), full analysis", "", (tdir / "report.md").read_text(), ""]
        cases = load_cases("test")
        if cases:
            rt, fail, ha = failure_and_runtime(cases, out)
            L += ["## Failure analysis (v4, test)", "", "H-A(iii) / Train Ticket / socket:", "", "```json", json.dumps(ha, indent=1), "```", "",
                  md_table(fail), "## Runtime and cost (per-case runtime_s, n_do)", "", md_table(rt)]
    if not a.skip_live:
        status["live_analysis"] = run(["scripts/v4_live_analyze.py", *a.live_dirs, "--out", ART / "live" / "analysis" / "confirmatory"])
        s = ART / "live" / "analysis" / "confirmatory" / "summary.md"
        if s.exists():
            L += ["## Confirmatory live study (H-C)", "", s.read_text(), ""]
    rows, brow, lrow, n_cfg = ablations(out)
    cols = [c for c in ("config_id", "k", "topology", "prefilter", "drift", "fci_robust", "weights", "C", "abstain_mode", "calib_utility",
                        "dev.coverage", "dev.precision_on_answered", "dev.ac1_all", "dev.ac3_all", "dev.mean_U_point_lam2_kap0.05", "degenerate") if rows and c in rows[0]]
    L += ["## Ablations and configurations tried (dev/calib only; spent data)", "", f"Configs tried per method: `{json.dumps(n_cfg)}`", "",
          md_table(rows, cols), "### Baselines", "", md_table(brow, [c for c in ("method", "config_id", "calib_utility", "dev_cal.coverage", "dev_cal.mean_U", "dev_no_abstain_U", "dev_ac1_rank", "degenerate") if brow and c in brow[0]]),
          "### Live-dev (20 runs)", "", md_table(lrow, [c for c in ("config_id", "abstainer", "C", "n_dev_runs") if lrow and c in lrow[0]])]
    L += ["", f"Step exit codes: `{json.dumps(status)}`"]
    (out / "report.md").write_text("\n".join(L))
    print("wrote", out / "report.md")
    return 1 if any(status.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
