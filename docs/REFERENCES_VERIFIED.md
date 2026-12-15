# Reference check (errata for the superseded manuscript draft)

`docs/IEEE_ACCESS_MANUSCRIPT_DRAFT.md` is hash-protected (see `docs/D7_REVIEW_SHA256SUMS.txt`) and superseded, so it is not edited. This file records the result of checking its reference list against authoritative pages on 2026-12-15. Only the entries below were checked; every other entry in the draft is UNVERIFIED and must be checked before use.

## Wrong in the draft, corrected here

| Draft entry | Problem | Verified entry |
|---|---|---|
| Ikram et al., ICSE 2022, "Root cause analysis of anomalies in microservices using causal inference" | Wrong venue and title | A. Ikram, S. Chakraborty, S. Mitra, S. Saini, S. Bagchi, M. Kocaoglu, "Root Cause Analysis of Failures in Microservices through Causal Discovery," Advances in Neural Information Processing Systems 35 (NeurIPS 2022). This is the RCD method. Source: proceedings.neurips.cc. |
| Gan et al., ASPLOS 2021, "Sage: Practical and consistent anomaly detection and root cause analysis in microservices", pp. 878-893 | Wrong title, author list and pages | Y. Gan, M. Liang, S. Dev, D. Lo, C. Delimitrou, "Sage: Practical and Scalable ML-Driven Performance Debugging in Microservices," Proc. ASPLOS 2021, DOI 10.1145/3445814.3446700, pp. 135-151 (page range from NSF PAR record 10232630; confirm against the ACM page). |
| Zhang et al., ICSE 2023, "Sieve: Actionable root cause analysis for microservices via adaptive fault injection" | Not found in any source checked. Do not cite. The draft's sentences about Sieve must not be attributed to this entry. | The paper called Sieve that was found is J. Thalheim et al., "Sieve: Actionable Insights from Monitored Metrics in Microservices," arXiv:1709.06686 (extended report of a conference paper; confirm venue before citing). It is a metric-reduction and dependency-graph system, not an adaptive fault-injection system. |

## Missing from the draft but required (used in this repo's evaluation)

- RCAEval: L. Pham, H. Zhang, H. Ha, F. Salim, X. Zhang, "RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data," arXiv:2412.17015, DOI 10.48550/arXiv.2412.17015; dataset on Zenodo (record 14504480 / 14504481, v0.0.1, Dec 17 2024). The arXiv page lists a WWW'25 companion proceedings; confirm the final venue before citing.
- BARO, CIRCA, E-Diagnosis: used as baselines but not cited in the draft. Look up and verify each before citing.

## Not checked

Alvaro et al. (SIGMOD 2015), Basiri et al. (IEEE Software 2016), Chen et al. (INFOCOM 2014), Kandula et al. (SIGCOMM 2008), Pearl (2009), Spirtes et al. (2000), Wang et al. (CCGrid 2018), Wu et al. (NOMS 2020).
