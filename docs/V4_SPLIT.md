# V4 data split (fixed before any V4 tuning)

Manifest: artifacts/v4/splits/split_manifest.json (sha256 in split_manifest.json.sha256). Generator: scripts/v4_make_split.py (seed 20260401).

| role | data | n | use |
|---|---|---|---|
| dev | RCAEval RE1 minus calib | 255 | design / tuning (RE1 is already spent data) |
| calib | RE1, GROUP-level (group = system+root_service+fault_type, all 5 reps together), 8 of 25 groups per system, seed 20260401, disjoint from dev | 120 | threshold / calibration only |
| test | RCAEval RE2 (OB, SS, TT; 270 cases, fault types cpu/mem/disk/delay/loss/socket) | 270 | one-shot final evaluation, never tuned on |
| test_secondary_re3 | RCAEval RE3 (code-level faults f1-f5) | 90 | optional secondary, same rule |

Rationale: RE2 is a fresh campaign that the repo never opened. It is loadable by src/rift/external/rcaeval_adapter.py
(suite autodetected; RE2 is fed through the service-level simple_metrics.csv exposed as data.csv, see data/views/RE2 layout on the VM).
RE3 has a directory quirk (ts-route-service_f3_1) and non-service-level fault taxonomy, hence secondary.
Caveats: (1) RE2 shares the three testbeds (OB/SS/TT) and the five root-cause services per system with RE1, so it is fresh in runs but not in systems;
RE2 adds the socket fault type unseen in dev. (2) The dev/calib split is group-level: no system+service+fault group straddles dev and calib (asserted in the generator, which also asserts dev/calib/test disjointness).
(3) Official RE2-OB.zip contains a stray non-case directory checkoutservice_cpu/multi-source-data (ignored).
Source: Zenodo record 14590730 (RCAEval); zip md5s match Zenodo API checksums.
