# v4 abstention breakdown on RE2 test (descriptive; recorded fields only)

Frozen config `k10_topo1_wt1_wa0.3_wd0_C0.1`, calibrated abstention threshold 0.5947. n=270. No pipeline recomputation; labels from the per-case records.

Gate definitions: v4 has exactly two abstention paths in code (empty candidate set; score < threshold). Identifiability and corroboration are not gates in v4 (count 0 by construction). FCI failure does not itself abstain: candidates are ranked without PAG evidence and then scored, so FCI-error cases are labelled as such but their abstention is still a score < threshold event. Whether the EBD prefilter lowered a score is not recoverable from the records.

## By system

| group | n | answered | abstained | EBD/prefilter (no candidate) | identifiability | corroboration | FCI error | score below threshold | other | not recorded |
|---|---|---|---|---|---|---|---|---|---|---|
| ob | 90 | 29 | 61 | 0 | 0 | 0 | 3 | 58 | 0 | 0 |
| ss | 90 | 38 | 52 | 0 | 0 | 0 | 3 | 49 | 0 | 0 |
| tt | 90 | 5 | 85 | 0 | 0 | 0 | 2 | 83 | 0 | 0 |
| ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 |

## By fault_type

| group | n | answered | abstained | EBD/prefilter (no candidate) | identifiability | corroboration | FCI error | score below threshold | other | not recorded |
|---|---|---|---|---|---|---|---|---|---|---|
| cpu | 45 | 17 | 28 | 0 | 0 | 0 | 0 | 28 | 0 | 0 |
| delay | 45 | 3 | 42 | 0 | 0 | 0 | 7 | 35 | 0 | 0 |
| disk | 45 | 17 | 28 | 0 | 0 | 0 | 0 | 28 | 0 | 0 |
| loss | 45 | 6 | 39 | 0 | 0 | 0 | 0 | 39 | 0 | 0 |
| mem | 45 | 14 | 31 | 0 | 0 | 0 | 1 | 30 | 0 | 0 |
| socket | 45 | 15 | 30 | 0 | 0 | 0 | 0 | 30 | 0 | 0 |
| ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 |

## By system x fault

| group | n | answered | abstained | EBD/prefilter (no candidate) | identifiability | corroboration | FCI error | score below threshold | other | not recorded |
|---|---|---|---|---|---|---|---|---|---|---|
| ob/cpu | 15 | 8 | 7 | 0 | 0 | 0 | 0 | 7 | 0 | 0 |
| ob/delay | 15 | 0 | 15 | 0 | 0 | 0 | 2 | 13 | 0 | 0 |
| ob/disk | 15 | 7 | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| ob/loss | 15 | 2 | 13 | 0 | 0 | 0 | 0 | 13 | 0 | 0 |
| ob/mem | 15 | 6 | 9 | 0 | 0 | 0 | 1 | 8 | 0 | 0 |
| ob/socket | 15 | 6 | 9 | 0 | 0 | 0 | 0 | 9 | 0 | 0 |
| ss/cpu | 15 | 6 | 9 | 0 | 0 | 0 | 0 | 9 | 0 | 0 |
| ss/delay | 15 | 3 | 12 | 0 | 0 | 0 | 3 | 9 | 0 | 0 |
| ss/disk | 15 | 10 | 5 | 0 | 0 | 0 | 0 | 5 | 0 | 0 |
| ss/loss | 15 | 4 | 11 | 0 | 0 | 0 | 0 | 11 | 0 | 0 |
| ss/mem | 15 | 8 | 7 | 0 | 0 | 0 | 0 | 7 | 0 | 0 |
| ss/socket | 15 | 7 | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| tt/cpu | 15 | 3 | 12 | 0 | 0 | 0 | 0 | 12 | 0 | 0 |
| tt/delay | 15 | 0 | 15 | 0 | 0 | 0 | 2 | 13 | 0 | 0 |
| tt/disk | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 |
| tt/loss | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 |
| tt/mem | 15 | 0 | 15 | 0 | 0 | 0 | 0 | 15 | 0 | 0 |
| tt/socket | 15 | 2 | 13 | 0 | 0 | 0 | 0 | 13 | 0 | 0 |
| ALL | 270 | 72 | 198 | 0 | 0 | 0 | 8 | 190 | 0 | 0 |

## Answered vs abstained: top-1 correctness (descriptive)

Abstained cases scored as if the recorded top-1 had been answered. Not a claim that a different threshold would help; the threshold was calibrated on the calibration split.

| group | answered | answered top-1 correct (rate) | abstained | abstained would-be top-1 correct (rate) |
|---|---|---|---|---|
| system: ob | 29 | 29 (1.00) | 61 | 33 (0.54) |
| system: ss | 38 | 36 (0.95) | 52 | 29 (0.56) |
| system: tt | 5 | 5 (1.00) | 85 | 40 (0.47) |
| system: ALL | 72 | 70 (0.97) | 198 | 102 (0.52) |
| fault_type: cpu | 17 | 17 (1.00) | 28 | 22 (0.79) |
| fault_type: delay | 3 | 3 (1.00) | 42 | 11 (0.26) |
| fault_type: disk | 17 | 17 (1.00) | 28 | 18 (0.64) |
| fault_type: loss | 6 | 4 (0.67) | 39 | 11 (0.28) |
| fault_type: mem | 14 | 14 (1.00) | 31 | 19 (0.61) |
| fault_type: socket | 15 | 15 (1.00) | 30 | 21 (0.70) |
| fault_type: ALL | 72 | 70 (0.97) | 198 | 102 (0.52) |
