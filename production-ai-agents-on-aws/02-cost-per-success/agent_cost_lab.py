"""Compare cost per assignment and per successful task on paired fixtures."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Outcome:
    variant: str
    task_id: str
    scenario: str
    status: str


@dataclass(frozen=True)
class Usage:
    variant: str
    event_id: str
    task_id: str
    component: str
    microdollars: int


# (case count, passing cases, component costs per assigned case)
FIXTURES = {
    "control": {
        "routine": (12, 12, (("model", 2700), ("tool", 500))),
        "stale-data": (8, 7, (("model", 4300), ("tool", 700),
                             ("fallback-model", 2100), ("fallback-tool", 400))),
        "approval": (4, 3, (("model", 4900), ("tool", 500))),
    },
    "candidate": {
        "routine": (12, 12, (("model", 2300), ("tool", 400))),
        "stale-data": (8, 3, (("model", 4100), ("tool", 600),
                             ("fallback-model", 1200), ("fallback-tool", 300))),
        "approval": (4, 1, (("model", 4100), ("tool", 400))),
    },
}


def fixture():
    outcomes = []
    usage = []
    for variant, scenarios in FIXTURES.items():
        for scenario, (count, passed, components) in scenarios.items():
            for index in range(count):
                task_id = f"{scenario}-{index + 1}"
                if index < passed:
                    status = "pass"
                elif scenario == "approval":
                    status = "pending-at-cutoff"
                else:
                    status = "fail"
                outcomes.append(Outcome(variant, task_id, scenario, status))
                for ordinal, (component, amount) in enumerate(components):
                    event_id = f"{task_id}:{ordinal}"
                    usage.append(Usage(variant, event_id, task_id, component, amount))
    return outcomes, usage


def summarize(outcomes, usage, variant, scenario=None):
    cohort = {}
    for row in outcomes:
        if row.variant == variant and (scenario is None or row.scenario == scenario):
            if row.task_id in cohort:
                raise ValueError(f"Duplicate outcome for {row.task_id}")
            cohort[row.task_id] = row

    unique = {}
    for row in usage:
        if row.variant != variant:
            continue
        if row.microdollars < 0:
            raise ValueError(f"Negative charge for {row.event_id}")
        existing = unique.setdefault(row.event_id, row)
        if row != existing:
            raise ValueError(f"Conflicting data for {row.event_id}")

    if scenario is None:
        orphan_tasks = {row.task_id for row in unique.values()} - cohort.keys()
        if orphan_tasks:
            raise ValueError(f"Unmatched usage for {sorted(orphan_tasks)}")

    total = sum(row.microdollars for row in unique.values() if row.task_id in cohort)
    successes = sum(row.status == "pass" for row in cohort.values())
    return len(cohort), successes, total


def per_unit(total_microdollars, count):
    if count == 0:
        return None
    return Decimal(total_microdollars) / Decimal(count) / Decimal(1_000_000)


def main():
    outcomes, usage = fixture()
    expected = {"control": (24, 22, 120_000), "candidate": (24, 16, 100_000)}

    for variant in FIXTURES:
        result = summarize(outcomes, usage, variant)
        assert result == expected[variant]
        assigned, passed, total = result
        print(f"{variant}: {passed}/{assigned} passed, "
              f"${per_unit(total, 1):.6f} spend, "
              f"${per_unit(total, passed):.6f} per success")
        for scenario in FIXTURES[variant]:
            n, ok, spend = summarize(outcomes, usage, variant, scenario)
            print(f"  {scenario}: {ok}/{n}, ${per_unit(spend, ok):.6f} per success")

    # Collector redelivery reuses the event ID and contributes one charge.
    assert summarize(outcomes, usage + [usage[0]], "control") == expected["control"]
    retry = Usage("control", "billable-retry", usage[0].task_id, "model", 700)
    assert summarize(outcomes, usage + [retry], "control")[2] == 120_700

    conflicting = Usage("control", usage[0].event_id, usage[0].task_id, "model", 1)
    try:
        summarize(outcomes, usage + [conflicting], "control")
    except ValueError as error:
        assert "Conflicting data" in str(error)
    else:
        raise AssertionError("Expected conflicting usage to fail")

    assert per_unit(120_000, 0) is None
    print("Checked duplicate delivery, genuine retry, conflicting event and zero successes.")


if __name__ == "__main__":
    main()
