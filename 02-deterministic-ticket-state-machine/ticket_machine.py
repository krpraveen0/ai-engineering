"""Single-process ticket transitions, commit, and replay for ticket-v1."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from enum import StrEnum
from hashlib import sha256
import json
from threading import Lock

SCHEMA_VERSION = 1
POLICY_VERSION = 1


class State(StrEnum):
    OPEN = "OPEN"
    ASSIGNED = "ASSIGNED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class Action(StrEnum):
    ASSIGN = "ASSIGN"
    RESOLVE = "RESOLVE"
    CLOSE = "CLOSE"
    REOPEN = "REOPEN"


class Role(StrEnum):
    AGENT = "AGENT"
    OPERATOR = "OPERATOR"


class Outcome(StrEnum):
    INVALID = "INVALID"
    FORBIDDEN = "FORBIDDEN"
    CONFLICT = "CONFLICT"
    ILLEGAL = "ILLEGAL"
    APPLIED = "APPLIED"


@dataclass(frozen=True, slots=True)
class Ticket:
    state: State = State.OPEN
    assignee: str | None = None
    version: int = 0


@dataclass(frozen=True, slots=True)
class Command:
    command_id: str
    action: Action
    expected_version: int
    assignee: str | None = None
    schema_version: int = SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class Event:
    schema_version: int
    policy_version: int
    command_id: str
    role: Role
    action: Action
    assignee: str | None
    before_version: int
    after: Ticket


EDGES = {
    (State.OPEN, Action.ASSIGN): State.ASSIGNED,
    (State.ASSIGNED, Action.RESOLVE): State.RESOLVED,
    (State.RESOLVED, Action.CLOSE): State.CLOSED,
    (State.RESOLVED, Action.REOPEN): State.OPEN,
}


def _valid_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _precondition(
    snapshot: Ticket, command: Command, trusted_role: Role
) -> Outcome | None:
    if (
        not isinstance(command, Command)
        or type(command.schema_version) is not int
        or command.schema_version != SCHEMA_VERSION
        or not _valid_text(command.command_id)
        or not isinstance(command.action, Action)
        or type(command.expected_version) is not int
        or command.expected_version < 0
    ):
        return Outcome.INVALID

    if command.action is Action.ASSIGN:
        if not _valid_text(command.assignee):
            return Outcome.INVALID
    elif command.assignee is not None:
        return Outcome.INVALID

    if not isinstance(trusted_role, Role) or (
        command.action in (Action.CLOSE, Action.REOPEN)
        and trusted_role is not Role.OPERATOR
    ):
        return Outcome.FORBIDDEN
    if command.expected_version != snapshot.version:
        return Outcome.CONFLICT
    return None


def _event(snapshot: Ticket, command: Command, role: Role, after: Ticket) -> Event:
    return Event(
        command.schema_version,
        POLICY_VERSION,
        command.command_id,
        role,
        command.action,
        command.assignee,
        snapshot.version,
        after,
    )


def transition(snapshot: Ticket, command: Command, trusted_role: Role) -> Outcome | Event:
    """Calculate a rejection or proposed event against an immutable snapshot."""
    rejection = _precondition(snapshot, command, trusted_role)
    if rejection is not None:
        return rejection
    next_state = EDGES.get((snapshot.state, command.action))
    if next_state is None:
        return Outcome.ILLEGAL
    assignee = snapshot.assignee
    if command.action is Action.ASSIGN:
        assignee = command.assignee
    elif command.action is Action.REOPEN:
        assignee = None
    after = Ticket(next_state, assignee, snapshot.version + 1)
    return _event(snapshot, command, trusted_role, after)


class VersionedTicketStore:
    """Own the snapshot and accepted event log for one aggregate."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._snapshot = Ticket()
        self._events: list[Event] = []

    def capture(self) -> tuple[Ticket, tuple[Event, ...]]:
        with self._lock:
            return self._snapshot, tuple(self._events)

    def _prepare(self, command: Command, trusted_role: Role) -> Outcome | Event:
        with self._lock:
            snapshot = self._snapshot
        return self._decide(snapshot, command, trusted_role)

    def _decide(self, snapshot: Ticket, command: Command, role: Role) -> Outcome | Event:
        return transition(snapshot, command, role)

    def _version_is_current(self, event: Event) -> bool:
        return event.before_version == self._snapshot.version

    def _commit(self, decision: Outcome | Event) -> Outcome:
        if isinstance(decision, Outcome):
            return decision
        with self._lock:
            if not self._version_is_current(decision):
                return Outcome.CONFLICT
            self._events.append(decision)
            self._snapshot = decision.after
        return Outcome.APPLIED

    def apply(self, command: Command, trusted_role: Role) -> Outcome:
        return self._commit(self._prepare(command, trusted_role))


class ImperativeTicketStore(VersionedTicketStore):
    """Teaching baseline with locked reads/writes and an unconditional commit."""

    def _decide(self, snapshot: Ticket, command: Command, role: Role) -> Outcome | Event:
        rejection = _precondition(snapshot, command, role)
        if rejection is not None:
            return rejection
        state, action = snapshot.state, command.action
        next_version = snapshot.version + 1
        if state is State.OPEN and action is Action.ASSIGN:
            after = Ticket(State.ASSIGNED, command.assignee, next_version)
        elif state is State.ASSIGNED and action is Action.RESOLVE:
            after = Ticket(State.RESOLVED, snapshot.assignee, next_version)
        elif state is State.RESOLVED and action is Action.CLOSE:
            after = Ticket(State.CLOSED, snapshot.assignee, next_version)
        elif state is State.RESOLVED and action is Action.REOPEN:
            after = Ticket(State.OPEN, None, next_version)
        else:
            return Outcome.ILLEGAL
        return _event(snapshot, command, role, after)

    def _version_is_current(self, event: Event) -> bool:
        return True


class ReplayError(ValueError):
    """The accepted history disagrees with the ticket-v1 contract."""


def replay(events: Iterable[Event]) -> Ticket:
    snapshot = Ticket()
    for index, event in enumerate(events, start=1):
        if type(event.schema_version) is not int or event.schema_version != SCHEMA_VERSION:
            raise ReplayError(f"event {index}: unsupported schema version")
        if type(event.policy_version) is not int or event.policy_version != POLICY_VERSION:
            raise ReplayError(f"event {index}: unsupported policy version")
        if type(event.before_version) is not int or event.before_version != snapshot.version:
            raise ReplayError(f"event {index}: discontinuous before version")
        command = Command(
            event.command_id, event.action, event.before_version,
            event.assignee, event.schema_version,
        )
        decision = transition(snapshot, command, event.role)
        if isinstance(decision, Outcome):
            raise ReplayError(f"event {index}: command is {decision}")
        if (
            not isinstance(event.after, Ticket)
            or type(event.after.version) is not int
            or not isinstance(event.after.state, State)
            or decision.after != event.after
        ):
            raise ReplayError(f"event {index}: after snapshot mismatch")
        snapshot = decision.after
    return snapshot


def event_digest(events: Iterable[Event]) -> str:
    canonical = json.dumps(
        [asdict(event) for event in events],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(canonical.encode("utf-8")).hexdigest()
