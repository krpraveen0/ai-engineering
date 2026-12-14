"""Independent acceptance oracle and deterministic interleaving fixtures."""

from dataclasses import replace
from threading import Barrier, Thread
import unittest

from ticket_machine import (
    Action, Command, Event, ImperativeTicketStore, Outcome, ReplayError, Role,
    State, Ticket, VersionedTicketStore, event_digest, replay, transition,
)

ARMS = (ImperativeTicketStore, VersionedTicketStore)
AGENT = Role.AGENT
OPERATOR = Role.OPERATOR
CLEAN = (
    (Command("c1", Action.ASSIGN, 0, "Ada"), AGENT),
    (Command("c2", Action.RESOLVE, 1), AGENT),
    (Command("c3", Action.REOPEN, 2), OPERATOR),
    (Command("c4", Action.ASSIGN, 3, "Bo"), AGENT),
    (Command("c5", Action.RESOLVE, 4), AGENT),
    (Command("c6", Action.CLOSE, 5), OPERATOR),
)
CLEAN_EVENTS = (
    Event(1, 1, "c1", AGENT, Action.ASSIGN, "Ada", 0, Ticket(State.ASSIGNED, "Ada", 1)),
    Event(1, 1, "c2", AGENT, Action.RESOLVE, None, 1, Ticket(State.RESOLVED, "Ada", 2)),
    Event(1, 1, "c3", OPERATOR, Action.REOPEN, None, 2, Ticket(State.OPEN, None, 3)),
    Event(1, 1, "c4", AGENT, Action.ASSIGN, "Bo", 3, Ticket(State.ASSIGNED, "Bo", 4)),
    Event(1, 1, "c5", AGENT, Action.RESOLVE, None, 4, Ticket(State.RESOLVED, "Bo", 5)),
    Event(1, 1, "c6", OPERATOR, Action.CLOSE, None, 5, Ticket(State.CLOSED, "Bo", 6)),
)
MIXED = (
    (Command("bad", Action.ASSIGN, 0, " "), AGENT),
    (Command("early", Action.RESOLVE, 0), AGENT),
    CLEAN[0],
    CLEAN[0],
    (Command("stale", Action.RESOLVE, 0), AGENT),
    CLEAN[1],
    (Command("denied", Action.CLOSE, 2), AGENT),
    (Command("close", Action.CLOSE, 2), OPERATOR),
)
MIXED_OUTCOMES = (
    Outcome.INVALID, Outcome.ILLEGAL, Outcome.APPLIED, Outcome.CONFLICT,
    Outcome.CONFLICT, Outcome.APPLIED, Outcome.FORBIDDEN, Outcome.APPLIED,
)
MIXED_EVENTS = (
    CLEAN_EVENTS[0],
    CLEAN_EVENTS[1],
    Event(1, 1, "close", OPERATOR, Action.CLOSE, None, 2, Ticket(State.CLOSED, "Ada", 3)),
)
RACE = (CLEAN[0], (Command("race", Action.ASSIGN, 0, "Bo"), OPERATOR))
REDELIVERY = (CLEAN[0], CLEAN[0])
APPLIED = Outcome.APPLIED
CONFLICT = Outcome.CONFLICT

# Outcomes for ASSIGN, RESOLVE, CLOSE, REOPEN, in that order.
RULE_ORACLE = {
    (State.OPEN, AGENT): ("APPLIED", "ILLEGAL", "FORBIDDEN", "FORBIDDEN"),
    (State.OPEN, OPERATOR): ("APPLIED", "ILLEGAL", "ILLEGAL", "ILLEGAL"),
    (State.ASSIGNED, AGENT): ("ILLEGAL", "APPLIED", "FORBIDDEN", "FORBIDDEN"),
    (State.ASSIGNED, OPERATOR): ("ILLEGAL", "APPLIED", "ILLEGAL", "ILLEGAL"),
    (State.RESOLVED, AGENT): ("ILLEGAL", "ILLEGAL", "FORBIDDEN", "FORBIDDEN"),
    (State.RESOLVED, OPERATOR): ("ILLEGAL", "ILLEGAL", "APPLIED", "APPLIED"),
    (State.CLOSED, AGENT): ("ILLEGAL", "ILLEGAL", "FORBIDDEN", "FORBIDDEN"),
    (State.CLOSED, OPERATOR): ("ILLEGAL", "ILLEGAL", "ILLEGAL", "ILLEGAL"),
}
PREFIXES = {
    State.OPEN: (),
    State.ASSIGNED: CLEAN[:1],
    State.RESOLVED: CLEAN[:2],
    State.CLOSED: CLEAN[:2] + (MIXED[-1],),
}
CORRUPTED_HISTORIES = (
    ("dropped middle", CLEAN_EVENTS[:2] + CLEAN_EVENTS[3:], "discontinuous before version"),
    ("changed after", (replace(CLEAN_EVENTS[0], after=Ticket(State.ASSIGNED, "Mallory", 1)),)
     + CLEAN_EVENTS[1:], "after snapshot mismatch"),
    ("unknown policy", (replace(CLEAN_EVENTS[0], policy_version=2),) + CLEAN_EVENTS[1:],
     "unsupported policy version"),
    ("unknown schema", (replace(CLEAN_EVENTS[0], schema_version=2),) + CLEAN_EVENTS[1:],
     "unsupported schema version"),
)


