"""Budgets cover SQL round trips, independent of host speed or authentication."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from resume_tailor_harness.tenancy.quotas import (
    assign_new_member,
    create_operation_preview,
)
from resume_tailor_harness.tenancy.system_db import (
    MemberSubscription,
    QuotaAccount,
    QuotaLedgerEntry,
    QuotaPeriod,
    QuotaTier,
    UsageEvent,
    User,
)


@contextmanager
def _record_sql(engine):
    statements = []

    def capture(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", capture)


@pytest.fixture
def console(mu_app, mu_client):
    assert (
        mu_client.post(
            "/api/auth/login",
            json={"identifier": "owner", "password": "owner-password"},
        ).status_code
        == 200
    )
    engine = mu_app.state.system_engine
    with Session(engine) as session:
        for index in range(12):
            name = f"member{index:02}"
            session.add(
                User(
                    id=name,
                    username=name,
                    password_hash="unused",
                    disabled_at=datetime.now(UTC) if index == 2 else None,
                )
            )
            assign_new_member(session, name)
        session.commit()
    return engine


def test_preview_refreshes_only_due_members_before_freezing_the_tier(console):
    now = datetime.now(UTC)
    with Session(console) as session:
        session.add(User(id="new", username="new", password_hash="unused"))
        account = session.get_one(QuotaAccount, "member02")
        account.tier_id = "SUBSCRIBER"
        account.credit_balance_micros = 42
        account.quota_override_micros = 100
        period = session.get_one(QuotaPeriod, account.active_period_id)
        period.tier_id = account.tier_id
        # The finite term can expire before the recorded period ends.
        session.add(
            MemberSubscription(
                user_id=account.user_id,
                tier_id=account.tier_id,
                status="ACTIVE",
                starts_at=now - timedelta(days=2),
                expires_at=now - timedelta(days=1),
            )
        )
        session.commit()

    def preview():
        return create_operation_preview(
            console,
            actor_user_id="owner",
            target_type="TIER",
            target_value="FREE",
            action_type="RESET_CURRENT_PERIOD",
            amount_micros=None,
            now=now,
        )

    first = preview()
    assert json.loads(first.target_user_ids) == [f"member{i:02}" for i in range(12)] + [
        "new"
    ]
    with _record_sql(console) as sql:
        assert preview().target_user_ids == first.target_user_ids
    with Session(console) as session:
        account = session.get_one(QuotaAccount, "member02")
        assert account.credit_balance_micros == 42
        assert account.quota_override_micros is None
        assert session.get_one(MemberSubscription, "member02").status == "EXPIRED"
        kinds = session.scalars(
            select(QuotaLedgerEntry.kind).where(QuotaLedgerEntry.user_id == "member02")
        ).all()
        assert kinds.count("ALLOWANCE_GRANT") == 2
        assert kinds.count("SUBSCRIPTION_EXPIRED") == 1
    assert "BEGIN IMMEDIATE" not in sql
    assert len(sql) <= 5


def test_account_page_filters_before_slicing_and_reads_usage_once(console, mu_client):
    with Session(console) as session:
        for i in range(5):
            account = session.get_one(QuotaAccount, f"member{i:02}")
            period = session.get_one(QuotaPeriod, account.active_period_id)
            period.allowance_micros = None if i == 0 else 100
            period.spent_micros = 110
            period.overage_micros = 10 if i == 1 else 0
            account.credit_balance_micros = 11 if i in (0, 2) else 0
        session.add_all(
            [
                UsageEvent(
                    user_id="member02",
                    total_tokens=12,
                    quota_cost_micros=7,
                    cost_micros=8,
                ),
                UsageEvent(
                    user_id="member02", total_tokens=5, own_key=True, cost_micros=13
                ),
                UsageEvent(
                    user_id="member02", total_tokens=1, own_key=True, cost_micros=None
                ),
                UsageEvent(user_id="member03", total_tokens=80, quota_cost_micros=90),
            ]
        )
        session.commit()

    url = "/api/admin/quota-accounts"

    def accounts(**params):
        response = mu_client.get(url, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    with _record_sql(console) as sql:
        body = accounts(status="ACTIVE", balance="POSITIVE", page_size=2)
    assert body["pagination"] == {
        "page": 1,
        "pageSize": 2,
        "totalItems": 8,
        "totalPages": 4,
    }
    assert [r["userId"] for r in body["data"]] == ["member02", "member05"]
    row = body["data"][0]
    assert row["disabled"] and row["remainingMicros"] == 11
    assert row["recurringRemainingMicros"] == 0
    assert (row["sharedCostMicros"], row["byokCostMicros"], row["totalTokens"]) == (
        7,
        13,
        18,
    )
    assert row == mu_client.get(f"{url}/member02").json()
    assert body["data"][1]["totalTokens"] == 0
    assert accounts(search=" MEMBER ", disabled=True, tier="FREE")["data"] == [row]
    assert (
        accounts(status="EXHAUSTED", balance="ZERO", page_size=1, page=2)["data"][0][
            "userId"
        ]
        == "member04"
    )
    assert accounts(balance="ZERO")["pagination"]["totalItems"] == 3
    assert accounts(balance="OVERAGE")["data"][0]["status"] == "OVERAGE"
    unlimited = accounts(balance="UNLIMITED")["data"][0]
    assert unlimited["status"] == "UNLIMITED" and unlimited["remainingMicros"] is None
    assert accounts(status="unknown")["data"] == []
    assert accounts(page=3, page_size=10)["pagination"]["totalItems"] == 12
    assert "BEGIN IMMEDIATE" not in sql
    assert sum("usage_events" in stmt for stmt in sql) == 1
    assert sum("quota_accounts" in stmt for stmt in sql) <= 3


@pytest.mark.parametrize("suffix", ["", "/FREE"])
def test_tier_reads_do_not_count_spend_from_an_elapsed_period(console, mu_client, suffix):
    now = datetime.now(UTC)
    with Session(console) as session:
        account = session.get_one(QuotaAccount, "member00")
        period = session.get_one(QuotaPeriod, account.active_period_id)
        period.starts_at = now - timedelta(days=8)
        period.ends_at = now - timedelta(days=1)
        period.spent_micros = 700
        session.commit()
    with _record_sql(console) as sql:
        body = mu_client.get(f"/api/admin/quota-tiers{suffix}").json()
    assert "BEGIN IMMEDIATE" not in sql
    free = body if suffix else body["data"][0]
    assert free["id"] == "FREE" and free["memberCount"] == 12
    assert free["spendMicros"] == 0


def test_tier_page_aggregates_members_and_open_periods_independently(
    console, mu_client
):
    now = datetime.now(UTC)
    with Session(console) as session:
        session.add_all(
            QuotaTier(
                id=f"T{i}",
                name="Twin",
                cycle_unit="WEEK",
                archived_at=now if i == 4 else None,
            )
            for i in range(5)
        )
        account = session.get_one(QuotaAccount, "member01")
        session.get_one(QuotaPeriod, account.active_period_id).spent_micros = 10
        session.add(
            QuotaPeriod(
                id="closed",
                user_id="member01",
                tier_id="FREE",
                spent_micros=99,
                starts_at=now - timedelta(days=7),
                ends_at=now,
                closed_at=now,
            )
        )
        session.commit()
    url = "/api/admin/quota-tiers"
    with _record_sql(console) as sql:
        body = mu_client.get(url).json()
    assert body["pagination"]["totalItems"] == 6
    free, empty = body["data"][:2]
    assert free["id"] == "FREE"
    assert free["memberCount"] == 12 and free["spendMicros"] == 10
    assert empty["memberCount"] == empty["spendMicros"] == 0
    assert free == mu_client.get(f"{url}/FREE").json()
    page = mu_client.get(
        url, params={"include_archived": True, "page_size": 3, "page": 3}
    ).json()
    assert [row["id"] for row in page["data"]] == ["T4"]
    assert sum("quota_accounts" in stmt for stmt in sql) == 1
    assert sum("quota_periods" in stmt for stmt in sql) == 1
