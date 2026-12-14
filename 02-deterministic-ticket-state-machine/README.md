# Deterministic Ticket State Machine

Two handlers process the same typed ticket proposals under the same policy.
The imperative baseline prepares a write against a snapshot and commits it
unconditionally. The target computes a proposed event with a pure transition
function and checks its version again while committing the event and snapshot
under one lock. The same-version race and redelivery fixtures expose the
difference. An ablation disables only that commit-time check on the target.

## Run

Requires CPython 3.11 or later. The module depends only on the standard library.
From this directory, run:

```sh
python3 -m unittest discover -v
python3 benchmark.py
```

The tests check 32 policy combinations per arm, rejection precedence, replay,
both race orders, duplicate delivery, the ablation and a two-thread barrier
smoke test. The benchmark prints newline-delimited JSON for acceptance first,
then the measured workloads. It uses three warm-up batches and 15 measured
batches of 2,000 fresh tickets per arm and workload. It alternates arm order
among batches. The race fixture alternates which prepared command commits
first. A separate untimed pass records peak traced Python allocation.

Percentiles summarise batch averages per dispatched command and have no
production request-tail interpretation. The replay workload includes six
dispatches, a clean replay and four corrupt-history checks per trace. Its rate
uses the six dispatches as the denominator. Compare arms within a workload.
The CPU figure is a compute-time proxy in seconds per million attempts.
Peak traced Python allocation is a high-water mark of live traced allocations
in a batch, with fixture construction excluded. It does not measure RSS.

Inputs are typed Command objects and an authenticated caller supplies the
trusted Role separately. The optional assignee is represented by None when
absent. The immutable Event records the proposed post-state and both schema
and policy versions. Replay verifies event continuity and recalculates the
post-state. The digest covers the canonical event representation. It provides
a reproducibility check without authenticating the history. This lab models
one in-memory aggregate without persistence or external effects.

## Verification evidence

The `results/` directory contains the test log, benchmark output, and Python
version from the run used to verify this source. Timing varies by machine.
The [Notion module page](https://app.notion.com/p/435c633ae23a8116a649f1f33cb84b0d)
contains the locked spec, measured comparison, and editorial progress.
