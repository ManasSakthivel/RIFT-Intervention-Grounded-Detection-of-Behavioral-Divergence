# Live arm breakdown (A_OBS vs B_INT)

Source: artifacts/v4/live/matrix/arms_scored.jsonl via scripts/v4_live_arm_breakdown.py. 30 completed runs (27 treated, 3 null) of 144 planned; 114 pending/excluded.

## Counts (treated runs)

| arm | abstained | correct | wrong |
|---|---|---|---|
| A_OBS | 26 | 0 | 1 |
| B_INT | 26 | 0 | 1 |

## Null windows (false action = arm answered)

| run | A_OBS false action | B_INT false action | n_do |
|---|---|---|---|
| r0001 | no | no | 2 |
| r0004 | no | no | 3 |
| r0010 | no | no | 3 |

## Per fault type (treated; obs a/c/w | int a/c/w; a=abstained c=correct w=wrong)

| fault | runs | A_OBS a/c/w | B_INT a/c/w |
|---|---|---|---|
| cpu | 7 | 7/0/0 | 7/0/0 |
| latency | 8 | 8/0/0 | 8/0/0 |
| loss | 5 | 4/0/1 | 4/0/1 |
| memory | 7 | 7/0/0 | 7/0/0 |

## Per run (treated)

| run | fault | target | A_OBS | B_INT | n_do | probes ran | ev_top |
|---|---|---|---|---|---|---|---|
| r0000 | cpu | payment | abstained | abstained | 3 | 3 | 0.00 |
| r0002 | latency | cart | abstained | abstained | 2 | 2 | 0.00 |
| r0003 | cpu | currency | abstained | abstained | 2 | 2 | 0.00 |
| r0005 | loss | shipping | abstained | abstained | 3 | 3 | 0.00 |
| r0006 | latency | productcatalog | abstained | abstained | 2 | 2 | 0.00 |
| r0007 | memory | checkout | abstained | abstained | 2 | 2 | 0.00 |
| r0008 | loss | recommendation | abstained | abstained | 2 | 2 | 0.00 |
| r0009 | cpu | cart | abstained | abstained | 3 | 3 | 0.00 |
| r0011 | latency | checkout | abstained | abstained | 3 | 3 | 0.00 |
| r0012 | memory | shipping | abstained | abstained | 2 | 2 | 0.00 |
| r0013 | memory | email | abstained | abstained | 3 | 3 | 0.00 |
| r0014 | loss | checkout | abstained | abstained | 3 | 3 | 0.00 |
| r0015 | cpu | shipping | abstained | abstained | 2 | 2 | 0.00 |
| r0016 | cpu | productcatalog | abstained | abstained | 3 | 3 | 0.00 |
| r0017 | latency | shipping | abstained | abstained | 3 | 3 | 0.00 |
| r0018 | latency | email | abstained | abstained | 3 | 3 | 0.00 |
| r0019 | memory | recommendation | abstained | abstained | 3 | 3 | 0.00 |
| r0020 | latency | currency | abstained | abstained | 3 | 3 | 0.00 |
| r0021 | cpu | checkout | abstained | abstained | 3 | 3 | 0.00 |
| r0022 | memory | currency | abstained | abstained | 3 | 3 | 0.00 |
| r0023 | memory | payment | abstained | abstained | 2 | 2 | 0.00 |
| r0024 | latency | recommendation | abstained | abstained | 3 | 3 | 0.00 |
| r0025 | loss | email | wrong (shipping) | wrong (shipping) | 3 | 3 | 0.00 |
| r0026 | cpu | recommendation | abstained | abstained | 3 | 3 | 0.00 |
| r0027 | loss | payment | abstained | abstained | 2 | 2 | 0.00 |
| r0028 | memory | productcatalog | abstained | abstained | 2 | 2 | 0.00 |
| r0029 | latency | payment | abstained | abstained | 3 | 3 | 0.00 |

## H-C verdict

Verdict: **inconclusive** (not a demonstrated failure of the interventional method, and not a positive result). Only 30 of 144 planned runs completed (27 treated). The observational arm gave a usable diagnosis in 1 of 27 treated runs (correct 0, wrong 1; abstained 26), so correct-root accuracy was 0/27 for both arms. The interventional probes did execute (n_do > 0 in 30 of 30 runs, 79 probes in total), but no probe yielded any response evidence (maximum ev_top over treated runs = 0.00), far below the 2/3 answer threshold, so B_INT answered only where A_OBS had already answered; the arms produced differing outcomes in 0 of 30 runs. With 0 discordant pairs (b=0, c=0) the exact McNemar test has no information (p=1.0 by convention), so H-C is neither supported nor refuted at this sample size. This is not classed as not tested because the interventional arm ran end to end on 27 treated runs, but the observational stage almost never supplied a diagnosis for the probes to improve on, and the data cannot show that interventions help or do not help. Under the preregistered rule H-C is not supported.
