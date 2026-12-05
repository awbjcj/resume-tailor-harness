"""Atomic admission to the project's Gmail Standard-tier daily budget (Pacific time)."""

import logging
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from filelock import FileLock, Timeout

from resume_tailor_harness.gmail.errors import GmailApiError

log = logging.getLogger(__name__)
PACIFIC = ZoneInfo("America/Los_Angeles")


class BudgetExhausted(GmailApiError):
    pass


class ProjectBudget:
    def __init__(
        self, database: Path, project: str, background_limit: int, concurrency: int
    ):
        self.database = database
        self.project = project
        self.background_limit = background_limit
        self.concurrency = concurrency

    def _connect(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.database, timeout=10)
        db.execute(
            "CREATE TABLE IF NOT EXISTS gmail_daily "
            "(project TEXT, day TEXT, units INTEGER NOT NULL, PRIMARY KEY(project, day))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS gmail_tools "
            "(project TEXT, day TEXT, tool TEXT, calls INTEGER, successes INTEGER, successful_units INTEGER, "
            "PRIMARY KEY(project, day, tool))"
        )
        return db

    def used(self) -> int:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT units FROM gmail_daily WHERE project=? AND day=?",
                (self.project, datetime.now(PACIFIC).date().isoformat()),
            ).fetchone()
        return row[0] if row else 0

    def reserve(self, tool: str, background: bool):
        # Charge attempts before sending. A timeout does not prove Google didn't
        # receive a request. Never refund an uncertain attempt or a retry.
        cost = 10 if tool == "search_threads" else 1
        limit = (
            self.background_limit
            if background
            else min(5000, self.background_limit + 500)
        )
        day = datetime.now(PACIFIC).date().isoformat()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM gmail_daily WHERE day < ?", (day,))
            db.execute(
                "INSERT OR IGNORE INTO gmail_daily VALUES (?, ?, 0)",
                (self.project, day),
            )
            admitted = db.execute(
                "UPDATE gmail_daily SET units=units+? WHERE project=? AND day=? AND units+? <= ?",
                (cost, self.project, day, cost, limit),
            ).rowcount
            if not admitted:
                raise BudgetExhausted(
                    "Gmail daily budget reached. Resume after midnight Pacific."
                )
            db.execute("DELETE FROM gmail_tools WHERE day < ?", (day,))
            db.execute(
                "INSERT INTO gmail_tools VALUES (?, ?, ?, 1, 0, 0) "
                "ON CONFLICT(project, day, tool) DO UPDATE SET calls=calls+1",
                (self.project, day, tool),
            )
            used = db.execute(
                "SELECT units FROM gmail_daily WHERE project=? AND day=?",
                (self.project, day),
            ).fetchone()[0]
            if used - cost < 3500 <= used:
                log.warning("Gmail MCP project has used 3,500 daily request units")

        return day

    def completed(self, day: str, tool: str):
        # Observability must not turn a confirmed remote write into an ambiguous save.
        try:
            with closing(self._connect()) as db, db:
                db.execute(
                    "UPDATE gmail_tools SET successes=successes+1, successful_units=successful_units+? "
                    "WHERE project=? AND day=? AND tool=?",
                    (10 if tool == "search_threads" else 1, self.project, day, tool),
                )
        except sqlite3.Error:
            log.warning("Could not record a completed Gmail MCP operation")

    @contextmanager
    def slot(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            for index in range(self.concurrency):
                lock = FileLock(
                    f"{self.database}.{self.project}.{index}.lock", timeout=0
                )
                try:
                    lock.acquire()
                except Timeout:
                    continue
                try:
                    yield
                finally:
                    lock.release()
                return
            time.sleep(0.1)
        raise GmailApiError("Gmail is busy. Try again shortly.")
