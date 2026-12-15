# Handover checklist for the human author(s)

These items were NOT done by the automated validation job and must be handled by a person before any submission. Nothing here has been decided or asserted on anyone's behalf.

## 1. Approvals and policy
- [ ] **Employer publication / IP approval.** Obtain the employer's written publication and intellectual-property approval before submitting, posting a preprint or releasing code/data. Not requested or assumed here.
- [ ] **Independent human reviewer.** Name an independent human reviewer (no involvement in the design or analysis). The files `docs/D7_*` contain a review-invitation template and candidate shortlist, but no review has taken place.
- [ ] **IEEE Access policy on AI-assisted content.** Check the current IEEE Access / IEEE author guidelines on use of generative AI in writing, analysis and code, and prepare the required disclosure. Parts of the analysis, code and documentation in this repository were produced with AI assistance.
- [ ] **Template and author details.** Use the current IEEE Access template; author names, affiliations, ORCIDs, funding and conflict-of-interest statements are yet to be written.
- [ ] **Cover-letter positioning.** Decide how to position the work (safety-first selective RCA / negative-result and evaluation-methodology study). Do not describe v4 or v4.1 as a better RCA method; v4 has lower accuracy and coverage than BARO and V3-OBS (see `docs/CLAIMS.md`).

## 2. Scientific items still open
- [ ] **Lambda argument.** The cost ratio lambda (cost of a wrong answer relative to the value of a correct one) is not justified. `docs/LAMBDA_NOTE.md` only tabulates what each lambda means. The authors must argue a lambda range from operations data (incident cost, mean time to repair, escalation cost); no cost estimate has been invented.
- [ ] **Equal-budget baseline tuning is NOT achieved.** BARO, MicroRCA and E-Diagnosis received 40 configurations each, but were scored on subsets of the 645 dev cases (109, 98 and 27 cases). RCD and CIRCA have one default configuration. Decide whether to re-tune on all dev data (a new, separately preregistered run) or to report the unequal budget as a limitation.
- [ ] **Single benchmark family.** RE1, RE2 and RE3 all come from the same three testbeds. RE3 is a different fault family (code-level faults), so it is an out-of-distribution test, not an independent system. A different benchmark (for example another system or dataset) would be needed to answer the generality criticism.
- [ ] **Live part.** Interventions were run only as a 30-run feasibility pilot (H-C inconclusive). Decide whether to run the full 144-run matrix or to drop live claims entirely.
- [ ] **Unhashed post-freeze script.** `scripts/v4_live_arm_breakdown.py` is not in the v4 freeze list (OPEN_FLAWS 50). Decide how to document it.
- [ ] **Sieve and MicroRCA.** Sieve was not obtainable; MicroRCA is a re-implementation. Either obtain the original implementations or keep the labels.
- [ ] **Protected file with leftover identifiers.** `artifacts/stage4_intervention_results.json` still contains internal identifiers (it is hash-protected). Decide whether to regenerate and re-hash it, or to remove it from the public release.

## 3. References (all UNVERIFIED unless noted)
No reference was checked against an authoritative source (publisher, DOI, DBLP) by the automated job. The list below is as claimed in `docs/IEEE_ACCESS_MANUSCRIPT_DRAFT.md`; verify every entry (authors, year, venue, pages, DOI) before use.

| # | Claimed reference | Status |
|---|---|---|
| 1 | Alvaro et al., "Lineage-driven fault injection", ACM SIGMOD 2015, pp. 515-526 | unverified |
| 2 | Basiri et al., "Chaos Engineering", IEEE Software 33(3), 2016, pp. 35-41 | unverified |
| 3 | Chen et al., "CauseInfer", IEEE INFOCOM 2014, pp. 1337-1345 | unverified |
| 4 | Gan et al., "Sage", ASPLOS 2021, pp. 878-893 | unverified |
| 5 | Ikram et al., "Root cause analysis of anomalies in microservices using causal inference", ICSE 2022 | unverified |
| 6 | Kandula et al., "Detailed diagnosis in enterprise networks", SIGCOMM 2008, pp. 243-254 | unverified |
| 7 | Pearl, Causality, 2nd ed., Cambridge University Press, 2009 | unverified |
| 8 | Spirtes, Glymour, Scheines, Causation, Prediction, and Search, 2nd ed., MIT Press, 2000 | unverified |
| 9 | Wang et al., "CloudRanger", IEEE/ACM CCGrid 2018, pp. 112-121 | unverified |
| 10 | Wu et al., "MicroRCA", IEEE/IFIP NOMS 2020 | unverified |
| 11 | Zhang et al., "Sieve", ICSE 2023 | unverified |
| - | RCAEval benchmark (Zenodo record 14590730; paper cited in the dataset notes as arXiv 2412.17015) and the baselines BARO, CIRCA, RCD, E-Diagnosis (used via RCAEval 1.12.3) | no reference entries exist in the draft; must be added and verified |

Page ranges in entries 4, 5 and 11 look like placeholders ("1-12", "1-13") and must be checked.

## 4. Release and security
- [ ] **Data and code DOI.** Create a DOI (for example via Zenodo) for the code, the per-case artifacts and the analysis outputs; decide the license for each.
- [ ] **Data release decision.** RCAEval data is third-party (Zenodo record 14590730); check its license before redistributing any derived views. The repository does not contain the raw data.
- [ ] **Credential rotation.** Rotate any credential that was ever exposed to the automated job or stored in a local file (the VM account used for this validation, and any account whose name or password appeared in working notes). Confirm no credential exists in git history of any clone (`git log -p` scan), not just the tree.
- [ ] **Repository name.** The repository and `CITATION.cff` title still say "Intervention-Grounded" (kept deliberately). Reconsider the name, because the interventional part is only a 30-run feasibility pilot.
- [ ] **Public history.** Internal host names were scrubbed from the tree, but earlier commits (tags `v3-frozen`, `prereg-v4`, `v4-final`, `v4-release`) may still contain them; history was not rewritten.
