#!/usr/bin/env python3
"""One-shot orchestrator: run EVERY method on the locked RE2 test split (270 cases) in parallel and log crashes.

  RIFT_V4_TEST_UNLOCK=1 /root/testproj/venvs/py39/bin/python scripts/v4_test_all.py            # the one-shot run
  ... scripts/v4_test_all.py --retry-crashed                                                 # explicit, recorded retry of crashes only
  ... scripts/v4_test_all.py --split calib --out-root /root/testproj/tmp/smoke --limit 3     # smoke on spent data (never test)

Methods (labels -> artifacts/v4/test/<label>/<case_id>.json): v4 (frozen_config.json), baro/circa/e_diagnosis/rcd/microrca (+ <m>_cal =
frozen calibrated-abstention variants; py311), B0-EARLIEST, B0-EARLIEST-TOPO, B0-EARLIEST-ABSTAIN, ALWAYS-ABSTAIN, ORACLE-ROOT, V3-OBS.
Process budget: worker processes of all concurrent jobs sum to <= --budget (14).  Logs: /root/testproj/logs/v4test_<job>.log.
Crash policy (preregistered, docs/PREREG_V4.md):
  * a method-level error record (timeout, exception inside the method) is a RESULT (scored as abstention) and is NOT retried;
  * a CRASH = missing record after the job exited, or a LOAD:* record (file could not be read): logged with case id in
    <out>/crash_ledger.jsonl and NEVER re-run automatically.  Only an explicit --retry-crashed re-runs exactly those cases, moves the
    first-attempt record to <out>/_crashed_first_attempt/ and appends to <out>/retry_ledger.jsonl.
A second plain run into a non-empty output directory is refused.
"""
from __future__ import annotations

import argparse, datetime as dt, json, os, shutil, subprocess, sys, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from v4_common import ART, ALL_LABELS, BASELINES_A, BASELINES_B, guarded_ids  # noqa: E402

PY39 = os.environ.get("RIFT_PY39", "/root/testproj/venvs/py39/bin/python")
PY311 = os.environ.get("RIFT_PY311", "/root/testproj/py311/bin/python")
LOGS = Path(os.environ.get("RIFT_V4_LOGS", "/root/testproj/logs"))
# worker processes per job; sum = 14.  RCD/CIRCA are the slow ones (Train Ticket ~8 CPU-min per case).
JOBS = {"v4": 3, "rcd": 4, "circa": 2, "e_diagnosis": 1, "baro": 1, "microrca": 1, "B": 2}


def job_of(label: str) -> str:
    if label == "v4":
        return "v4"
    base = label[:-4] if label.endswith("_cal") else label
    return base if base in BASELINES_A else "B"


def labels_of(job: str):
    if job == "v4":
        return ["v4"]
    if job == "B":
        return list(BASELINES_B)
    return [job, job + "_cal"]


def commands(job: str, split: str, out: Path, cases_file: Path = None):
    cf = ["--cases-file", str(cases_file)] if cases_file else []
    n = str(JOBS[job])
    if job == "v4":
        return [[PY39, "scripts/v4_run_split.py", split, "--config", "artifacts/v4/frozen_config.json", "--jobs", n, "--out", str(out / "v4")] + cf]
    if job == "B":
        return [[PY39, "scripts/v4_baseline_run_b.py", "--splits", split, "--jobs", n, "--out-root", str(out)] + cf]
    base = [PY311, "scripts/v4_baseline_run.py", job, split, "--out-root", str(out)]
    return [base + ["--config", "chosen", "--jobs", n] + cf, base + ["--finalize"]]


def run_jobs(jobs, split, out, cases_by_job, deadline_h):
    procs = {}
    LOGS.mkdir(parents=True, exist_ok=True)
    for job in jobs:
        cmds = commands(job, split, out, cases_by_job.get(job))
        sh = " && ".join(" ".join(map(str, c)) for c in cmds)
        log = open(LOGS / f"v4test_{job}.log", "a")
        log.write(f"\n=== {dt.datetime.now().isoformat(timespec='seconds')} {sh}\n"); log.flush()
        procs[job] = (subprocess.Popen(["bash", "-c", sh], cwd=REPO, stdout=log, stderr=subprocess.STDOUT), log, time.time())
    rc = {}
    while procs:
        for job, (p, log, t0) in list(procs.items()):
            r = p.poll()
            if r is None and time.time() - t0 > deadline_h * 3600:
                p.kill(); r = -9
                log.write("=== KILLED by orchestrator wall-clock deadline\n")
            if r is not None:
                rc[job] = r; log.close(); del procs[job]
        time.sleep(5)
    return rc


