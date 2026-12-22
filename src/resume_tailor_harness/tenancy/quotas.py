from __future__ import annotations

import calendar
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from resume_tailor_harness.mail.account_notifications import (
    add_quota_entry,
    enqueue_account_email,
    money,
)
from resume_tailor_harness.tenancy.system_db import (
    MemberSubscription,
    QuotaAccount,
    QuotaLedgerEntry,
    QuotaOperation,
    QuotaOperationPreview,
    QuotaPeriod,
    QuotaTier,
    UsageEvent,
    User,
)

FREE_ALLOWANCE_MICROS = 1_000_000
SUBSCRIBER_ALLOWANCE_MICROS = 20_000_000
DEFAULT_GLOBAL_MONTHLY_COST_QUOTA_MICROS = 500_000_000


class CostQuotaExceededError(RuntimeError):
    code = "COST_QUOTA_EXCEEDED"


class GlobalCostQuotaExceededError(RuntimeError):
    code = "GLOBAL_COST_QUOTA_EXCEEDED"


class StaleQuotaPreviewError(RuntimeError):
    code = "QUOTA_PREVIEW_STALE"


class InsufficientCreditError(RuntimeError):
    code = "INSUFFICIENT_CREDIT"


class IdempotencyConflictError(RuntimeError):
    code = "IDEMPOTENCY_CONFLICT"


@dataclass(frozen=True)
class QuotaSnapshot:
    user_id: str
    tier_id: str
    tier_name: str
    period_start: datetime
    period_end: datetime
    allowance_micros: int | None
    override_micros: int | None
    spent_micros: int
    credit_balance_micros: int
    credit_spent_micros: int
    overage_micros: int
    remaining_micros: int | None
    is_unlimited: bool
    subscription_status: str | None = None
    subscription_expires_at: datetime | None = None


def seed_quota_tiers(engine: Engine) -> None:
    with Session(engine) as session:
        if session.get(QuotaTier, "FREE") is None:
            session.add(
                QuotaTier(
                    id="FREE",
                    name="Free",
                    cycle_unit="WEEK",
                    cycle_count=1,
                    allowance_micros=FREE_ALLOWANCE_MICROS,
                    is_default=True,
                )
            )
        if session.get(QuotaTier, "SUBSCRIBER") is None:
            session.add(
                QuotaTier(
                    id="SUBSCRIBER",
                    name="Subscriber",
                    cycle_unit="MONTH",
                    cycle_count=1,
                    allowance_micros=SUBSCRIBER_ALLOWANCE_MICROS,
                )
            )
        session.commit()


def refresh_member_quotas(
    engine: Engine, *, user_id: str | None = None, now: datetime | None = None
) -> None:
    """Bring members current before startup, reporting or freezing targets.

    Discover work with a read. Only the existing per-member writer can grant
    periods or expire subscriptions, and it rechecks state under its lock.
    Include broken references so missing periods heal and missing tiers still
    fail loudly. An active term may also need to shorten a future period.
    """
    moment = now or datetime.now(UTC)
    due = (
        select(User.id)
        .outerjoin(QuotaAccount, QuotaAccount.user_id == User.id)
        .outerjoin(QuotaPeriod, QuotaPeriod.id == QuotaAccount.active_period_id)
        .outerjoin(QuotaTier, QuotaTier.id == QuotaAccount.tier_id)
        .outerjoin(MemberSubscription, MemberSubscription.user_id == User.id)
        .where(
            User.role != "admin",
            or_(
                QuotaTier.id.is_(None),
                QuotaPeriod.id.is_(None),
                QuotaPeriod.ends_at <= moment,
                and_(
                    MemberSubscription.status == "ACTIVE",
                    MemberSubscription.expires_at < QuotaPeriod.ends_at,
                ),
            ),
        )
        .order_by(User.id)
    )
    if user_id is not None:
        due = due.where(User.id == user_id)
    with Session(engine) as session:
        user_ids = session.scalars(due).all()
    for member_id in user_ids:
        ensure_quota_account(engine, member_id, now=moment)


def assign_new_member(
    session: Session, user_id: str, *, now: datetime | None = None
) -> None:
    """Create the FREE account and anchored first period in a signup transaction."""

    _ensure_in_session(session, user_id, now or datetime.now(UTC))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _add_months(anchor: datetime, months: int) -> datetime:
    zero_based = anchor.month - 1 + months
    year = anchor.year + zero_based // 12
    month = zero_based % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return anchor.replace(year=year, month=month, day=day)


