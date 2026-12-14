"""Demonstrate recovery across separate processes and separate SQLite databases."""

import argparse
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ACTION_ID = "workspace-7:request-427:create-ticket:v1"
PAYLOAD = "Investigate stale inventory count"
CRASH_STATUS = 17


def open_store(directory, name):
    return closing(sqlite3.connect(directory / name))


def record_action(directory, action_id, payload, deduplicate):
    with open_store(directory, "tickets.db") as tickets, tickets:
        tickets.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY,
                action_id TEXT UNIQUE,
                payload TEXT NOT NULL
            )
        """)
        if not deduplicate:
            row = tickets.execute(
                "INSERT INTO tickets (payload) VALUES (?)", (payload,)
            )
            return row.lastrowid

        tickets.execute(
            """
            INSERT INTO tickets (action_id, payload) VALUES (?, ?)
            ON CONFLICT (action_id) DO NOTHING
            """,
            (action_id, payload),
        )
        ticket_id, original_payload = tickets.execute(
            "SELECT id, payload FROM tickets WHERE action_id = ?", (action_id,)
        ).fetchone()
        if original_payload != payload:
            raise ValueError("An action ID was reused with a different payload")
        return ticket_id


def run_worker(directory, mode, approved, crash_at):
    with open_store(directory, "checkpoints.db") as state, state:
        state.execute("""
            CREATE TABLE IF NOT EXISTS receipts (
                action_id TEXT PRIMARY KEY,
                ticket_id INTEGER NOT NULL
            )
        """)
        receipt = state.execute(
            "SELECT ticket_id FROM receipts WHERE action_id = ?", (ACTION_ID,)
        ).fetchone()
        if receipt:
            print(json.dumps({"outcome": "checkpoint hit", "ticket_id": receipt[0]}))
            return

        if not approved:
            print(json.dumps({"outcome": "waiting for approval"}))
            return
        if crash_at == "before":
            raise SystemExit(CRASH_STATUS)

        ticket_id = record_action(directory, ACTION_ID, PAYLOAD, mode == "deduplicated")
        if crash_at == "after":
            raise SystemExit(CRASH_STATUS)

        state.execute(
            "INSERT INTO receipts (action_id, ticket_id) VALUES (?, ?)",
            (ACTION_ID, ticket_id),
        )

    print(json.dumps({"outcome": "completed", "ticket_id": ticket_id}))


def count_rows(directory, filename, table):
    path = directory / filename
    if not path.exists():
        return 0
    with open_store(directory, filename) as store:
        return store.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def invoke(directory, mode, approved, crash_at="none"):
    args = [
        sys.executable, str(Path(__file__).resolve()), "--worker", str(directory),
        "--mode", mode, "--crash-at", crash_at,
    ]
    if approved:
        args.append("--approved")
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if crash_at != "none":
        if result.returncode != CRASH_STATUS:
            raise RuntimeError(f"Expected exit {CRASH_STATUS}, got {result.returncode}")
        return {"outcome": "worker exited"}
    result.check_returncode()
    return json.loads(result.stdout)


def run_demo():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        scenarios = [
            ("Crash after write, no deduplication", "plain", True, "after", (1, 2, 1)),
            ("Crash after write, sink deduplicates", "deduplicated", True, "after", (1, 1, 1)),
            ("Crash before write, sink deduplicates", "deduplicated", True, "before", (0, 1, 1)),
            ("Approval missing", "deduplicated", False, "none", (0, 0, 0)),
        ]
        for index, (label, mode, approved, crash_at, expected) in enumerate(scenarios):
            directory = root / str(index)
            directory.mkdir()
            invoke(directory, mode, approved, crash_at)
            tickets_before = count_rows(directory, "tickets.db", "tickets")
            receipts_before = count_rows(directory, "checkpoints.db", "receipts")
            assert receipts_before == 0, label

            resumed = invoke(directory, mode, approved)
            again = invoke(directory, mode, approved)
            tickets_after = count_rows(directory, "tickets.db", "tickets")
            receipts_after = count_rows(directory, "checkpoints.db", "receipts")
            assert (tickets_before, tickets_after, receipts_after) == expected, label
            assert again["outcome"] == ("checkpoint hit" if approved else "waiting for approval")
            if approved:
                assert resumed["ticket_id"] == again["ticket_id"]
                assert resumed["ticket_id"] == tickets_after
            print(f"{label}: tickets {tickets_before} -> {tickets_after}, "
                  f"receipts {receipts_before} -> {receipts_after}, next run: {again['outcome']}")

        try:
            record_action(root / "1", ACTION_ID, "A conflicting payload", True)
        except ValueError:
            print("Reused action ID with changed payload: rejected")
        else:
            raise AssertionError("Expected a payload conflict")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--mode", choices=["plain", "deduplicated"])
    parser.add_argument("--approved", action="store_true")
    parser.add_argument("--crash-at", choices=["none", "before", "after"], default="none")
    options = parser.parse_args()
    if options.worker:
        run_worker(options.worker, options.mode, options.approved, options.crash_at)
    else:
        run_demo()


if __name__ == "__main__":
    main()
