"""Offline read benchmarks. Run with uv run --frozen python scripts/bench_workspace_reads.py.

Use the same script on both checkouts. Each workload gets one instrumented
warm-up, seven timings without tracing and (for histories) three separate
Python heap probes. Only temporary files and synthetic data are used.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc
from types import SimpleNamespace

from fastapi import Request
from sqlalchemy import Engine, event
from sqlmodel import Session

from resume_tailor_harness.api.routers.admin_quotas import list_accounts, list_tiers
from resume_tailor_harness.api.routers.career_lab import list_career_lab_sessions
from resume_tailor_harness.api.routers.notifications import list_notifications
from resume_tailor_harness.db import init_db, make_engine
from resume_tailor_harness.services.dashboard import summarize_dashboard
from resume_tailor_harness.services.mock_interview import sessions_view
from resume_tailor_harness.tenancy.quotas import (
    assign_new_member,
    create_operation_preview,
)
from resume_tailor_harness.tenancy.system_db import (
    QuotaTier,
    UsageEvent,
    User,
    init_system_db,
    make_system_engine,
)
from resume_tailor_harness.tracking.tables import (
    Application,
    Job,
    Notification,
    ResumeVersion,
)


def measure(name: str, engine: Engine, run: Callable, *, memory: bool = False):
    sql: list[str] = []

    def capture(conn, cursor, statement, *args):
        sql.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        expected = run()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    samples = []
    for _ in range(7):
        start = perf_counter()
        result = run()
        samples.append((perf_counter() - start) * 1000)
        assert result == expected
    report = {
        "scenario": name,
        "statements": len(sql),
        "begin_immediate": sql.count("BEGIN IMMEDIATE"),
        "median_ms": round(median(samples), 2),
        "range_ms": [round(min(samples), 2), round(max(samples), 2)],
    }
    if memory:
        peaks = []
        for _ in range(3):
            tracemalloc.start()
            try:
                run()
                peaks.append(tracemalloc.get_traced_memory()[1] / 1024**2)
            finally:
                tracemalloc.stop()
        report["peak_mib"] = round(median(peaks), 2)
    print(json.dumps(report), flush=True)
    return expected


def allowances(engine: Engine, request: Request) -> None:
    with Session(engine) as session:
        for i in range(250):
            name = f"member{i:04d}"
            session.add(User(id=name, username=name, password_hash="unused"))
            assign_new_member(session, name)
            for j in range(10):
                session.add(
                    UsageEvent(
                        user_id=name,
                        total_tokens=100,
                        cost_micros=10,
                        quota_cost_micros=0 if j % 2 else 10,
                        own_key=bool(j % 2),
                    )
                )
        for i in range(48):
            session.add(
                QuotaTier(id=f"T{i}", name=f"Custom {i:02d}", cycle_unit="MONTH")
            )
        session.commit()

    def preview():
        return create_operation_preview(
            engine,
            actor_user_id="owner",
            target_type="TIER",
            target_value="FREE",
            action_type="RESET_CURRENT_PERIOD",
            amount_micros=None,
        ).target_user_ids

    targets = measure("preview", engine, preview)
    assert len(json.loads(targets)) == 250
    accounts = measure(
        "accounts", engine, lambda: list_accounts(request, page=2, page_size=25)
    )
    assert accounts.pagination.total_items == 250 and len(accounts.data) == 25
    assert accounts.data[0].username == "member0025"
    assert all(
        (r.shared_cost_micros, r.byok_cost_micros, r.total_tokens) == (50, 50, 1000)
        for r in accounts.data
    )
    tiers = measure("tiers", engine, lambda: list_tiers(request, page=1, page_size=50))
    assert len(tiers.data) == 50 and tiers.data[0].member_count == 250


def workspace(engine: Engine) -> None:
    with Session(engine) as session:
        for i in range(1, 2001):
            session.add(
                Job(
                    id=i,
                    source="manual",
                    status="rendered" if i <= 1000 else "raw",
                    company=f"Acme {i}",
                    title="Engineer",
                    jd_text="x" * 16000 if i <= 50 else "",
                )
            )
            if i <= 50:
                session.add(
                    Notification(
                        application_id=i,
                        kind="interview",
                        proposed_status="interview",
                        evidence="Interview proposed",
                        message_id=f"mailbox:account:{i}",
                    )
                )
            if i > 1000:
                continue
            session.add(
                Application(
                    id=i,
                    job_id=i,
                    status="submitted" if i <= 900 else "ready",
                    resume_version_id=4 * (i - 1) + 1,
                )
            )
            for r in range(1, 5):
                session.add(
                    ResumeVersion(
                        id=4 * (i - 1) + r,
                        job_id=i,
                        round=r,
                        review_score=80 + r,
                        fact_check_passed=True,
                        critique_json=[
                            {
                                "reviewer": "fact-check",
                                "passed": True,
                                "feedback": "x" * 2048,
                            }
                        ],
                    )
                )
        session.commit()

    def read(fn):
        with Session(engine) as session:
            return fn(session)

    summary = measure("dashboard", engine, lambda: read(summarize_dashboard))
    assert summary.applied == 900 and summary.queues["render"] == 100
    pending = measure("proposals", engine, lambda: read(list_notifications))
    assert len(pending) == 50 and all(row.company for row in pending)


def histories(root: Path, engine: Engine, request: Request) -> None:
    for kind in ("career-lab", "interview"):
        folder = root / kind
        folder.mkdir()
        for i in range(120):
            stamp = (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=i)).isoformat()
            turns = []
            for j in range(40):
                turn: dict[str, object] = {"at": stamp, "text": "x" * 4096}
                if kind == "career-lab":
                    turn.update(turn_id=f"t{j}", role="assistant" if j % 2 else "user")
                    if j % 2:
                        turn["agent_meta"] = dict(
                            agent_family="career_lab",
                            prompt_policy_version="v1",
                            model_id="test",
                        )
                else:
                    turn["role"] = "interviewer" if j % 2 else "candidate"
                turns.append(turn)
            record = dict(
                session_id=f"s{i}",
                started_at=stamp,
                job_id=i + 1,
                status="active" if i >= 115 else "ended",
                turns=turns,
            )
            (folder / f"session-s{i}.json").write_text(
                json.dumps(record), encoding="utf-8"
            )

    def career():
        with Session(engine) as session:
            return list_career_lab_sessions(
                request,
                page=1,
                page_size=20,
                include_archived=False,
                job_id=None,
                session=session,
            )

    page = measure("career-lab", engine, career, memory=True)
    assert page.pagination.total_items == 120 and len(page.active_sessions) == 5
    assert len(page.sessions) == 20 and all(
        row.turn_count == 40 for row in page.sessions
    )
    practice = measure(
        "interview", engine, lambda: sessions_view(root / "interview"), memory=True
    )
    assert len(practice["sessions"]) == 120


def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        system = make_system_engine(root)
        jobs = make_engine(f"sqlite:///{(root / 'workspace.db').as_posix()}")
        try:
            init_system_db(system)
            init_db(jobs)
            state = SimpleNamespace(system_engine=system, data_dir=root)
            request = Request({"type": "http", "app": SimpleNamespace(state=state)})
            allowances(system, request)
            workspace(jobs)
            histories(root, jobs, request)
        finally:
            jobs.dispose()
            system.dispose()


if __name__ == "__main__":
    main()