def _period_end(
    start: datetime, tier: QuotaTier, *, anchor: datetime | None = None
) -> datetime:
    if tier.cycle_unit == "WEEK":
        return start + timedelta(weeks=tier.cycle_count)
    if tier.cycle_unit == "MONTH":
        cycle_anchor = anchor or start
        months = tier.cycle_count
        candidate = _add_months(cycle_anchor, months)
        while candidate <= start:
            months += tier.cycle_count
            candidate = _add_months(cycle_anchor, months)
        return candidate
    raise ValueError(f"unsupported quota cycle {tier.cycle_unit!r}")


def _allowance(account: QuotaAccount, tier: QuotaTier) -> int | None:
    return (
        account.quota_override_micros
        if account.quota_override_micros is not None
        else tier.allowance_micros
    )


def _new_period(
    session: Session,
    account: QuotaAccount,
    tier: QuotaTier,
    start: datetime,
) -> QuotaPeriod:
    period = QuotaPeriod(
        id=uuid.uuid4().hex,
        user_id=account.user_id,
        tier_id=tier.id,
        starts_at=start,
        ends_at=_period_end(start, tier, anchor=_aware(account.anchor_at)),
        allowance_micros=_allowance(account, tier),
    )
    session.add(period)
    session.flush()
    account.active_period_id = period.id
    add_quota_entry(
        session,
        QuotaLedgerEntry(
            user_id=account.user_id,
            period_id=period.id,
            kind="ALLOWANCE_GRANT",
            amount_micros=period.allowance_micros or 0,
            recurring_micros=period.allowance_micros or 0,
            snapshot_json=json.dumps({"unlimited": period.allowance_micros is None}),
        ),
    )
    return period


def _subscription(session: Session, user_id: str) -> MemberSubscription | None:
    # SQLAlchemy does not cache absent rows. Avoid rereading the absent term
    # during settlement and snapshot construction in the same transaction.
    cache = session.info.setdefault("subscription_terms", {})
    if user_id not in cache:
        cache[user_id] = session.get(MemberSubscription, user_id)
    return cache[user_id]


def _ensure_in_session(
    session: Session, user_id: str, now: datetime
) -> tuple[QuotaAccount, QuotaPeriod, QuotaTier]:
    account = session.get(QuotaAccount, user_id)
    if account is None:
        account = QuotaAccount(user_id=user_id, tier_id="FREE", anchor_at=now)
        session.add(account)
        session.flush()
    tier = session.get(QuotaTier, account.tier_id)
    if tier is None:
        raise RuntimeError(f"quota tier {account.tier_id!r} does not exist")
    period = (
        session.get(QuotaPeriod, account.active_period_id)
        if account.active_period_id
        else None
    )
    if period is None:
        account.anchor_at = now
        period = _new_period(session, account, tier, now)
    subscription = _subscription(session, user_id)
    renewed = False
    if subscription is not None and subscription.status == "ACTIVE":
        expiry = _aware(subscription.expires_at)
        period.ends_at = min(_aware(period.ends_at), expiry)
        # Materialize every paid cycle before switching tiers, even when the
        # member did not read quota or make a call during the entire term.
        while now >= _aware(period.ends_at) and _aware(period.ends_at) < expiry:
            period.closed_at = period.ends_at
            period = _new_period(session, account, tier, _aware(period.ends_at))
            period.ends_at = min(_aware(period.ends_at), expiry)
            renewed = True
        if now >= _aware(subscription.expires_at):
            renewed = False
            period.closed_at = subscription.expires_at
            subscription.status = "EXPIRED"
            account.tier_id = "FREE"
            account.quota_override_micros = None
            account.anchor_at = subscription.expires_at
            tier = session.get(QuotaTier, "FREE")
            assert tier is not None
            period = _new_period(
                session, account, tier, _aware(subscription.expires_at)
            )
            add_quota_entry(
                session,
                QuotaLedgerEntry(
                    user_id=user_id,
                    period_id=period.id,
                    kind="SUBSCRIPTION_EXPIRED",
                    amount_micros=0,
                ),
            )
    while now >= _aware(period.ends_at):
        period.closed_at = period.ends_at
        next_start = _aware(period.ends_at)
        period = _new_period(session, account, tier, next_start)
        renewed = True
    if subscription is not None and subscription.status == "ACTIVE":
        period.ends_at = min(_aware(period.ends_at), _aware(subscription.expires_at))
    if renewed:
        enqueue_account_email(
            session,
            session.get(User, user_id),
            "quota_renewed",
            {
                "Quota tier": tier.name,
                "Recurring allowance": money(period.allowance_micros),
                "Period ends (UTC)": period.ends_at.isoformat(),
            },
        )
    return account, period, tier