def classify(out: Path, ids, labels):
    """-> {label: {"crash": [{case_id, kind, error}], "method_error": [case ids]}}"""
    res = {}
    for lab in labels:
        d = out / lab
        crash, merr = [], []
        for _, cid in ids:
            f = d / f"{cid.lower()}.json"
            if not f.exists():
                crash.append({"case_id": cid, "kind": "missing_record", "error": None})
                continue
            r = json.load(open(f))
            if r.get("crash") or str(r.get("error") or "").startswith("LOAD:"):
                crash.append({"case_id": cid, "kind": "load_crash", "error": r.get("error")})
            elif r.get("error"):
                merr.append(cid)
        res[lab] = {"crash": crash, "method_error": merr}
    return res


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def git_head():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["test", "dev", "calib"])
    ap.add_argument("--out-root", default=None, help="default artifacts/v4/test (required for non-test splits)")
    ap.add_argument("--methods", nargs="*", help="subset of jobs: v4 baro circa e_diagnosis rcd microrca B (default all)")
    ap.add_argument("--limit", type=int, default=0, help="smoke only (refused for test)")
    ap.add_argument("--retry-crashed", action="store_true")
    ap.add_argument("--deadline-h", type=float, default=36.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    assert sum(JOBS.values()) <= 14
    if a.split == "test":
        if a.limit or a.out_root and Path(a.out_root).resolve() != (ART / "test").resolve():
            sys.exit("REFUSED: test runs write only to artifacts/v4/test and never use --limit")
    elif not a.out_root:
        sys.exit("non-test smoke runs need --out-root (so spent-data artifacts are never overwritten)")
    ids = guarded_ids(a.split)
    if a.limit:
        ids = ids[: a.limit]
    out = Path(a.out_root) if a.out_root else ART / "test"
    jobs = a.methods or list(JOBS)
    assert all(j in JOBS for j in jobs), jobs
    labels = [l for j in jobs for l in labels_of(j)]
    out.mkdir(parents=True, exist_ok=True)
    existing = [l for l in labels if (out / l).is_dir() and any(f.name != "summary.json" for f in (out / l).glob("*.json"))]

    if a.retry_crashed:
        led = out / "crash_ledger.jsonl"
        if not led.exists():
            sys.exit("nothing to retry: no crash_ledger.jsonl")
        cur = classify(out, ids, labels)                       # current state, not the stale ledger
        by_job = {}
        for lab, v in cur.items():
            if v["crash"]:
                by_job.setdefault(job_of(lab), set()).update(c["case_id"] for c in v["crash"])
        if not by_job:
            sys.exit("no crashed cases to retry")
        cases_by_job = {}
        for job, cids in by_job.items():
            cf = out / f"_retry_cases_{job}.json"
            cf.write_text(json.dumps(sorted(cids)))
            cases_by_job[job] = cf
            for lab in labels_of(job):                          # keep the first-attempt records, then free the slot
                for cid in cids:
                    f = out / lab / f"{cid.lower()}.json"
                    if f.exists():
                        (out / "_crashed_first_attempt" / lab).mkdir(parents=True, exist_ok=True)
                        shutil.move(str(f), out / "_crashed_first_attempt" / lab / f.name)
            st1 = out / "_stage1" / job
            for cid in cids:
                for f in st1.glob(f"*/{cid.lower()}.json") if st1.exists() else []:
                    (out / "_crashed_first_attempt" / "_stage1" / job).mkdir(parents=True, exist_ok=True)
                    shutil.move(str(f), out / "_crashed_first_attempt" / "_stage1" / job / f.name)
        with open(out / "retry_ledger.jsonl", "a") as fh:
            fh.write(json.dumps({"ts": now(), "commit": git_head(), "retried": {j: sorted(c) for j, c in by_job.items()}}) + "\n")
        run_list = list(by_job)
    else:
        if existing:
            sys.exit(f"REFUSED: {out} already holds results for {existing[:3]}...; reruns happen only via --retry-crashed")
        cases_by_job = {}
        if a.limit:
            cf = out / "_cases.json"
            cf.write_text(json.dumps([c for _, c in ids]))
            cases_by_job = {j: cf for j in jobs}
        run_list = jobs

    if a.dry_run:
        for j in run_list:
            print(j, commands(j, a.split, out, cases_by_job.get(j)))
        return 0
    t0 = now()
    rc = run_jobs(run_list, a.split, out, cases_by_job, a.deadline_h)
    cls = classify(out, ids, labels)
    with open(out / "crash_ledger.jsonl", "a") as fh:
        for lab, v in cls.items():
            if v["crash"] or v["method_error"]:
                fh.write(json.dumps({"ts": now(), "label": lab, "crashes": v["crash"], "method_error_cases": v["method_error"],
                                     "retry": a.retry_crashed}) + "\n")
    man = {"started": t0, "ended": now(), "commit": git_head(), "split": a.split, "n_cases": len(ids), "return_codes": rc,
           "retry_crashed": a.retry_crashed, "jobs_procs": JOBS,
           "crashes": {l: len(v["crash"]) for l, v in cls.items()}, "method_errors": {l: len(v["method_error"]) for l, v in cls.items()},
           "present": {l: sum(1 for f in (out / l).glob("*.json") if f.name != "summary.json") if (out / l).is_dir() else 0 for l in labels}}
    with open(out / "run_manifest.jsonl", "a") as fh:
        fh.write(json.dumps(man, sort_keys=True) + "\n")
    print(json.dumps(man, indent=1))
    return 0 if not any(rc.values()) and not any(v["crash"] for v in cls.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
