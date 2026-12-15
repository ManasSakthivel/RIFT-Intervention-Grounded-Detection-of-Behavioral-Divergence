#!/usr/bin/env python3
"""Build adapter-loadable normalized views of RCAEval RE1 / RE2 / RE3 (v4-fresh).  New file; frozen v4/V3 code and the adapter are untouched.

  v4fresh_build_views.py re1|re2|re3 [--extracted /root/testproj/data/extracted] [--views /root/testproj/data/views]

Layout produced (what src/rift/external/rcaeval_adapter.py loads):
  <views>/<RE>/<RE>-{OB,SS,TT}/<service>_<fault>/<rep>/{data.csv,inject_time.txt}
  RE1: data.csv = the dataset's data.csv.
  RE2: data.csv = the dataset's service-level simple_metrics.csv (copied, renamed); the stray non-case dir
       checkoutservice_cpu/multi-source-data is ignored (only digit-named rep dirs holding simple_metrics.csv+inject_time.txt are cases).
  RE3: <service>_<fault> dirs with code-level faults f1..f5; data.csv = the case's service-level simple_metrics.csv (as RE2).
       Quirk: the TT dir `ts-route-service_f3_1` (reps 1-3, a SECOND run of the ts-route-service f3 fault at a different
       time, alongside `ts-route-service_f3` reps 1-3) would parse as service="ts-route-service_f3", fault="1" in the adapter;
       the view maps it to ts-route-service_f3 reps 4,5,6 (source rep k -> 3+k).  Source ids of artifacts/v4/splits/split_manifest.json
       (role test_secondary_re3, `RE3-<S>/<dir>/<rep>`) are kept as `source_id` in the case manifest.
       RE3 is ONLY checked structurally (loads / shape / columns); NO attribution, baseline or scoring is run on RE3 data (blindness).
Files are copied (not linked).  A sha256 of every written data.csv is returned / written by the `hashes` helper.
"""
from __future__ import annotations

import argparse, hashlib, json, os, shutil, sys
from pathlib import Path

SYSTEMS = ("OB", "SS", "TT")


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _find_suite_root(extracted: Path, suite_sys: str) -> Path:
    """extracted/<RE-S> or extracted/<RE-S>/<RE-S> (some zips nest the folder twice)."""
    for cand in (extracted / suite_sys / suite_sys, extracted / suite_sys):
        if cand.is_dir() and any(p.is_dir() for p in cand.iterdir()):
            inner = cand / suite_sys
            return inner if inner.is_dir() else cand
    raise FileNotFoundError(f"{suite_sys} not found under {extracted}")


def build_re12(suite: str, extracted: Path, views: Path, systems=SYSTEMS) -> list[dict]:
    src_name = "data.csv" if suite == "RE1" else "simple_metrics.csv"
    rows = []
    for s in systems:
        sysdir = f"{suite}-{s}"
        root = _find_suite_root(extracted, sysdir)
        for fd in sorted(p for p in root.iterdir() if p.is_dir() and "_" in p.name):
            for rep in sorted(p for p in fd.iterdir() if p.is_dir() and p.name.isdigit()):
                src, inj = rep / src_name, rep / "inject_time.txt"
                if not (src.is_file() and inj.is_file()):
                    rows.append({"suite": suite, "dir": f"{sysdir}/{fd.name}/{rep.name}", "built": False,
                                 "reason": f"missing {src_name if not src.is_file() else 'inject_time.txt'}"})
                    continue
                out = views / suite / sysdir / fd.name / rep.name
                _copy(src, out / "data.csv")
                _copy(inj, out / "inject_time.txt")
                rows.append({"suite": suite, "dir": f"{sysdir}/{fd.name}/{rep.name}", "built": True,
                             "data_sha256": sha256(out / "data.csv")})
    return rows


FAULT_MAP = {  # RCAEval paper (arXiv 2412.17015 sec. 3.2, WWW'25 Companion), "Code-Level Faults"
    "f1": "Incorrect parameter values", "f2": "Missing parameters", "f3": "Missing function call",
    "f4": "Incorrect return values", "f5": "Missing exception handlers",
}
ZIP_MD5 = {"RE3-OB": "96947589084348f9d12cba370313458e", "RE3-SS": "467964eddb2a4fef4d6486c4679e749b",
           "RE3-TT": "ae1eb5906fb4d13a16a6a5e58faaf30b"}
MIN_SIDE_SAMPLES = 100   # >= this many rows in [inj-600, inj) and in [inj, inj+600] (adapter window); structural check only


def _re3_structural_check(view_dir: Path, root: str) -> tuple[bool, str, dict]:
    """Loading / shape / column checks only.  No metric value is analysed."""
    import numpy as np
    import pandas as pd
    info = {}
    try:
        df = pd.read_csv(view_dir / "data.csv")
        inj = float((view_dir / "inject_time.txt").read_text().strip())
    except Exception as exc:  # noqa: BLE001
        return False, f"load_error:{type(exc).__name__}", info
    info["n_rows"], info["n_cols"] = int(df.shape[0]), int(df.shape[1] - 1)
    if "time" not in df.columns:
        return False, "no_time_column", info
    if df.shape[1] < 2 or df.shape[0] == 0:
        return False, "no_metrics", info
    t = pd.to_numeric(df["time"], errors="coerce").to_numpy(dtype=float)
    if np.isnan(t).any():
        return False, "non_numeric_time", info
    t = t / 1000.0 if np.nanmedian(t) >= 1e11 else t
    if not 1e8 < float(np.nanmedian(t)) < 1e11 or not 1e8 < inj < 1e11:
        return False, "implausible_epoch", info
    pre = int(((t >= inj - 600) & (t < inj)).sum())
    post = int(((t >= inj) & (t <= inj + 600)).sum())
    info["n_pre_window"], info["n_post_window"] = pre, post
    if pre < MIN_SIDE_SAMPLES or post < MIN_SIDE_SAMPLES:
        return False, f"inject_time_outside_data_or_window_too_short(pre={pre},post={post})", info
    prefixes = {c.rsplit("_", 1)[0] for c in df.columns if c != "time" and "_" in c}
    info["n_services"] = len(prefixes)
    if root not in prefixes:
        return False, "root_service_not_a_column_prefix", info
    return True, "", info