def _snapshot(
    account: QuotaAccount, period: QuotaPeriod, tier: QuotaTier
) -> QuotaSnapshot:
    allowance = period.allowance_micros
    unlimited = allowance is None
    recurring_remaining = (
        None if allowance is None else max(0, allowance - period.spent_micros)
    )
    remaining = (
        None
        if recurring_remaining is None
        else recurring_remaining + account.credit_balance_micros
    )
    from sqlalchemy.orm import object_session

    session = object_session(account)
    subscription = _subscription(session, account.user_id) if session else None
    return QuotaSnapshot(
        user_id=account.user_id,
        tier_id=tier.id,
        tier_name=tier.name,
        period_start=_aware(period.starts_at),
        period_end=_aware(period.ends_at),
        allowance_micros=period.allowance_micros,
        override_micros=account.quota_override_micros,
        spent_micros=period.spent_micros,
        credit_balance_micros=account.credit_balance_micros,
        credit_spent_micros=period.credit_spent_micros,
        overage_micros=period.overage_micros,
        remaining_micros=remaining,
        is_unlimited=unlimited,
        subscription_status=subscription.status if subscription else None,
        subscription_expires_at=_aware(subscription.expires_at)
        if subscription
        else None,
    )


def ensure_quota_account(
    engine: Engine, user_id: str, *, now: datetime | None = None
) -> QuotaSnapshot:
    moment = now or datetime.now(UTC)
    with Session(engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        account, period, tier = _ensure_in_session(session, user_id, moment)
        session.commit()
        return _snapshot(account, period, tier)


def quota_snapshot(
    engine: Engine, user_id: str, *, now: datetime | None = None
) -> QuotaSnapshot:
    """Read the active period without taking SQLite's exclusive write lock.

    ``ensure_quota_account`` opens ``BEGIN IMMEDIATE`` because it may create an
    account or roll a period — real writes that must not race. Reading a
    snapshot is not that, and every shared-key call did it: a read serialised
    behind every other caller's write lock, on the hot path, for data it was
    only going to look at. When there is genuinely nothing to create, this
    returns from a deferred read; only the create/roll case escalates.
    """
    moment = now or datetime.now(UTC)
    with Session(engine) as session:
        account = session.get(QuotaAccount, user_id)
        if account is not None and account.active_period_id:
            period = session.get(QuotaPeriod, account.active_period_id)
            tier = session.get(QuotaTier, account.tier_id)
            subscription = _subscription(session, user_id)
            if (
                period is not None
                and tier is not None
                and moment < _aware(period.ends_at)
                and (
                    subscription is None
                    or subscription.status != "ACTIVE"
                    or moment < _aware(subscription.expires_at)
                )
            ):
                return _snapshot(account, period, tier)
    return ensure_quota_account(engine, user_id, now=moment)


def charge_shared_cost(
    engine: Engine,
    user_id: str,
    amount_micros: int,
    *,
    now: datetime | None = None,
    preflight: bool = False,
    usage_event_id: int | None = None,
) -> QuotaSnapshot:
    moment = now or datetime.now(UTC)
    if preflight:
        # A preflight reads the allowance; it changes nothing. Taking the
        # exclusive write lock for it serialised every shared-key call in a
        # concurrent fan-out behind every other one.
        before = quota_snapshot(engine, user_id, now=moment)
        if before.remaining_micros is not None and before.remaining_micros <= 0:
            raise CostQuotaExceededError(
                f"cost quota exhausted; resets at {before.period_end.isoformat()}"
            )
        return before
    # expire_on_commit would expire account/period/tier at the commit below,
    # so building the return snapshot would re-SELECT all three — three extra
    # reads on the settle path of every shared-key call.
    with Session(engine, expire_on_commit=False) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        snapshot = charge_in_session(
            session, user_id, amount_micros, now=moment, usage_event_id=usage_event_id
        )
        session.commit()
        return snapshot


def charge_in_session(
    session: Session,
    user_id: str,
    amount_micros: int,
    *,
    now: datetime | None = None,
    usage_event_id: int | None = None,
    new_event: bool = False,
) -> QuotaSnapshot:
    """Called under the same writer transaction as the immutable usage event."""
    moment = now or datetime.now(UTC)
    if usage_event_id is not None and not new_event:
        existing = session.execute(
            select(QuotaLedgerEntry).where(
                QuotaLedgerEntry.usage_event_id == usage_event_id,
                QuotaLedgerEntry.kind == "USAGE",
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.user_id != user_id or existing.amount_micros != -amount_micros:
                raise IdempotencyConflictError(
                    "usage settlement conflicts with existing charge"
                )
            return _snapshot(*_ensure_in_session(session, user_id, moment))
    account, period, tier = _ensure_in_session(session, user_id, moment)
    if amount_micros < 0:
        raise ValueError("cost cannot be negative")
    allowance = period.allowance_micros
    recurring_remaining = (
        amount_micros if allowance is None else max(0, allowance - period.spent_micros)
    )
    recurring = min(amount_micros, recurring_remaining)
    after_recurring = amount_micros - recurring
    credit = min(after_recurring, account.credit_balance_micros)
    overage = after_recurring - credit
    period.spent_micros += amount_micros
    period.credit_spent_micros += credit
    period.overage_micros += overage
    account.credit_balance_micros -= credit
    add_quota_entry(
        session,
        QuotaLedgerEntry(
            user_id=user_id,
            period_id=period.id,
            usage_event_id=usage_event_id,
            kind="USAGE",
            amount_micros=-amount_micros,
            recurring_micros=recurring,
            credit_micros=credit,
            overage_micros=overage,
        ),
    )
    return _snapshot(account, period, tier)


def grant_credit(
    engine: Engine, user_id: str, amount_micros: int, *, now: datetime | None = None
) -> QuotaSnapshot:
    if amount_micros <= 0:
        raise ValueError("credit must be positive")
    moment = now or datetime.now(UTC)
    with Session(engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        account, period, tier = _ensure_in_session(session, user_id, moment)
        account.credit_balance_micros += amount_micros
        add_quota_entry(
            session,
            QuotaLedgerEntry(
                user_id=user_id,
                period_id=period.id,
                kind="CREDIT_GRANT",
                amount_micros=amount_micros,
                credit_micros=amount_micros,
            ),
        )
        session.commit()
        return _snapshot(account, period, tier)


def debit_credit(
    engine: Engine, user_id: str, amount_micros: int, *, now: datetime | None = None
) -> QuotaSnapshot:
    if amount_micros <= 0:
        raise ValueError("debit must be positive")
    moment = now or datetime.now(UTC)
    with Session(engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        account, period, tier = _ensure_in_session(session, user_id, moment)
        if account.credit_balance_micros < amount_micros:
            raise InsufficientCreditError("insufficient credit balance")
        account.credit_balance_micros -= amount_micros
        add_quota_entry(
            session,
            QuotaLedgerEntry(
                user_id=user_id,
                period_id=period.id,
                kind="CREDIT_DEBIT",
                amount_micros=-amount_micros,
                credit_micros=amount_micros,
            ),
        )
        session.commit()
        return _snapshot(account, period, tier)


def reset_current_period(
    engine: Engine, user_id: str, *, now: datetime | None = None
) -> QuotaSnapshot:
    moment = now or datetime.now(UTC)
    with Session(engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        account, period, tier = _ensure_in_session(session, user_id, moment)
        refunded = period.credit_spent_micros
        forgiven = period.spent_micros
        account.credit_balance_micros += refunded
        period.spent_micros = 0
        period.credit_spent_micros = 0
        period.overage_micros = 0
        add_quota_entry(
            session,
            QuotaLedgerEntry(
                user_id=user_id,
                period_id=period.id,
                kind="RESET",
                amount_micros=forgiven,
                credit_micros=refunded,
            ),
        )
        session.commit()
        return _snapshot(account, period, tier)


def change_tier(
    engine: Engine,
    user_id: str,
    tier_id: str,
    *,
    now: datetime | None = None,
    actor_user_id: str | None = None,
    reason: str | None = None,
) -> QuotaSnapshot:
    return update_member_quota(
        engine,
        user_id,
        tier_id=tier_id,
        now=now,
        actor_user_id=actor_user_id,
        reason=reason,
    )


class _Unset:
    """An omitted override is preserved. Explicit None restores the tier allowance."""


def update_member_quota(
    engine: Engine,
    user_id: str,
    *,
    tier_id: str | None = None,
    allowance_override_micros: int | None | _Unset = _Unset(),
    now: datetime | None = None,
    actor_user_id: str | None = None,
    reason: str | None = None,
) -> QuotaSnapshot:
    """Apply one member edit, including its grants, audit rows and notices, atomically."""
    moment = now or datetime.now(UTC)
    with Session(engine, expire_on_commit=False) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        user = session.get(User, user_id)
        if user is None or user.role == "admin":
            raise LookupError("No such member")
        account, period, tier = _ensure_in_session(session, user_id, moment)
        previous_override = account.quota_override_micros
        if not isinstance(allowance_override_micros, _Unset):
            # The new period's grant and tier change email must already reflect
            # the override on a combined edit.
            account.quota_override_micros = allowance_override_micros

        def record(kind: str, field: str, before: object, after: object) -> None:
            add_quota_entry(
                session,
                QuotaLedgerEntry(
                    user_id=user_id,
                    period_id=period.id,
                    kind=kind,
                    amount_micros=0,
                    actor_user_id=actor_user_id,
                    reason=reason,
                    snapshot_json=json.dumps(
                        {"before": {field: before}, "after": {field: after}}
                    ),
                ),
            )

        if tier_id is not None:
            target = session.get(QuotaTier, tier_id)
            if target is None or target.archived_at is not None:
                raise ValueError("quota tier is unavailable")
            period.closed_at = moment
            previous_tier_id = account.tier_id
            subscription = _subscription(session, user_id)
            if subscription is not None and subscription.status == "ACTIVE":
                subscription.status = "REVOKED"
            tier = target
            account.tier_id = tier.id
            account.anchor_at = moment
            period = _new_period(session, account, tier, moment)
            record("TIER_CHANGE", "tierId", previous_tier_id, tier.id)
        if not isinstance(allowance_override_micros, _Unset):
            period.allowance_micros = _allowance(account, tier)
            record(
                "OVERRIDE_CHANGE",
                "overrideMicros",
                previous_override,
                allowance_override_micros,
            )
        snapshot = _snapshot(account, period, tier)
        session.commit()
        return snapshot


def global_monthly_cost(engine: Engine, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(UTC)
    start = datetime(moment.year, moment.month, 1, tzinfo=UTC)
    with Session(engine) as session:
        total = session.execute(
            select(func.coalesce(func.sum(UsageEvent.cost_micros), 0)).where(
                UsageEvent.own_key.is_(False),
                UsageEvent.ts >= start,
                UsageEvent.cost_micros.is_not(None),
            )
        ).scalar_one()
        return int(total or 0)


def create_operation_preview(
    engine: Engine,
    *,
    actor_user_id: str,
    target_type: str,
    target_value: str | None,
    action_type: str,
    amount_micros: int | None,
    now: datetime | None = None,
) -> QuotaOperationPreview:
    moment = now or datetime.now(UTC)
    if target_type not in {"USER", "TIER", "ALL_MEMBERS"}:
        raise ValueError("invalid quota target")
    if action_type not in {"RESET_CURRENT_PERIOD", "GRANT_CREDIT", "DEBIT_CREDIT"}:
        raise ValueError("invalid quota operation")
    if action_type == "RESET_CURRENT_PERIOD":
        amount_micros = None
    elif amount_micros is None or amount_micros <= 0:
        raise ValueError("credit operations require a positive amount")

    # A tier is an account attribute, so initialize member accounts before
    # resolving a tier target. Without this, a valid tier could silently freeze
    # an empty set until another endpoint happened to initialize the accounts.
    refresh_member_quotas(engine, now=moment)

    with Session(engine) as session:
        query = select(User.id).where(User.role != "admin")
        if target_type == "USER":
            query = query.where(User.id == target_value)
        elif target_type == "TIER":
            if session.get(QuotaTier, target_value) is None:
                raise ValueError("target tier does not exist")
            query = query.join(QuotaAccount, QuotaAccount.user_id == User.id).where(
                QuotaAccount.tier_id == target_value
            )
        user_ids = list(session.execute(query.order_by(User.id)).scalars())
        if target_type == "USER" and not user_ids:
            raise ValueError("target user is not a member")
        if target_type == "TIER" and not user_ids:
            raise ValueError("target tier has no members")
        preview = QuotaOperationPreview(
            id=uuid.uuid4().hex,
            created_by=actor_user_id,
            target_type=target_type,
            target_value=target_value,
            action_type=action_type,
            amount_micros=amount_micros,
            target_user_ids=json.dumps(user_ids),
            expires_at=moment + timedelta(minutes=15),
        )
        session.add(preview)
        session.commit()
        session.refresh(preview)
        return preview


def execute_operation(
    engine: Engine,
    *,
    preview_id: str,
    actor_user_id: str,
    reason: str,
    idempotency_key: str,
    now: datetime | None = None,
) -> QuotaOperation:
    moment = now or datetime.now(UTC)
    if not reason.strip():
        raise ValueError("reason is required")
    with Session(engine, expire_on_commit=False) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        existing = session.execute(
            select(QuotaOperation).where(
                QuotaOperation.idempotency_key == idempotency_key
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (
                existing.preview_id != preview_id
                or existing.actor_user_id != actor_user_id
                or existing.reason != reason.strip()
            ):
                raise IdempotencyConflictError(
                    "idempotency key was already used for another quota operation"
                )
            return existing
        preview = session.get(QuotaOperationPreview, preview_id)
        if (
            preview is None
            or preview.created_by != actor_user_id
            or preview.used_at is not None
            or _aware(preview.expires_at) <= moment
        ):
            raise StaleQuotaPreviewError("quota operation preview is stale")
        user_ids: list[str] = json.loads(preview.target_user_ids)
        # Keep the frozen target set. Never grant to a former member or
        # silently shrink or expand the set that was reviewed.
        member_count = session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.id.in_(user_ids), User.role != "admin")
        )
        if member_count != len(user_ids):
            raise StaleQuotaPreviewError("quota operation membership changed")
        operation = QuotaOperation(
            id=uuid.uuid4().hex,
            idempotency_key=idempotency_key,
            preview_id=preview.id,
            actor_user_id=actor_user_id,
            action_type=preview.action_type,
            target_type=preview.target_type,
            target_value=preview.target_value,
            amount_micros=preview.amount_micros,
            reason=reason.strip(),
            affected_count=len(user_ids),
        )
        session.add(operation)
        session.flush()
        for user_id in user_ids:
            account, period, _tier = _ensure_in_session(session, user_id, moment)
            before = {
                "spentMicros": period.spent_micros,
                "creditBalanceMicros": account.credit_balance_micros,
                "creditSpentMicros": period.credit_spent_micros,
                "overageMicros": period.overage_micros,
            }
            amount = preview.amount_micros or 0
            if preview.action_type == "RESET_CURRENT_PERIOD":
                credit_amount = period.credit_spent_micros
                ledger_amount = period.spent_micros
                account.credit_balance_micros += credit_amount
                period.spent_micros = 0
                period.credit_spent_micros = 0
                period.overage_micros = 0
                kind = "RESET"
            elif preview.action_type == "GRANT_CREDIT":
                account.credit_balance_micros += amount
                credit_amount = amount
                ledger_amount = amount
                kind = "CREDIT_GRANT"
            else:
                if account.credit_balance_micros < amount:
                    raise InsufficientCreditError(
                        f"user {user_id} has insufficient credit"
                    )
                account.credit_balance_micros -= amount
                credit_amount = amount
                ledger_amount = -amount
                kind = "CREDIT_DEBIT"
            after = {
                "spentMicros": period.spent_micros,
                "creditBalanceMicros": account.credit_balance_micros,
                "creditSpentMicros": period.credit_spent_micros,
                "overageMicros": period.overage_micros,
            }
            add_quota_entry(
                session,
                QuotaLedgerEntry(
                    user_id=user_id,
                    period_id=period.id,
                    operation_id=operation.id,
                    kind=kind,
                    amount_micros=ledger_amount,
                    credit_micros=credit_amount,
                    actor_user_id=actor_user_id,
                    reason=reason.strip(),
                    snapshot_json=json.dumps({"before": before, "after": after}),
                ),
            )
        preview.used_at = moment
        session.commit()
        return operation
