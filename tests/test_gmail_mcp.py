"""Synthetic Google-shaped MCP exchanges through the real stateless SDK transport."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import httpx2
import pytest
from sqlmodel import Session, select

from resume_tailor_harness.config import Settings
from resume_tailor_harness.db import init_db, make_engine
from resume_tailor_harness.gmail.access_policy import AccessPurpose, open_rules_service
from resume_tailor_harness.gmail.auth import GMAIL_SCOPES, SCOPE_READONLY
from resume_tailor_harness.gmail.errors import (
    GmailApiError,
    GmailNotConnected,
    GmailScopeMissing,
)
from resume_tailor_harness.gmail.mcp_budget import BudgetExhausted, ProjectBudget
from resume_tailor_harness.gmail.mcp_scan import McpMailbox
from resume_tailor_harness.gmail.mcp_session import open_session
from resume_tailor_harness.gmail.mcp_transport import (
    ENDPOINT,
    ApprovalRequired,
    GmailMcp,
    WriteUncertain,
)
from resume_tailor_harness.gmail.retention import disconnect_data, expire_data
from resume_tailor_harness.gmail.tables import GmailReceipt, GmailSyncState
from resume_tailor_harness.services.gmail_sync import run_gmail_sync
from resume_tailor_harness.tracking.tables import Application, Job, Notification, utcnow
from tests.test_services_gmail_sync import _reporter

PARAMETERS = {
    "search_threads": ["query", "pageSize", "pageToken", "view"],
    "get_thread": ["threadId", "messageFormat"],
    "get_message": ["messageId", "messageFormat"],
    "create_draft": ["body", "subject", "replyToMessageId", "to"],
    "get_draft": ["draftId", "messageFormat"],
    "update_draft": ["body", "subject", "draftId", "to"],
}


def complete(value):
    return {
        "content": [{"type": "text", "text": json.dumps(value)}],
        "isError": False,
        "resultType": "complete",
    }


@contextmanager
def remote(
    tmp_path, handle, purpose=AccessPurpose.SYNC, *, scopes=None, directory=None
):
    calls = []

    def send(request):
        assert str(request.url) == ENDPOINT
        rpc = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer synthetic"
        if rpc["method"] == "tools/list":
            tools = PARAMETERS if directory is None else directory
            result = {
                "cacheScope": "private",
                "ttlMs": 0,
                "resultType": "complete",
                "tools": [
                    {
                        "name": k,
                        "inputSchema": {
                            "type": "object",
                            "properties": {f: {} for f in v},
                        },
                    }
                    for k, v in tools.items()
                ],
            }
        else:
            assert rpc["method"] == "tools/call"
            params = rpc["params"]
            calls.append(params)
            result = handle(params)
            if isinstance(result, httpx2.Response):
                return result
            if "error" in result:
                return httpx2.Response(
                    200, json={"jsonrpc": "2.0", "id": rpc["id"], **result}
                )
        return httpx2.Response(
            200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": result}
        )

    budget = ProjectBudget(tmp_path / "usage.sqlite", "123", 4500, 4)
    creds = SimpleNamespace(
        account="synthetic-connection", token="synthetic", scopes=scopes or GMAIL_SCOPES
    )
    with open_session(
        ENDPOINT, creds.token, budget, False, httpx2.MockTransport(send)
    ) as wire:
        yield GmailMcp(creds, budget, wire, purpose), calls


@pytest.mark.parametrize(
    ("reply", "error", "attempts"),
    [
        (httpx2.Response(401), GmailNotConnected, 1),
        (httpx2.Response(403), GmailScopeMissing, 1),
        (httpx2.Response(429, headers={"Retry-After": "0"}), GmailApiError, 3),
        (httpx2.Response(503), GmailApiError, 3),
        ({"error": {"code": -32602, "message": "invalid"}}, GmailApiError, 1),
        (
            {
                "resultType": "complete",
                "content": [{"type": "text", "text": "denied"}],
                "isError": True,
            },
            GmailApiError,
            1,
        ),
    ],
)
def test_google_failures(tmp_path, monkeypatch, reply, error, attempts):
    monkeypatch.setattr(
        "resume_tailor_harness.gmail.mcp_transport.time.sleep", lambda _: None
    )
    with remote(tmp_path, lambda _: reply) as (transport, calls):
        with pytest.raises(error):
            transport.call("search_threads", {"query": "application"})
        assert len(calls) == attempts
        assert transport.budget.used() == attempts * 10 + 1


def test_tool_directory_and_access_purpose_fail_closed(tmp_path):
    with remote(
        tmp_path, lambda _: pytest.fail("unexpected tool call"), directory={}
    ) as (transport, calls):
        for name in ["get_thread", "create_draft", "send_message"]:
            with pytest.raises(GmailApiError):
                transport.call(name, {})
        assert not calls
    with pytest.raises(GmailApiError):
        open_rules_service(AccessPurpose.DRAFT_CONTEXT)


def test_manual_sync_resumes_google_thread_read_after_explicit_choice(tmp_path):
    challenge = {
        "resultType": "input_required",
        "requestState": "thread-state",
        "inputRequests": {"approval_choice": {
            "method": "elicitation/create",
            "params": {
                "mode": "form",
                "message": "Read synthetic thread?",
                "requestedSchema": {"type": "object", "properties": {
                    "approval_choice": {
                        "type": "string",
                        "title": "Open this thread?",
                        "enum": ["ALLOW_ONCE", "ALLOW_TOOL_ALWAYS", "DENY_ONCE"],
                        "enumNames": ["Allow once", "Always allow this tool", "Don't allow"],
                    },
                }},
            },
        }},
    }

    def handle(params):
        if "inputResponses" in params:
            return complete({"id": "thread", "messages": []})
        return challenge

    with remote(tmp_path, handle) as (transport, calls):
        with pytest.raises(GmailApiError, match="Start Sync Gmail"):
            transport.thread("thread")
        assert len(calls) == 1 and "inputResponses" not in calls[0]

        def choose(prompt):
            assert len(calls) == 2
            assert prompt.tool == "get_thread"
            assert ("ALLOW_TOOL_ALWAYS", "Always allow this tool") in prompt.choices
            # Waiting for a person leaves the shared Google project slot free.
            assert transport.budget.used() == 3
            return "ALLOW_TOOL_ALWAYS"

        transport.approve_read = choose
        assert transport.thread("thread") == []
        initial, resumed = calls[-2:]
        assert initial["name"] == resumed["name"] == "get_thread"
        assert initial["arguments"] == resumed["arguments"]
        assert resumed["requestState"] == "thread-state"
        assert resumed["inputResponses"]["approval_choice"]["content"] == {
            "approval_choice": "ALLOW_TOOL_ALWAYS"
        }

    with remote(tmp_path, handle, AccessPurpose.SCHEDULED_SYNC) as (transport, calls):
        transport.approve_read = lambda _: pytest.fail("Scheduled reads cannot ask for consent")
        with pytest.raises(GmailApiError, match="Start Sync Gmail"):
            transport.thread("thread")
        assert len(calls) == 1 and "inputResponses" not in calls[0]


def test_write_permissions_challenge_and_uncertain_write(tmp_path):
    challenge = {
        "resultType": "input_required",
        "requestState": "synthetic-state",
        "inputRequests": {
            "approval_choice": {
                "method": "elicitation/create",
                "params": {
                    "mode": "form",
                    "message": "Save synthetic draft?",
                    "requestedSchema": {
                        "type": "object",
                        "properties": {
                            "approval_choice": {
                                "type": "string",
                                "title": "Confirm",
                                "enum": ["ALLOW_ONCE", "DENY_ONCE"],
                            }
                        },
                    },
                },
            }
        },
    }
    with remote(
        tmp_path, lambda _: challenge, AccessPurpose.SAVE_DRAFT, scopes=[SCOPE_READONLY]
    ) as (transport, calls):
        with pytest.raises(GmailScopeMissing):
            transport.call("create_draft", {"body": "synthetic"})
        assert not calls
    with remote(
        tmp_path,
        lambda p: complete({"id": "draft"}) if "inputResponses" in p else challenge,
        AccessPurpose.SAVE_DRAFT,
    ) as (transport, calls):
        with pytest.raises(ApprovalRequired) as pending:
            transport.call("create_draft", {"body": "synthetic"})
        assert len(calls) == 1
        assert (
            transport.call(
                "create_draft",
                {"body": "synthetic"},
                approval=("create_draft", pending.value.state),
            )["id"]
            == "draft"
        )
        assert calls[-1]["inputResponses"]["approval_choice"]["content"] == {
            "approval_choice": "ALLOW_ONCE"
        }
    with remote(tmp_path, lambda _: httpx2.Response(503), AccessPurpose.SAVE_DRAFT) as (
        transport,
        calls,
    ):
        with pytest.raises(WriteUncertain):
            transport.call("create_draft", {"body": "synthetic"})
        assert len(calls) == 1


def test_quota_reservation_is_atomic_across_clients(tmp_path):
    def reserve(_):
        budget = ProjectBudget(tmp_path / "usage", "project", 20, 1)
        try:
            budget.reserve("search_threads", True)
        except BudgetExhausted:
            return 0
        return 1

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(reserve, range(12))) == 2
    budget = ProjectBudget(tmp_path / "usage", "project", 20, 1)
    budget.reserve("get_draft", False)
    assert budget.used() == 21


def test_mcp_pages_resume_mid_thread_and_deduplicate(tmp_path, monkeypatch):
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        session.add(Job(id=1, source="manual", company="Acme", title="Engineer"))
        session.add(Application(job_id=1, status="submitted"))
        session.commit()
    settings = Settings(gmail_sync_max_pages=1)
    monkeypatch.setattr(
        "resume_tailor_harness.services.gmail_sync.get_settings", lambda: settings
    )
    fail = True

    def handle(p):
        args = p["arguments"]
        if p["name"] == "search_threads":
            assert args["pageSize"] <= 50 and "application" in args["query"]
            return complete(
                {
                    "threads": [{"id": "t"}],
                    **({} if "pageToken" in args else {"nextPageToken": "next"}),
                }
            )
        if p["name"] == "get_thread":
            return complete(
                {
                    "id": "t",
                    "messages": [
                        {
                            "id": mid,
                            "internalDate": str(
                                int((utcnow() - timedelta(hours=1)).timestamp() * 1000)
                            ),
                            "sender": "hr@acme.example",
                            "subject": "Acme application",
                            "snippet": "Update",
                            "labelIds": ["INBOX"],
                        }
                        for mid in ("a", "b")
                    ],
                }
            )
        if args["messageId"] == "b" and fail:
            return {"error": {"code": -32603, "message": "synthetic interruption"}}
        return complete(
            {
                "id": args["messageId"],
                "threadId": "t",
                "plaintextBody": "Please schedule an interview.",
            }
        )

    with remote(tmp_path, handle) as (transport, calls):
        mailbox = McpMailbox(transport)

        def sync():
            return run_gmail_sync(
                engine, _reporter(tmp_path), service=mailbox, llm=None
            )

        with pytest.raises(GmailApiError):
            sync()
        with Session(engine) as session:
            assert len(session.exec(select(GmailReceipt)).all()) == 1
            state = session.get(GmailSyncState, transport.account)
            assert (
                state
                and state.cursors["pending"] == ["t"]
                and "watermark" not in state.cursors
            )
        fail = False
        assert sync()["has_more"]
        assert not sync()["has_more"]
        assert sync()["has_more"]  # another overlapped, two-page window
        assert not sync()["has_more"]
        assert (
            sum(
                p["name"] == "get_message" and p["arguments"]["messageId"] == "a"
                for p in calls
            )
            == 1
        )
    with Session(engine) as session:
        receipts = session.exec(select(GmailReceipt)).all()
        assert len(receipts) == 2 and all(
            not r.email_json["sender_verified"] for r in receipts
        )
        assert session.exec(select(Notification)).all()
        assert session.exec(select(Application)).one().status == "submitted"


def test_ttl_and_revocation_leave_user_history_and_other_mailboxes(tmp_path):
    engine = make_engine("sqlite://")
    init_db(engine)
    now = utcnow()
    with Session(engine) as session:
        session.add(Job(id=1, source="manual", title="User record", company="Acme"))
        for account, mid, age in [
            ("mcp-a", "old", 31),
            ("mcp-a", "body", 8),
            ("mailbox-graph", "other", 40),
        ]:
            session.add(
                GmailReceipt(
                    account=account,
                    message_id=mid,
                    fetched_at=now - timedelta(days=age),
                    email_json={"body": "synthetic", "snippet": "synthetic"},
                )
            )
        session.add(GmailSyncState(account="mcp-a", cursors={"watermark": 1}))
        session.commit()
        expire_data(session, now)
        assert session.get(GmailReceipt, ("mcp-a", "old")) is None
        recent = session.get(GmailReceipt, ("mcp-a", "body"))
        assert (
            recent
            and not recent.email_json["body"]
            and not recent.email_json["snippet"]
        )
        disconnect_data(session)
        assert session.get(GmailSyncState, "mcp-a") is None
        assert session.exec(select(GmailReceipt)).one().account == "mailbox-graph"
        assert session.get(Job, 1)


def test_minimal_message_matches_rest_business_input():
    from resume_tailor_harness.gmail.classify import classify_email
    from resume_tailor_harness.gmail.client import email_from_payload
    from resume_tailor_harness.gmail.mcp_transport import normalize

    subject = "Your Acme interview invitation"
    sender = "Recruiter <careers@acme.example>"
    common = {"snippet": "Please schedule an interview.", "labelIds": ["INBOX"]}
    rest = email_from_payload(
        "m",
        {
            **common,
            "threadId": "t",
            "internalDate": "1000",
            "payload": {
                "headers": [
                    {"name": "From", "value": sender},
                    {"name": "Subject", "value": subject},
                ]
            },
        },
        recruiting=True,
    )
    mcp = normalize(
        {
            **common,
            "id": "m",
            "date": "1970-01-01T00:00:01Z",
            "sender": sender,
            "subject": subject,
        },
        "t",
    )
    assert mcp == rest and not mcp.sender_verified
    assert classify_email(mcp) == classify_email(rest)


def test_uncertain_update_reconciliation_and_attachment_guard(tmp_path):
    from base64 import urlsafe_b64encode
    from email.message import EmailMessage as MimeMessage

    from resume_tailor_harness.gmail.mcp_drafts import save
    from resume_tailor_harness.tracking.tables import EmailDraft

    message = MimeMessage()
    message["Subject"] = "Synthetic interview"
    message["To"] = "team@employer.example"
    message.set_content("Original")

    def handle(p):
        if p["name"] == "get_draft":
            return complete(
                {"id": "draft", "raw": urlsafe_b64encode(message.as_bytes()).decode()}
            )
        assert p["name"] == "update_draft"
        return complete({"id": "draft"})

    engine = make_engine("sqlite://")
    init_db(engine)
    with (
        remote(tmp_path, handle, AccessPurpose.SAVE_DRAFT) as (transport, calls),
        Session(engine) as session,
    ):
        session.add(Job(id=1, source="manual", title="Engineer", company="Acme"))
        session.commit()
        draft = EmailDraft(
            job_id=1,
            draft_type="follow_up",
            to_addr=str(message["To"]),
            subject=str(message["Subject"]),
            body="New",
            gmail_draft_id="draft",
            gmail_source_account=transport.account,
        )
        assert save(session, draft, transport).state == "saved"
        draft.state = "saving"
        with pytest.raises(WriteUncertain):
            save(session, draft, transport)
        message.set_content("New")
        assert save(session, draft, transport).state == "saved"
        message.add_attachment(
            b"synthetic",
            maintype="application",
            subtype="octet-stream",
            filename="sample.txt",
        )
        draft.body = "Changed"
        with pytest.raises(GmailApiError, match="attachments"):
            save(session, draft, transport)
        assert sum(p["name"] == "update_draft" for p in calls) == 1


def test_dry_run_legacy_snapshot_is_read_only(tmp_path):
    from hashlib import sha256

    from scripts.preview_gmail_retention import preview

    database = tmp_path / "snapshot.sqlite"
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    init_db(engine)
    with Session(engine) as session:
        session.add(Job(id=1, source="manual", title="Engineer", company="Acme"))
        session.add(GmailReceipt(account="legacy", message_id="synthetic"))
        session.add(GmailReceipt(account="mailbox-graph", message_id="keep"))
        session.commit()
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE gmail_receipts DROP COLUMN fetched_at")
        for name in ("gmail_source_account", "gmail_reply_to", "gmail_saved_hash"):
            connection.exec_driver_sql(f"ALTER TABLE email_drafts DROP COLUMN {name}")
    engine.dispose()
    digest = sha256(database.read_bytes()).digest()
    report = preview(database)
    assert (
        report["before"]["gmail_receipts"] == 2
        and report["after"]["gmail_receipts"] == 1
    )
    assert report["after"]["applications"] == report["before"]["applications"]
    assert sha256(database.read_bytes()).digest() == digest


def test_sdk_debug_and_timeout_do_not_disclose_payload(tmp_path, monkeypatch, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(
        "resume_tailor_harness.gmail.mcp_transport.time.sleep", lambda _: None
    )

    def timeout(_):
        raise httpx2.ReadTimeout("SYNTHETIC_PRIVATE_BODY")

    with remote(tmp_path, timeout, AccessPurpose.SAVE_DRAFT) as (transport, calls):
        with pytest.raises(WriteUncertain):
            transport.call("create_draft", {"body": "SYNTHETIC_PRIVATE_BODY"})
        assert len(calls) == 1
    assert "SYNTHETIC_PRIVATE_BODY" not in caplog.text


def test_empty_page_expired_cursor_late_mail_and_cancellation(tmp_path):
    import time
    from unittest.mock import Mock

    now = int(time.time())
    engine = make_engine("sqlite://")
    init_db(engine)

    def handle(p):
        args = p["arguments"]
        if p["name"] == "search_threads":
            token = args.get("pageToken")
            if token == "expired":
                return httpx2.Response(400)
            if not token:
                return complete({"nextPageToken": "second"})
            assert token == "second"
            return complete({"threads": [{"id": "old-thread"}]})
        return complete(
            {
                "id": "old-thread",
                "messages": [
                    {
                        "id": "late",
                        "internalDate": str((now - 7200) * 1000),
                        "labelIds": ["INBOX"],
                        "sender": "jobs@acme.example",
                        "subject": "Acme application",
                    }
                ],
            }
        )

    with remote(tmp_path, handle) as (transport, calls), Session(engine) as session:
        session.add(
            GmailSyncState(
                account=transport.account,
                cursors={"until": now, "watermark": now - 3600, "page": "expired"},
            )
        )
        session.commit()
        reporter = Mock()
        reporter.checkpoint.side_effect = InterruptedError("synthetic cancellation")
        with pytest.raises(InterruptedError):
            run_gmail_sync(engine, reporter, service=McpMailbox(transport), llm=None)
        assert not calls
        run_gmail_sync(
            engine, _reporter(tmp_path), service=McpMailbox(transport), llm=None
        )
        session.expire_all()
        assert session.get(GmailReceipt, (transport.account, "late")) is not None
        state = session.get(GmailSyncState, transport.account)
        assert (
            state and state.cursors["watermark"] == now and "page" not in state.cursors
        )


def test_export_omits_grants_and_revocable_mail_without_changing_workspace(tmp_path):
    import sqlite3
    import tarfile
    from contextlib import closing

    from resume_tailor_harness.services.backup import export_data_root

    root = tmp_path / "synthetic"
    root.mkdir()
    url = f"sqlite:///{(root / 'app.db').as_posix()}"
    engine = make_engine(url)
    init_db(engine)
    with Session(engine) as session:
        session.add(Job(id=1, source="manual", title="Engineer", company="Acme"))
        session.add(
            GmailReceipt(
                account="mcp-test",
                message_id="synthetic",
                email_json={"body": "PRIVATE_SENTINEL"},
            )
        )
        session.commit()
    for filename in ("gmail_token.json", "gmail_mcp_token.json"):
        (root / filename).write_text("synthetic")
    archive = export_data_root(root, url, tmp_path / "export")
    with tarfile.open(archive) as tar:
        assert all("token.json" not in name for name in tar.getnames())
        data = tar.extractfile("app.db")
        assert data
        raw = data.read()
        assert b"PRIVATE_SENTINEL" not in raw
        local = tmp_path / "copy.db"
        local.write_bytes(raw)
    with closing(sqlite3.connect(local)) as copy:
        assert copy.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
        assert copy.execute("SELECT COUNT(*) FROM gmail_receipts").fetchone()[0] == 0
    with Session(engine) as session:
        assert session.get(GmailReceipt, ("mcp-test", "synthetic"))


def test_grants_and_revocation_are_isolated_between_tenants(tmp_path, monkeypatch):
    from resume_tailor_harness.gmail import agent_auth
    from resume_tailor_harness.tenancy.context import use_context
    from tests.tenancy.test_workspace import _context

    contexts = [_context(tmp_path / name) for name in ("first", "second")]
    engines = [make_engine("sqlite://"), make_engine("sqlite://")]
    for context, engine in zip(contexts, engines, strict=True):
        init_db(engine)
        with use_context(context):
            agent_auth.install('{"client_id":"synthetic"}', context.paths.root, engine)
            with Session(engine) as session:
                session.add(GmailReceipt(account="mcp-synthetic", message_id="local"))
                session.commit()
    paths = [c.paths.root / agent_auth.FILENAME for c in contexts]
    assert (
        json.loads(paths[0].read_text())["account"]
        != json.loads(paths[1].read_text())["account"]
    )
    monkeypatch.setattr(agent_auth.auth, "_load_credentials", lambda *a, **kw: None)
    with use_context(contexts[0]):
        assert agent_auth.credentials(None, engines[0], Settings()) is None
    assert not paths[0].exists() and paths[1].is_file()
    with Session(engines[0]) as first, Session(engines[1]) as second:
        assert not first.exec(select(GmailReceipt)).all()
        assert len(second.exec(select(GmailReceipt)).all()) == 1


def test_project_meter_separates_successes_and_attempts(tmp_path):
    import sqlite3
    from contextlib import closing

    with remote(tmp_path, lambda _: complete({})) as (transport, _):
        transport.call("search_threads", {"query": "synthetic"})
        budget = transport.budget
        with closing(sqlite3.connect(budget.database)) as db:
            assert db.execute(
                "SELECT calls, successes, successful_units FROM gmail_tools WHERE tool='search_threads'"
            ).fetchone() == (1, 1, 10)
        assert ProjectBudget(budget.database, "other-project", 4500, 4).used() == 0
        for _ in range(448):
            budget.reserve("search_threads", True)
        with pytest.raises(BudgetExhausted):
            budget.reserve("search_threads", True)
        for _ in range(50):
            budget.reserve("search_threads", False)
        with pytest.raises(BudgetExhausted):
            budget.reserve("search_threads", False)
