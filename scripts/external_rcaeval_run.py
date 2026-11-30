#!/usr/bin/env python3
"""One-shot runner for the RCAEval RE1 external evaluation (plan §8, rules R4/R5).

    python scripts/external_rcaeval_run.py --mode smoke            # plumbing only: the 5 smoke cases -> smoke_per_case/
    python scripts/external_rcaeval_run.py --mode full --jobs 6    # ONE-SHOT: all NON-smoke cases -> per_case/

Methods: V3-OBS (primary), V3-OBS-STRICT, V3-OBS-TOP15 (secondary/sensitivity), B0-EARLIEST, ALWAYS-ABSTAIN, BARO, CIRCA, E-DIAGNOSIS.
Guards for ``--mode full``: freeze check PASS; Amendment file committed; smoke ids never scored; refuses to overwrite an
existing record unless ``--resume --reason "<why>"`` (only records without a clean outcome are re-run; reason is logged to
artifacts/external_rcaeval/run_log.md, rule R5).  Order: OB, SS, TT (so the OB-only fallback is always available first).
Per-case records: artifacts/external_rcaeval/per_case/<METHOD>/<case_id>.json (schema of plan §8 + optional extra keys).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

warnings.filterwarnings("ignore")
REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

ART = REPO / "artifacts" / "external_rcaeval"
DATA_ROOT = REPO / "data" / "external" / "rcaeval"
RUN_LOG = ART / "run_log.md"
BASELINES = ("BARO", "CIRCA", "E-DIAGNOSIS")
LOCAL_METHODS = ("V3-OBS", "V3-OBS-STRICT", "V3-OBS-TOP15", "B0-EARLIEST", "ALWAYS-ABSTAIN")
ALL_METHODS = LOCAL_METHODS + BASELINES
V3_TIMEOUT_S = 900
BASELINE_TIMEOUT_S = 900


def log(msg: str) -> None:
    RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(RUN_LOG, "a") as fh:
        fh.write(f"- {dt.datetime.now().astimezone().isoformat(timespec='seconds')} {msg}\n")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


class _Timeout(Exception):
    pass


def _alarm(_sig, _frm):
    raise _Timeout()


def _write(out_dir: Path, rec: dict) -> None:
    d = out_dir / rec["method"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{rec['case_id']}.tmp"
    tmp.write_text(json.dumps(rec, indent=1, sort_keys=True))
    os.replace(tmp, d / f"{rec['case_id']}.json")


def _clean(path: Path) -> bool:
    """A record counts as complete if it parses and (for R5 resume) has no error."""
    try:
        return json.loads(path.read_text()).get("error") is None
    except Exception:
        return False


def process_case(args) -> dict:
    """Worker: run every requested method on one case; write one record per (method, case)."""
    case_id, methods, out_dir, data_root, resume = args
    out_dir = Path(out_dir)
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[var] = "2"
    from src.rift.external import methods as M
    from src.rift.external import rcaeval_adapter as A
    from src.rift.external.rcaeval_baselines import run_baseline
    todo = [m for m in methods if not (resume and _clean(out_dir / m / f"{case_id}.json"))]
    summary = {"case_id": case_id, "written": 0, "errors": []}
    if not todo:
        return summary
    t_case = time.perf_counter()
    case = A.load_case(str(data_root), case_id)
    recs = []
    try:
        obs = A.to_rift_obs(case)
    except Exception as exc:  # noqa: BLE001 - adapter failure: every local method records the error (abstention)
        obs = None
        for m in todo:
            if m in LOCAL_METHODS:
                recs.append(M.make_record(case, m, False, None, 0.0, f"ADAPTER_ERROR {type(exc).__name__}: {exc}"[:500]))
    if obs is not None:
        signal.signal(signal.SIGALRM, _alarm)
        if any(m in todo for m in M.V3_ARMS):
            signal.alarm(V3_TIMEOUT_S * 2)
            try:
                got = {r["method"]: r for r in M.v3_records(case, obs)}
            except _Timeout:
                got = {m: M.make_record(case, m, False, None, V3_TIMEOUT_S, f"timeout after {V3_TIMEOUT_S * 2}s")
                       for m in M.V3_ARMS}
            finally:
                signal.alarm(0)
            recs += [got[m] for m in M.V3_ARMS if m in todo]
        if "B0-EARLIEST" in todo:
            recs.append(M.b0_record(case, obs))
        if "ALWAYS-ABSTAIN" in todo:
            recs.append(M.always_abstain_record(case))
    wanted_b = [m for m in BASELINES if m in todo]
    if wanted_b:
        with tempfile.TemporaryDirectory(prefix=f"rcaeval_{case_id}_") as td:
            csv_p, js_p = os.path.join(td, f"{case_id}.csv"), os.path.join(td, f"{case_id}.json")
            A.write_baseline_slice(case, csv_p, js_p)
            for m in wanted_b:
                recs.append(run_baseline(m, csv_p, js_p, case.true_root, case.system, case.fault_type,
                                         timeout_s=BASELINE_TIMEOUT_S))
    for r in recs:
        _write(out_dir, r)
        summary["written"] += 1
        if r.get("error"):
            summary["errors"].append((r["method"], r["error"][:160]))
    summary["wall_s"] = round(time.perf_counter() - t_case, 1)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["smoke", "full"], required=True)
    ap.add_argument("--methods", nargs="+", default=list(ALL_METHODS), choices=list(ALL_METHODS))
    ap.add_argument("--scope", choices=["all", "ob-only"], default="all")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--data-root", default=str(DATA_ROOT))
    ap.add_argument("--resume", action="store_true", help="R5: re-run only (case, method) records that are missing or errored")
    ap.add_argument("--reason", default="", help="required with --resume in full mode; logged to run_log.md")
    a = ap.parse_args()

    from src.rift.external import rcaeval_adapter as A
    smoke = json.loads((ART / "smoke_ids.json").read_text())["ids"]
    all_ids = A.list_case_ids(a.data_root)
    assert len(all_ids) == 375, f"expected 375 RE1 cases, found {len(all_ids)}"
    assert A.select_smoke_ids(all_ids) == smoke, "smoke_ids.json does not match the pre-registered selection rule"

    if a.mode == "smoke":
        ids, out_dir = list(smoke), ART / "smoke_per_case"
    else:
        chk = subprocess.run([sys.executable, str(REPO / "scripts" / "external_freeze_hashes.py"), "--check"],
                             capture_output=True, text=True)
        if chk.returncode != 0:
            print("REFUSING: freeze check failed\n", chk.stdout)
            return 2
        if not git("log", "--oneline", "--", "docs/EXTERNAL_EVAL_PLAN_AMENDMENTS.md"):
            print("REFUSING: Amendment 1 is not committed")
            return 2
        if git("status", "--porcelain", "--untracked-files=no"):
            print("REFUSING: tracked files have uncommitted changes (commit first so the run is tied to a commit)")
            return 2
        if a.resume and not a.reason:
            print("REFUSING: --resume requires --reason (rule R5)")
            return 2
        out_dir = ART / "per_case"
        if out_dir.exists() and any(out_dir.rglob("*.json")) and not a.resume:
            print("REFUSING: per_case/ already has records; one-shot run (R5). Use --resume --reason '...' for crash re-runs")
            return 2
        ids = [i for i in all_ids if i not in set(smoke)]
        if a.scope == "ob-only":
            ids = [i for i in ids if i.startswith("ob_")]
        ids.sort(key=lambda i: ({"ob": 0, "ss": 1, "tt": 2}[i.split("_", 1)[0]], i))
        assert not (set(ids) & set(smoke)), "smoke case leaked into the full run"

    log(f"**{a.mode.upper()} RUN {'RESUME' if a.resume else 'START'}** commit={git('rev-parse', 'HEAD')[:10]} scope={a.scope} "
        f"cases={len(ids)} methods={','.join(a.methods)} jobs={a.jobs}" + (f" reason={a.reason!r}" if a.reason else ""))
    t0 = time.time()
    n_err = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(process_case, (i, a.methods, str(out_dir), a.data_root, a.resume)): i for i in ids}
        for k, f in enumerate(as_completed(futs), 1):
            cid = futs[f]
            try:
                s = f.result()
            except Exception as exc:  # noqa: BLE001 - worker crashed before writing: log; case has NO output -> re-run via R5
                log(f"CRASH case={cid}: {type(exc).__name__}: {str(exc)[:300]}")
                print(f"[{k}/{len(ids)}] CRASH {cid}: {exc}")
                n_err += 1
                continue
            for m, e in s["errors"]:
                log(f"ERROR case={cid} method={m}: {e}")
                n_err += 1
            print(f"[{k}/{len(ids)}] {cid} wrote={s['written']} errors={len(s['errors'])} wall={s.get('wall_s')}s", flush=True)
    log(f"**{a.mode.upper()} RUN END** elapsed={time.time() - t0:.0f}s cases={len(ids)} logged_errors={n_err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