def build_re3(extracted: Path, views: Path, manifest_out: Path | None = None) -> list[dict]:
    rows = []
    for s in SYSTEMS:
        sysdir = f"RE3-{s}"
        root = _find_suite_root(extracted, sysdir)
        for fd in sorted(p for p in root.iterdir() if p.is_dir() and "_" in p.name):
            name = fd.name
            quirk = False
            if name.count("_") == 2 and name.rsplit("_", 1)[1].isdigit():      # ts-route-service_f3_1
                service, fault, extra = name.split("_")[0], name.split("_")[1], int(name.rsplit("_", 1)[1])
                quirk = True
            else:
                service, fault = name.rsplit("_", 1)
                extra = 0
            assert fault in FAULT_MAP, f"unexpected fault dir {name}"
            for rep in sorted((p for p in fd.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name)):
                src_rep = int(rep.name)
                if quirk:
                    base = max((int(q.name) for q in (fd.parent / f"{service}_{fault}").iterdir() if q.name.isdigit()), default=0)
                    view_rep = base + src_rep                                  # ts-route-service_f3: reps 1-3 -> 4-6
                else:
                    view_rep = src_rep
                cid = f"{s.lower()}_{service}_{fault}_{view_rep}"
                row = {"id": cid, "source_id": f"{sysdir}/{name}/{src_rep}", "system": s.lower(), "fault_type": fault,
                       "fault_name": FAULT_MAP[fault], "root": service, "rep": view_rep, "source_rep": src_rep,
                       "directory_quirk": quirk, "usable": False, "exclusion_reason": "", "data_sha256": None}
                src, inj = rep / "simple_metrics.csv", rep / "inject_time.txt"
                if not src.is_file() or not inj.is_file():
                    row["exclusion_reason"] = "missing_" + ("simple_metrics.csv" if not src.is_file() else "inject_time.txt")
                    rows.append(row)
                    continue
                out = views / "RE3" / sysdir / f"{service}_{fault}" / str(view_rep)
                _copy(src, out / "data.csv")
                _copy(inj, out / "inject_time.txt")
                row["data_sha256"] = sha256(out / "data.csv")
                ok, why, info = _re3_structural_check(out, service)
                row.update(info)
                row["usable"], row["exclusion_reason"] = ok, why
                rows.append(row)
    rows.sort(key=lambda r: r["id"])
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)), "duplicate view case ids"
    for r in rows:
        r["built"] = r["data_sha256"] is not None
    if manifest_out is not None:
        sm = json.loads((Path(__file__).resolve().parents[1] / "artifacts/v4/splits/split_manifest.json").read_text())
        planned = set(sm["roles"]["test_secondary_re3"])
        found = {r["source_id"] for r in rows}
        usable = sorted(r["id"] for r in rows if r["usable"])
        man = {"version": 1, "suite": "RE3", "source": "Zenodo 14590730 (RCAEval)", "zip_md5": ZIP_MD5,
               "data_file": "simple_metrics.csv (view data.csv)", "fault_map": FAULT_MAP,
               "usability_rule": f"loads; time+inject_time epoch plausible; >= {MIN_SIDE_SAMPLES} rows in [inj-600,inj) and in [inj,inj+600]; "
                                 "root service (directory prefix) is a column prefix; >=1 metric column. Structural checks only.",
               "rep_remap": "ts-route-service_f3_1 source reps 1-3 -> view reps 4-6 of ts-route-service_f3",
               "split_manifest_source_ids_match": planned == found, "n_cases": len(rows),
               "n_usable": len(usable), "usable": usable, "cases": rows}
        manifest_out.parent.mkdir(parents=True, exist_ok=True)
        txt = json.dumps(man, indent=1, sort_keys=True) + "\n"
        manifest_out.write_text(txt)
        Path(str(manifest_out) + ".sha256").write_text(hashlib.sha256(txt.encode()).hexdigest() + f"  {manifest_out.name}\n")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("suite", choices=["re1", "re2", "re3"])
    ap.add_argument("--extracted", default="/root/testproj/data/extracted")
    ap.add_argument("--views", default="/root/testproj/data/views")
    ap.add_argument("--systems", default="OB,SS,TT", help="re1/re2: comma list (e.g. OB,SS while RE2-TT is still downloading)")
    ap.add_argument("--manifest-out", default="", help="re3 only: write the case manifest here (+ .sha256)")
    a = ap.parse_args()
    if a.suite in ("re1", "re2"):
        rows = build_re12(a.suite.upper(), Path(a.extracted), Path(a.views), tuple(a.systems.split(",")))
    else:
        rows = build_re3(Path(a.extracted), Path(a.views), Path(a.manifest_out) if a.manifest_out else None)
    ok = sum(r["built"] for r in rows)
    if a.suite == "re3":
        print(json.dumps({"usable": sum(r["usable"] for r in rows), "total": len(rows)}))
    print(json.dumps({"suite": a.suite.upper(), "built": ok, "skipped": len(rows) - ok}))
    for r in rows:
        if not r["built"]:
            print("SKIP", r.get("dir", r.get("id")), r.get("reason", r.get("exclusion_reason")))


if __name__ == "__main__":
    sys.exit(main())
