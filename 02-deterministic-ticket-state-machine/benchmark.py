"""Run the ticket-v1 acceptance readout and fixed paired CPU benchmark."""

from dataclasses import dataclass
from math import ceil
import os
import platform
from statistics import median
from time import perf_counter_ns, process_time_ns
import tracemalloc
from collections.abc import Callable
from pathlib import Path
import json

from test_ticket_machine import (
    AGENT, APPLIED, ARMS, CLEAN, CLEAN_EVENTS, CONFLICT, CORRUPTED_HISTORIES,
    MIXED, MIXED_OUTCOMES, PREFIXES, RACE, REDELIVERY, RULE_ORACLE,
    UncheckedTransitionStore, interleaved, sequential,
)
from ticket_machine import Action, Command, Event, ReplayError, Ticket, event_digest, replay

TRACES = 2_000
WARMUP_BATCHES = 3
MEASURED_BATCHES = 15


def replay_compatibility(arm, _index):
    store, outcomes = sequential(arm, CLEAN)
    _, events = store.capture()
    restored = replay(events)
    errors = []
    for _, broken_events, _ in CORRUPTED_HISTORIES:
        try:
            replay(broken_events)
        except ReplayError as error:
            errors.append(str(error))
    return store, outcomes, restored, tuple(errors)


@dataclass(frozen=True)
class Workload:
    name: str
    attempts: int
    run: Callable


WORKLOADS = (
    Workload("clean", len(CLEAN), lambda arm, _: sequential(arm, CLEAN)),
    Workload("rejection_mix", len(MIXED), lambda arm, _: sequential(arm, MIXED)),
    Workload("same_version_race", len(RACE), lambda arm, i: interleaved(arm, RACE, bool(i % 2))),
    Workload("interleaved_redelivery", len(REDELIVERY), lambda arm, _: interleaved(arm, REDELIVERY)),
    Workload("replay_compatibility", len(CLEAN), replay_compatibility),
)


def emit(**fields):
    print(json.dumps(fields, sort_keys=True), flush=True)


def rule_mismatches(arm):
    mismatches = 0
    for (state, role), expected_outcomes in RULE_ORACLE.items():
        for action, expected in zip(Action, expected_outcomes, strict=True):
            store, _ = sequential(arm, PREFIXES[state])
            snapshot, _ = store.capture()
            command = Command("oracle", action, snapshot.version, "Bo" if action is Action.ASSIGN else None)
            mismatches += store.apply(command, role) != expected
    return mismatches


def replay_status(snapshot: Ticket, events: tuple[Event, ...]):
    try:
        return "matches" if replay(events) == snapshot else "snapshot mismatch"
    except ReplayError as error:
        return str(error)


def acceptance_readout():
    for arm in ARMS:
        mismatches = rule_mismatches(arm)
        if mismatches:
            raise AssertionError(f"{arm.__name__}: {mismatches} policy mismatches")
        emit(arm=arm.__name__, oracle_commands=32, policy_mismatches=mismatches)
        for name, trace, expected in (
            ("clean", CLEAN, (APPLIED,) * 6),
            ("rejection_mix", MIXED, MIXED_OUTCOMES),
        ):
            store, outcomes = sequential(arm, trace)
            snapshot, events = store.capture()
            emit(
                arm=arm.__name__, fixture=name, outcomes=outcomes, final_version=snapshot.version,
                events=len(events), fixture_decision_mismatches=sum(a != b for a, b in zip(
                    outcomes, expected, strict=True
                )), event_sha256=event_digest(events), replay=replay_status(snapshot, events),
            )

        for name, trace, reverse in (
            ("same_version_race_ada_first", RACE, False),
            ("same_version_race_bo_first", RACE, True),
            ("interleaved_redelivery", REDELIVERY, False),
        ):
            store, outcomes = interleaved(arm, trace, reverse)
            snapshot, events = store.capture()
            emit(
                arm=arm.__name__, fixture=name, outcomes=outcomes,
                extra_commits=max(0, len(events) - 1), winner=snapshot.assignee,
                version_pairs=[(event.before_version, event.after.version) for event in events],
                version_continuity_violations=sum(
                    event.before_version != i or event.after.version != i + 1
                    for i, event in enumerate(events)
                ),
                replay=replay_status(snapshot, events),
            )

        store, _, restored, errors = replay_compatibility(arm, 0)
        snapshot, events = store.capture()
        emit(
            arm=arm.__name__, fixture="replay_compatibility", live_snapshot_matches=restored == snapshot,
            clean_digest_matches=event_digest(events) == event_digest(CLEAN_EVENTS),
            rejected_histories=len(errors), errors=errors,
        )

    for reverse in (False, True):
        store, outcomes = interleaved(UncheckedTransitionStore, RACE, reverse)
        snapshot, events = store.capture()
        emit(
            arm=UncheckedTransitionStore.__name__, fixture="commit_predicate_ablation",
            order="Bo first" if reverse else "Ada first", outcomes=outcomes,
            extra_commits=len(events) - 1, replay=replay_status(snapshot, events),
        )


def batch(workload, arm):
    for index in range(TRACES):
        workload.run(arm, index)


def nearest_rank(samples, fraction):
    return sorted(samples)[ceil(len(samples) * fraction) - 1]


def performance_readout(workload):
    for index in range(WARMUP_BATCHES):
        for arm in (ARMS if index % 2 == 0 else ARMS[::-1]):
            batch(workload, arm)

    measurements = {arm: [] for arm in ARMS}
    attempts_per_batch = TRACES * workload.attempts
    for index in range(MEASURED_BATCHES):
        for arm in (ARMS if index % 2 == 0 else ARMS[::-1]):
            cpu_start = process_time_ns()
            start = perf_counter_ns()
            batch(workload, arm)
            wall_elapsed = perf_counter_ns() - start
            cpu_elapsed = process_time_ns() - cpu_start
            measurements[arm].append((wall_elapsed, cpu_elapsed))

    for arm, samples in measurements.items():
        tracemalloc.start()
        try:
            batch(workload, arm)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        wall_ns = [wall / attempts_per_batch for wall, _ in samples]
        cpu_ns = [cpu / attempts_per_batch for _, cpu in samples]
        emit(
            arm=arm.__name__, workload=workload.name, batches=MEASURED_BATCHES,
            traces=MEASURED_BATCHES * TRACES, attempts=MEASURED_BATCHES * attempts_per_batch,
            p50_ns_per_attempt=round(nearest_rank(wall_ns, 0.50), 2),
            p95_ns_per_attempt=round(nearest_rank(wall_ns, 0.95), 2),
            median_cpu_seconds_per_million_attempts=round(median(cpu_ns) / 1000, 4),
            peak_traced_python_bytes=peak,
        )


def cpu_description():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, value = line.partition(":")
            if key.strip() in ("model name", "Hardware", "Processor") and value.strip():
                return value.strip()
    except OSError:
        # Fall back to platform data on hosts without /proc.
        return platform.processor() or platform.machine()
    return platform.processor() or platform.machine()


def main():
    emit(
        python=platform.python_version(), implementation=platform.python_implementation(),
        os=platform.platform(), cpu=cpu_description(), logical_cpus=os.cpu_count(),
        affinity_cpus=len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        traces_per_batch=TRACES, warmup_batches=WARMUP_BATCHES, measured_batches=MEASURED_BATCHES,
    )
    acceptance_readout()
    for workload in WORKLOADS:
        performance_readout(workload)


if __name__ == "__main__":
    main()
