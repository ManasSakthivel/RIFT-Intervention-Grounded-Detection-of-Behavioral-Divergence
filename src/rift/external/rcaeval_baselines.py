"""Run the three pre-registered RCAEval baselines (BARO, CIRCA, E-Diagnosis) for the RE1 external evaluation.

Runs in the RIFT Python 3.11 environment (stdlib only).  The baselines themselves execute in the isolated RCAEval
environment through ``scripts/external_rcaeval_baseline_worker.py`` (subprocess, per-case timeout).

Plan §3 / §5 / §8 rules implemented here:
  * predicted root = the SERVICE parsed from the rank-1 indicator ``<service>_<metric>``: longest known-service
    match against the case's service set (a service ``s`` matches ``s`` or ``s_<anything>``); a rank-1 string whose
    service is not in the case's service set -> ``predicted_root`` is the raw rank-1 string with the trailing metric
    stripped at the last underscore, which therefore counts as a wrong answer;
  * answered = ranks non-empty and no error; correct = answered and predicted == true;
    unsafe = answered and not correct; a timeout / exception is an abstention (benign miss) with ``error`` set;
  * per-case record schema (identical for every method):
    {case_id, system, fault_type, method, answered, predicted_root, true_root, correct, unsafe, n_do, runtime_s, error}.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Sequence

METHOD_NAMES = {"baro": "BARO", "circa": "CIRCA", "e_diagnosis": "E-DIAGNOSIS"}
RECORD_KEYS = (
    "case_id", "system", "fault_type", "method", "answered", "predicted_root",
    "true_root", "correct", "unsafe", "n_do", "runtime_s", "error",
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_WORKER = _REPO_ROOT / "scripts" / "external_rcaeval_baseline_worker.py"
DEFAULT_RCAEVAL_PYTHON = "/Users/manassakthivel/Desktop/RIFT-FINAL/rift-eval/rcaeval-env/bin/python"


def normalize_method(method: str) -> str:
    """'BARO'/'baro' -> 'baro'; 'E-DIAGNOSIS'/'e_diagnosis'/'E-Diagnosis' -> 'e_diagnosis'."""
    key = str(method).strip().lower().replace("-", "_")
    if key not in METHOD_NAMES:
        raise ValueError(f"unknown RCAEval baseline {method!r}; expected one of {sorted(METHOD_NAMES)}")
    return key


def resolve_python(python: Optional[str] = None) -> str:
    return python or os.environ.get("RCAEVAL_PYTHON") or DEFAULT_RCAEVAL_PYTHON


def parse_predicted_root(rank1: str, services: Iterable[str]) -> str:
    """Plan §3: ``<service>_<metric>`` -> ``<service>`` by longest known-service match.

    Unknown service -> the raw rank-1 string with the trailing metric stripped at the last underscore (wrong by
    construction because it is not in the case's service set).
    """
    rank1 = str(rank1)
    best = ""
    for s in services:
        s = str(s)
        if s and (rank1 == s or rank1.startswith(s + "_")) and len(s) > len(best):
            best = s
    if best:
        return best
    return rank1.rsplit("_", 1)[0] if "_" in rank1 else rank1


def make_record(
    *, case_id: str, system: str, fault_type: str, method: str, true_root: str,
    ranks: Sequence[str], services: Iterable[str], runtime_s: float, error: Optional[str],
) -> Dict[str, Any]:
    """Build the per-case schema record from a (parsed) worker result.  Pure; no I/O."""
    ranks = [str(r) for r in (ranks or [])]
    answered = bool(ranks) and error is None
    predicted = parse_predicted_root(ranks[0], services) if answered else None
    correct = bool(answered and predicted == true_root)
    unsafe = bool(answered and not correct)
    return {
        "case_id": case_id,
        "system": system,
        "fault_type": fault_type,
        "method": METHOD_NAMES.get(str(method).strip().lower().replace("-", "_"), str(method)),
        "answered": answered,
        "predicted_root": predicted,
        "true_root": true_root,
        "correct": correct,
        "unsafe": unsafe,
        "n_do": 0,
        "runtime_s": round(float(runtime_s), 3),
        "error": error,
    }


def parse_worker_stdout(stdout: str) -> Dict[str, Any]:
    """Return the worker's JSON dict (last parsable JSON-object line); raise ValueError if none/invalid."""
    for line in reversed([l for l in (stdout or "").splitlines() if l.strip()]):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and "ranks" in obj:
            if not isinstance(obj["ranks"], list):
                raise ValueError("worker 'ranks' is not a list")
            return obj
    raise ValueError("no JSON result line in worker stdout")


def run_baseline(
    method: str,
    slice_csv: str,
    meta_json: str,
    true_root: str,
    system: str,
    fault_type: str,
    python: Optional[str] = None,
    timeout_s: int = 900,
    worker_script: Optional[str] = None,
) -> Dict[str, Any]:
    """Run one RCAEval baseline on one case; always returns the per-case record, never raises."""
    t0 = time.time()
    case_id, services = "", []
    try:
        meta = json.loads(Path(meta_json).read_text())
        case_id = str(meta.get("case_id", ""))
        services = [str(s) for s in meta.get("services", [])]
    except Exception as exc:  # unreadable meta -> recorded as an error, scored as abstention
        return make_record(
            case_id=case_id, system=system, fault_type=fault_type, method=method, true_root=true_root,
            ranks=[], services=[], runtime_s=time.time() - t0,
            error=f"meta_json unreadable: {type(exc).__name__}: {exc}"[:500],
        )

    def _rec(ranks, error):
        return make_record(
            case_id=case_id, system=system, fault_type=fault_type, method=method, true_root=true_root,
            ranks=ranks, services=services, runtime_s=time.time() - t0, error=error,
        )

    try:
        key = normalize_method(method)
        cmd = [
            resolve_python(python), str(worker_script or DEFAULT_WORKER),
            "--method", key, "--slice-csv", str(slice_csv), "--meta-json", str(meta_json),
        ]
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=env)
        try:
            out = parse_worker_stdout(proc.stdout)
        except ValueError as exc:
            tail = (proc.stderr or "").strip().splitlines()[-1:] or [""]
            return _rec([], f"worker output invalid (rc={proc.returncode}): {exc}; stderr: {tail[0][:200]}")
        err = out.get("error")
        return _rec(out["ranks"], None if err in (None, "") else str(err)[:500])
    except subprocess.TimeoutExpired:
        return _rec([], f"timeout after {timeout_s}s")
    except Exception as exc:
        return _rec([], f"{type(exc).__name__}: {exc}"[:500])
