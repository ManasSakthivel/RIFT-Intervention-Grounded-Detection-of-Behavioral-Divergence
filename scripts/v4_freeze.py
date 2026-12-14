#!/usr/bin/env python3
"""Freeze RIFT v4: SHA-256 of code, topology JSONs, chosen config, calibration artifact, split manifest + pinned environment.

  python scripts/v4_freeze.py --config artifacts/v4/frozen_config.json [--dry-run]
Writes artifacts/v4/freeze_hashes.json and artifacts/v4/environment.json (dry-run: writes to $TMPDIR/v4_freeze_dryrun/ instead and
never touches artifacts/v4/).  ``verify(freeze_hashes.json)`` is used by scripts/v4_run_split.py to guard split=test.
The chosen-config JSON must contain "config_id"; calibration is artifacts/v4/calibration/<config_id>/calibration.json.
"""
from __future__ import annotations

import argparse, hashlib, json, os, platform, subprocess, sys, tempfile
from pathlib import Path

BASELINES_A = ("baro", "circa", "e_diagnosis", "rcd", "microrca")
REPO = Path(__file__).resolve().parents[1]
ART = REPO / "artifacts" / "v4"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tracked_files(config: Path) -> list:
    cfg = json.load(open(config))
    cal = ART / "calibration" / cfg["config_id"] / "calibration.json"
    files = sorted((REPO / "src/rift/attribution_v4").glob("*.py")) + sorted((REPO / "src/rift/attribution_v4/topology").glob("*.json"))
    files += [config, cal, ART / "splits" / "split_manifest.json"]
    # every script that touches the test split, the shared guard, the analyzer, the frozen V3 path and the baseline frozen configs
    files += [REPO / "scripts" / f for f in ("v4_run_split.py", "v4_freeze.py", "v4_common.py", "v4_baseline_run.py", "v4_baseline_run_b.py",
                                              "v4_test_all.py", "v4_analyze.py")]
    files += sorted((REPO / "scripts").glob("v4_live_*.py")) + [REPO / "src/rift/intervention/backends/linux_tc_netem.py"]
    files += [ART / "live" / f for f in ("frozen_live_config.json", "live_abstainer.json", "seeds.json", "matrix/matrix.json")]
    files += [REPO / "src/rift/external/rcaeval_adapter.py", REPO / "src/rift/external/methods.py"]
    files += sorted((REPO / "src/rift/attribution_v3").glob("*.py")) + sorted((REPO / "src/rift/fci").glob("*.py"))
    files += [ART / "baselines_frozen_config.json", ART / "baselines" / "B0-EARLIEST-ABSTAIN" / "calibration.json"]
    files += [ART / "baselines" / m / "chosen_config.json" for m in BASELINES_A]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"missing files to freeze: {missing}")
    return files


def compute(config: Path) -> dict:
    return {str(f.resolve().relative_to(REPO)): sha256(f) for f in tracked_files(config)}


def verify(freeze_json: Path) -> list:
    """Return list of mismatches (empty = frozen files match the current tree)."""
    fz = json.load(open(freeze_json))
    cur = compute(REPO / fz["config"])
    bad = [f"{k}: frozen={fz['files'].get(k)} now={cur.get(k)}" for k in sorted(set(cur) | set(fz["files"])) if cur.get(k) != fz["files"].get(k)]
    return bad


def environment() -> dict:
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True).stdout.splitlines()
    try:
        import causallearn  # noqa
        from importlib.metadata import version
        cl = version("causal-learn")
    except Exception as exc:  # noqa: BLE001
        cl = f"unavailable:{exc}"
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout.strip()
    return {"python": sys.version, "platform": platform.platform(), "causal_learn": cl, "pip_freeze": freeze,
            "git_commit": git("rev-parse", "HEAD"), "git_dirty_files": git("status", "--porcelain").splitlines(),
            "env": {k: os.environ.get(k, "") for k in ("OMP_NUM_THREADS", "PYTHONHASHSEED")}}


def write_baselines_frozen():
    """Collect the chosen dev configs and calibrated abstainers of every baseline into artifacts/v4/baselines_frozen_config.json."""
    out = {"note": "chosen on DEV (max calibrated-abstention dev utility), abstainers fitted on CALIB only; applied unchanged to RE2 test", "methods": {}}
    for m in BASELINES_A:
        p = ART / "baselines" / m / "chosen_config.json"
        c = json.load(open(p))
        ab = c["abstainer"]
        out["methods"][m] = {"config_id": c["config_id"], "params": c["params"], "n_configs_tried": c["n_configs_tried"],
                             "abstain_threshold": ab["threshold"], "abstain_degenerate": ab.get("degenerate"),
                             "chosen_config_sha256": sha256(p)}
    p = ART / "baselines" / "B0-EARLIEST-ABSTAIN" / "calibration.json"
    c = json.load(open(p))
    out["methods"]["B0-EARLIEST-ABSTAIN"] = {"C": c["C"], "abstain_threshold": c["abstainer"]["threshold"], "n_configs_tried": c["n_configs"],
                                             "calibration_sha256": sha256(p)}
    out["methods"]["B0-EARLIEST"] = {"theta_abs_z": 3.0, "n_configs_tried": 0}
    out["methods"]["B0-EARLIEST-TOPO"] = {"theta_abs_z": 3.0, "n_configs_tried": 0}
    out["methods"]["V3-OBS"] = {"frozen": "src/rift/attribution_v3 + src/rift/fci (hashed in freeze_hashes.json); git tag v3-frozen", "n_configs_tried": 0}
    out["methods"]["ALWAYS-ABSTAIN"] = {}
    out["methods"]["ORACLE-ROOT"] = {"note": "upper bound reference, not a method"}
    (ART / "baselines_frozen_config.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write-baselines-frozen", action="store_true")
    a = ap.parse_args()
    if a.write_baselines_frozen:
        write_baselines_frozen()
        print("wrote artifacts/v4/baselines_frozen_config.json")
        return
    if not a.config:
        ap.error("--config required")
    cfgp = Path(a.config).resolve()
    out = Path(tempfile.gettempdir()) / "v4_freeze_dryrun" if a.dry_run else ART
    out.mkdir(parents=True, exist_ok=True)
    fz = {"config": str(cfgp.relative_to(REPO)), "files": compute(cfgp), "dry_run": a.dry_run}
    (out / "freeze_hashes.json").write_text(json.dumps(fz, indent=1, sort_keys=True))
    (out / "environment.json").write_text(json.dumps(environment(), indent=1))
    print(f"wrote {out}/freeze_hashes.json ({len(fz['files'])} files) and environment.json")
    if verify(out / "freeze_hashes.json"):
        raise SystemExit("self-verify failed")
    print("self-verify OK")


if __name__ == "__main__":
    main()