class UncheckedTransitionStore(VersionedTicketStore):
    """Ablation. Only the commit-time version predicate changes."""

    def _version_is_current(self, event: Event) -> bool:
        return True


def sequential(arm, trace):
    store = arm()
    outcomes = tuple(store.apply(*attempt) for attempt in trace)
    return store, outcomes


def interleaved(arm, trace, reverse=False):
    store = arm()
    first, second = (store._prepare(*attempt) for attempt in trace)
    decisions = (second, first) if reverse else (first, second)
    outcomes = tuple(store._commit(decision) for decision in decisions)
    return store, outcomes


class TicketContractTests(unittest.TestCase):
    def test_clean_trace_and_exact_event_history(self):
        for arm in ARMS:
            with self.subTest(arm=arm.__name__):
                store, outcomes = sequential(arm, CLEAN)
                self.assertEqual(outcomes, (APPLIED,) * 6)
                self.assertEqual(store.capture(), (Ticket(State.CLOSED, "Bo", 6), CLEAN_EVENTS))
                self.assertEqual(event_digest(store.capture()[1]), event_digest(CLEAN_EVENTS))

    def test_rejection_mix_and_exact_event_history(self):
        for arm in ARMS:
            with self.subTest(arm=arm.__name__):
                store, outcomes = sequential(arm, MIXED)
                self.assertEqual(outcomes, MIXED_OUTCOMES)
                self.assertEqual(store.capture(), (Ticket(State.CLOSED, "Ada", 3), MIXED_EVENTS))

    def test_exhaustive_transition_oracle(self):
        for (state, role), outcomes in RULE_ORACLE.items():
            for action, expected in zip(Action, outcomes, strict=True):
                for arm in ARMS:
                    with self.subTest(state=state, role=role, action=action, arm=arm.__name__):
                        store, _ = sequential(arm, PREFIXES[state])
                        snapshot, events = store.capture()
                        self.assertIs(snapshot.state, state)
                        assignee = "Bo" if action is Action.ASSIGN else None
                        cmd = Command("oracle", action, snapshot.version, assignee)
                        self.assertEqual(store.apply(cmd, role), expected)
                        if expected != APPLIED:
                            self.assertEqual(store.capture(), (snapshot, events))

    def test_revision_validation_and_precedence(self):
        for arm in ARMS:
            store, _ = sequential(arm, CLEAN[:1])
            initial = store.capture()
            cases = (
                (Command("stale", Action.RESOLVE, 0), AGENT, CONFLICT),
                (Command("future", Action.RESOLVE, 2), AGENT, CONFLICT),
                (Command("wrong edge", Action.ASSIGN, 2, "Bo"), AGENT, CONFLICT),
                (Command("denied", Action.CLOSE, 0), AGENT, Outcome.FORBIDDEN),
                (Command("bad", Action.CLOSE, True), AGENT, Outcome.INVALID),
                (Command("bad", Action.RESOLVE, False), AGENT, Outcome.INVALID),
                (Command("bad", Action.RESOLVE, -1), AGENT, Outcome.INVALID),
                (Command("bad", Action.RESOLVE, "1"), AGENT, Outcome.INVALID),
                (Command("bad", Action.RESOLVE, 1.0), AGENT, Outcome.INVALID),
            )
            for cmd, role, expected in cases:
                with self.subTest(arm=arm.__name__, cmd=cmd):
                    self.assertIs(store.apply(cmd, role), expected)
                    self.assertEqual(store.capture(), initial)

    def test_payload_validation_and_precedence(self):
        for arm in ARMS:
            store = arm()
            cases = (
                Command("id", Action.ASSIGN, 0),
                Command("id", Action.ASSIGN, 0, 42),
                Command("id", Action.ASSIGN, 0, "  "),
                Command("id", Action.CLOSE, 9, ""),
                Command("", Action.RESOLVE, 0),
                Command("id", "RESOLVE", 0),
                Command("id", Action.RESOLVE, 0, schema_version=2),
                Command("id", Action.RESOLVE, 0, schema_version=True),
            )
            for cmd in cases:
                with self.subTest(arm=arm.__name__, command=cmd):
                    self.assertIs(store.apply(cmd, AGENT), Outcome.INVALID)
                    self.assertEqual(store.capture(), (Ticket(), ()))

    def test_transition_is_pure_and_repeatable(self):
        snapshot = Ticket(State.RESOLVED, "Ada", 2)
        command, role = CLEAN[2]
        self.assertEqual(transition(snapshot, command, role), CLEAN_EVENTS[2])
        self.assertEqual(transition(snapshot, command, role), CLEAN_EVENTS[2])
        self.assertEqual(snapshot, Ticket(State.RESOLVED, "Ada", 2))
        self.assertIs(transition(snapshot, command, AGENT), Outcome.FORBIDDEN)

    def test_same_version_race_both_commit_orders(self):
        for reverse, first, last in ((False, "Ada", "Bo"), (True, "Bo", "Ada")):
            with self.subTest(reverse=reverse):
                baseline, outcomes = interleaved(ImperativeTicketStore, RACE, reverse)
                self.assertEqual(outcomes, (APPLIED, APPLIED))
                snapshot, events = baseline.capture()
                self.assertEqual(snapshot, Ticket(State.ASSIGNED, last, 1))
                self.assertEqual([event.after.version for event in events], [1, 1])
                with self.assertRaisesRegex(ReplayError, "event 2: discontinuous"):
                    replay(events)

                target, outcomes = interleaved(VersionedTicketStore, RACE, reverse)
                self.assertEqual(outcomes, (APPLIED, CONFLICT))
                snapshot, events = target.capture()
                self.assertEqual(snapshot, Ticket(State.ASSIGNED, first, 1))
                self.assertEqual(len(events), 1)
                self.assertEqual(replay(events), snapshot)

    def test_interleaved_redelivery(self):
        baseline, outcomes = interleaved(ImperativeTicketStore, REDELIVERY)
        self.assertEqual(outcomes, (APPLIED, APPLIED))
        self.assertEqual(baseline.capture()[1], (CLEAN_EVENTS[0],) * 2)
        target, outcomes = interleaved(VersionedTicketStore, REDELIVERY)
        self.assertEqual(outcomes, (APPLIED, CONFLICT))
        self.assertEqual(target.capture(), (CLEAN_EVENTS[0].after, CLEAN_EVENTS[:1]))

    def test_commit_predicate_ablation(self):
        for trace in (RACE, REDELIVERY):
            for reverse in (False, True):
                target, outcomes = interleaved(VersionedTicketStore, trace, reverse)
                unchecked, unchecked_outcomes = interleaved(UncheckedTransitionStore, trace, reverse)
                self.assertEqual(outcomes, (APPLIED, CONFLICT))
                self.assertEqual(unchecked_outcomes, (APPLIED, APPLIED))
                self.assertEqual(target.capture()[1], unchecked.capture()[1][:1])
                with self.assertRaisesRegex(ReplayError, "event 2: discontinuous"):
                    replay(unchecked.capture()[1])

    def test_barrier_synchronises_independent_prepares(self):
        store = VersionedTicketStore()
        gate = Barrier(2, timeout=5)
        outcomes = [None, None]

        def worker(index, attempt):
            decision = store._prepare(*attempt)
            gate.wait()
            outcomes[index] = store._commit(decision)

        threads = [Thread(target=worker, args=(i, attempt)) for i, attempt in enumerate(RACE)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=6)
            self.assertFalse(thread.is_alive())
        self.assertCountEqual(outcomes, (APPLIED, CONFLICT))
        snapshot, events = store.capture()
        self.assertEqual(len(events), 1)
        self.assertEqual(replay(events), snapshot)

    def test_replay_compatibility(self):
        for arm in ARMS:
            with self.subTest(arm=arm.__name__):
                store, _ = sequential(arm, CLEAN)
                snapshot, events = store.capture()
                self.assertEqual(replay(events), snapshot)
                self.assertEqual(event_digest(events), event_digest(CLEAN_EVENTS))
        for name, events, reason in CORRUPTED_HISTORIES:
            with self.subTest(history=name):
                with self.assertRaisesRegex(ReplayError, reason):
                    replay(events)

    def test_replay_checks_types_and_empty_history(self):
        self.assertEqual(replay(()), Ticket())
        for event in (
            replace(CLEAN_EVENTS[0], schema_version=True),
            replace(CLEAN_EVENTS[0], policy_version=True),
            replace(CLEAN_EVENTS[0], before_version=False),
            replace(CLEAN_EVENTS[0], after=Ticket(State.ASSIGNED, "Ada", True)),
            replace(CLEAN_EVENTS[0], after=Ticket("ASSIGNED", "Ada", 1)),
        ):
            with self.subTest(event=event):
                with self.assertRaises(ReplayError):
                    replay((event,))


if __name__ == "__main__":
    unittest.main()
