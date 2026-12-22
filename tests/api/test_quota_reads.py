"""Budgets cover SQL round trips, independent of host speed or authentication."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from resume_tailor_harness.tenancy.quotas import (
    assign_new_member,
    create_operation_preview,
    update_member_quota,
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
def test_tier_reads_do_not_count_spend_from_an_elapsed_period(
    console, mu_client, suffix
):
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


def test_tier_totals_only_include_current_members_and_their_active_period(
    console, mu_client
):
    now = datetime.now(UTC)
    with Session(console) as session:
        session.get_one(User, "member00").role = "admin"
        session.delete(session.get_one(User, "member01"))
        for index in range(3):
            account = session.get_one(QuotaAccount, f"member{index:02}")
            session.get_one(QuotaPeriod, account.active_period_id).spent_micros = 12
        # An unlinked historical period is not the member's current spend.
        session.add(
            QuotaPeriod(
                id="superseded",
                user_id="member02",
                tier_id="FREE",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=6),
                spent_micros=99,
            )
        )
        session.commit()

    free = mu_client.get("/api/admin/quota-tiers/FREE").json()
    members = mu_client.get("/api/admin/quota-accounts?tier=FREE").json()
    assert free["memberCount"] == members["pagination"]["totalItems"] == 10
    assert free["spendMicros"] == 12  # Disabled members still own their allowance.


def test_tier_counts_match_pending_expiry_and_first_read_without_granting(
    console, mu_client
):
    now = datetime.now(UTC)
    with Session(console) as session:
        session.add(User(id="new", username="new", password_hash="unused"))
        account = session.get_one(QuotaAccount, "member00")
        account.tier_id = "SUBSCRIBER"
        period = session.get_one(QuotaPeriod, account.active_period_id)
        period.tier_id = account.tier_id
        period.spent_micros = 90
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

    with _record_sql(console) as sql:
        tiers = mu_client.get("/api/admin/quota-tiers").json()["data"]
    assert "BEGIN IMMEDIATE" not in sql
    assert {row["id"]: (row["memberCount"], row["spendMicros"]) for row in tiers} == {
        "FREE": (13, 0),
        "SUBSCRIBER": (0, 0),
    }
    assert (
        mu_client.get("/api/admin/quota-accounts?tier=FREE").json()["pagination"][
            "totalItems"
        ]
        == 13
    )
    assert tiers == mu_client.get("/api/admin/quota-tiers").json()["data"]


@pytest.mark.parametrize("change", ["promote", "delete"])
def test_frozen_operation_rejects_departed_members_atomically(
    console, mu_client, change
):
    preview = mu_client.post(
        "/api/admin/quota-operation-previews",
        json={
            "targetType": "ALL_MEMBERS",
            "actionType": "GRANT_CREDIT",
            "amountMicros": 50,
        },
    ).json()
    assert preview["affectedCount"] == 12
    with Session(console) as session:
        user = session.get_one(User, "member11")
        if change == "promote":
            user.role = "admin"
        else:
            session.delete(user)
        session.commit()

    response = mu_client.post(
        "/api/admin/quota-operations",
        json={
            "previewId": preview["id"],
            "reason": "Recovery",
            "idempotencyKey": "recovery-once",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "QUOTA_PREVIEW_STALE"
    assert mu_client.get("/api/admin/quota-operations").json()["data"] == []
    with Session(console) as session:
        assert set(session.scalars(select(QuotaAccount.credit_balance_micros))) == {0}


def test_combined_tier_and_override_grants_the_final_allowance(console, mu_client):
    url = "/api/admin/quota-accounts/member00"
    changed = mu_client.patch(
        url,
        json={
            "tierId": "SUBSCRIBER",
            "allowanceOverrideMicros": 125_000,
            "reason": "Team plan",
        },
    )
    assert changed.status_code == 200
    assert changed.json()["allowanceMicros"] == 125_000
    with Session(console) as session:
        account = session.get_one(QuotaAccount, "member00")
        entries = session.scalars(
            select(QuotaLedgerEntry).where(
                QuotaLedgerEntry.period_id == account.active_period_id
            )
        ).all()
        assert {entry.kind for entry in entries} == {
            "ALLOWANCE_GRANT",
            "TIER_CHANGE",
            "OVERRIDE_CHANGE",
        }
        grant = next(entry for entry in entries if entry.kind == "ALLOWANCE_GRANT")
        assert grant.amount_micros == grant.recurring_micros == 125_000

    cleared = mu_client.patch(
        url,
        json={
            "tierId": "FREE",
            "allowanceOverrideMicros": None,
            "reason": "End of plan",
        },
    )
    assert cleared.json()["overrideMicros"] is None
    assert cleared.json()["allowanceMicros"] == 1_000_000


def test_member_edit_rolls_back_grant_and_tier_if_the_last_audit_insert_fails(console):
    with Session(console) as session:
        original_period = session.get_one(QuotaAccount, "member00").active_period_id
        session.execute(
            text("""
            CREATE TRIGGER abort_override BEFORE INSERT ON quota_ledger_entries
            WHEN NEW.kind = 'OVERRIDE_CHANGE'
            BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END
        """)
        )
        session.commit()
    with pytest.raises(IntegrityError, match="audit unavailable"):
        update_member_quota(
            console,
            "member00",
            tier_id="SUBSCRIBER",
            allowance_override_micros=0,
            actor_user_id="owner",
            reason="Combined edit",
        )
    with Session(console) as session:
        account = session.get_one(QuotaAccount, "member00")
        assert account.active_period_id == original_period
        assert account.tier_id == "FREE" and account.quota_override_micros is None
        assert session.get_one(QuotaPeriod, original_period).closed_at is None
        assert session.scalars(
            select(QuotaLedgerEntry.kind).where(QuotaLedgerEntry.user_id == "member00")
        ).all() == ["ALLOWANCE_GRANT"]


def test_tier_allowance_edit_targets_only_current_unoverridden_member_periods(
    console, mu_client
):
    with Session(console) as session:
        session.get_one(User, "member00").role = "admin"
        session.delete(session.get_one(User, "member01"))
        expired = session.get_one(QuotaAccount, "member02").active_period_id
        session.get_one(QuotaPeriod, expired).ends_at = datetime.now(UTC) - timedelta(
            seconds=5
        )
        session.get_one(QuotaAccount, "member03").quota_override_micros = 1_000_000
        session.commit()

    with _record_sql(console) as statements:
        response = mu_client.patch(
            "/api/admin/quota-tiers/FREE",
            json={"allowanceMicros": 2_000_000, "reason": "More allowance"},
        )
    assert response.status_code == 200, response.text
    with Session(console) as session:
        assert session.get_one(QuotaPeriod, expired).allowance_micros == 1_000_000
        targets = session.scalars(
            select(QuotaLedgerEntry.user_id).where(
                QuotaLedgerEntry.kind == "TIER_ALLOWANCE_CHANGE"
            )
        ).all()
        assert set(targets) == {f"member{index:02}" for index in range(4, 12)}
    assert "BEGIN IMMEDIATE" in statements


@pytest.mark.usefixtures("console")
def test_reset_preview_drops_stale_credit_amount_and_requires_an_audit_reason(mu_client):
    preview = mu_client.post(
        "/api/admin/quota-operation-previews",
        json={
            "targetType": "USER",
            "targetValue": "member00",
            "actionType": "RESET_CURRENT_PERIOD",
            "amountMicros": 25_000,
        },
    ).json()
    assert preview["amountMicros"] is None
    assert preview["totalEffectMicros"] == 0
    body = {"previewId": preview["id"], "reason": "  ", "idempotencyKey": "reset-one"}
    assert mu_client.post("/api/admin/quota-operations", json=body).status_code == 422
    body["reason"] = "Account recovery"
    saved = mu_client.post("/api/admin/quota-operations", json=body)
    assert saved.status_code == 201
    assert saved.json()["amountMicros"] is None
    body["reason"] = "An unrelated reason"
    conflict = mu_client.post("/api/admin/quota-operations", json=body)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.usefixtures("console")
@pytest.mark.parametrize("field", ["name", "cycleUnit", "cycleCount"])
def test_tier_patch_rejects_null_for_required_columns(mu_client, field):
    url = "/api/admin/quota-tiers/FREE"
    response = mu_client.patch(url, json={field: None, "reason": "Edit plan"})
    assert response.status_code == 422
    assert mu_client.get(url).json()["name"] == "Free"
