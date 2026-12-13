# Sieve baseline: NOT run (no runnable public code for this task)

Status: not obtainable/runnable. No re-implementation is labelled Sieve. (The repo has `src/rift/baselines/sieve_like.py`, a pre-v4
"SIEVE-LIKE" propagation heuristic; it is NOT Sieve and is not used or reported as such in v4.)

## What was searched (web search + page fetches, 2026-12)
1. "Sieve attention-based sampling ... code github" and "... artifact zenodo". The attention-based paper is Huang, Chen, Yu, Chen, Zheng,
   "Sieve: Attention-based Sampling of End-to-End Trace Data in Distributed Microservice Systems", ICWS 2021, pp. 436-446. No GitHub repo or
   Zenodo/DOI artifact was found (GitHub repository search for the title keywords returned 0 results; search engines returned only the paper
   citation and third-party summaries, e.g. https://docc-lab.github.io/reading-group/sieve).
2. A different system with the same name: Sieve (Thalheim et al., Middleware 2017, arXiv 1709.06686, Actionable Insights from Monitored
   Metrics in Microservices). Code exists at https://sieve-microservices.github.io (repos kshape, scalegraph-scripts, rca-evaluation, kolla).
   Not usable here: its RCA case study (sieve-microservices/rca-evaluation: folders measurement-infrastructure, rally-scenarios, scripts, src)
   targets OpenStack (Rally scenarios, Kolla) and, per the paper, compares metric-dependency graphs of a good and a faulty deployment
   version, i.e. a differential analysis; it is not a per-incident RCA on single-service metric series. Repo archived 2022-03-01,
   license CC BY-NC 4.0, no README describing inputs.

## What is missing
* ICWS-2021 Sieve: no public code at all. It is a trace sampler (needs end-to-end trace streams; sampling probability from trace
  features), not itself an RCA ranker. Our dev/calib data (RCAEval RE1 via the service-level metric adapter) has no trace input, and an RCA
  stage would have to be invented.
* Metrics Sieve: code is tied to OpenStack/sysdig/InfluxDB collection and differential version comparison; adapting it to RCAEval would be
  a new method, not the published one.

## Decision
Report Sieve as "no public runnable implementation; not compared". If a reviewer insists, the honest substitute is the clearly named
`SIEVE-LIKE` heuristic already in the repo, in an appendix only, never labelled Sieve.
