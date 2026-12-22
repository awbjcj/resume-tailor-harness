"""Cost allowance reporting for the admin console."""

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Engine, RowMapping, Select, case, func, select
from sqlalchemy.orm import Session

from resume_tailor_harness.tenancy.quota_tiers import current_tier_members
from resume_tailor_harness.tenancy.quotas import refresh_member_quotas
from resume_tailor_harness.tenancy.system_db import (
    MemberSubscription,
    QuotaAccount,
    QuotaPeriod,
    QuotaTier,
    UsageEvent,
    User,
)


def _members() -> Select:
    """Use the same balances for filtering, page rows and individual reads."""
    allowance = QuotaPeriod.allowance_micros
    spent = QuotaPeriod.spent_micros
    # NULL allowance stays unlimited even when the member also has credits.
    recurring = case((spent >= allowance, 0), else_=allowance - spent)
    remaining = recurring + QuotaAccount.credit_balance_micros
    status = case(
        (allowance.is_(None), "UNLIMITED"),
        (QuotaPeriod.overage_micros != 0, "OVERAGE"),
        (remaining == 0, "EXHAUSTED"),
        else_="ACTIVE",
    )
    return (
        select(
            User.id.label("user_id"),
            User.username,
            User.disabled_at.is_not(None).label("disabled"),
            QuotaAccount.tier_id,
            allowance,
            QuotaAccount.quota_override_micros.label("override_micros"),
            spent,
            recurring.label("recurring_remaining_micros"),
            QuotaAccount.credit_balance_micros,
            remaining.label("remaining_micros"),
            QuotaPeriod.overage_micros,
            QuotaPeriod.starts_at.label("period_start"),
            QuotaPeriod.ends_at.label("period_end"),
            status.label("status"),
            MemberSubscription.status.label("subscription_status"),
            MemberSubscription.expires_at.label("subscription_expires_at"),
        )
        .select_from(User)
        .join(QuotaAccount, QuotaAccount.user_id == User.id)
        .join(QuotaPeriod, QuotaPeriod.id == QuotaAccount.active_period_id)
        .outerjoin(MemberSubscription, MemberSubscription.user_id == User.id)
        .where(User.role != "admin")
    )


def _with_usage(members: Select) -> Select:
    # Limit the member set before joining lifetime history. Each member has
    # exactly one active period, including those with no usage events.
    page = members.subquery()
    byok = func.sum(UsageEvent.cost_micros).filter(UsageEvent.own_key.is_(True))
    return (
        select(
            page,
            func.coalesce(func.sum(UsageEvent.quota_cost_micros), 0).label(
                "shared_cost_micros"
            ),
            func.coalesce(byok, 0).label("byok_cost_micros"),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0).label("total_tokens"),
        )
        .outerjoin(UsageEvent, UsageEvent.user_id == page.c.user_id)
        .group_by(page.c.user_id)
        .order_by(page.c.username)
    )


def account_page(
    engine: Engine,
    *,
    page: int,
    page_size: int,
    search: str | None = None,
    tier: str | None = None,
    status: str | None = None,
    balance: str | None = None,
    disabled: bool | None = None,
) -> tuple[Sequence[RowMapping], int]:
    refresh_member_quotas(engine)
    members = _members()
    fields = members.selected_columns
    if search:
        members = members.where(User.username.ilike(f"%{search.strip()}%"))
    if tier:
        members = members.where(QuotaAccount.tier_id == tier)
    if disabled is not None:
        members = members.where(fields.disabled == disabled)
    if status:
        members = members.where(fields.status == status)
    if balance == "POSITIVE":
        members = members.where(fields.remaining_micros > 0)
    elif balance == "ZERO":
        members = members.where(fields.remaining_micros == 0)
    elif balance == "OVERAGE":
        members = members.where(QuotaPeriod.overage_micros > 0)
    elif balance == "UNLIMITED":
        members = members.where(fields.remaining_micros.is_(None))
    with Session(engine) as session:
        total = session.execute(
            select(func.count()).select_from(members.subquery())
        ).scalar_one()
        visible = (
            members.order_by(User.username)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return session.execute(_with_usage(visible)).mappings().all(), total


def account_summary(engine: Engine, user_id: str) -> RowMapping | None:
    refresh_member_quotas(engine, user_id=user_id)
    with Session(engine) as session:
        query = _with_usage(_members().where(User.id == user_id))
        return session.execute(query).mappings().one_or_none()


def _with_tier_totals(tiers: Select) -> Select:
    page = tiers.cte("visible_tiers")
    members = current_tier_members(datetime.now(UTC))
    totals = (
        select(
            members.c.tier_id,
            func.count().label("members"),
            func.sum(members.c.spent_micros).label("spend"),
        )
        .where(members.c.tier_id.in_(select(page.c.id)))
        .group_by(members.c.tier_id)
        .subquery()
    )
    return (
        select(
            page,
            func.coalesce(totals.c.members, 0).label("member_count"),
            func.coalesce(totals.c.spend, 0).label("spend_micros"),
        )
        .outerjoin(totals, totals.c.tier_id == page.c.id)
        .order_by(page.c.is_default.desc(), page.c.name, page.c.id)
    )


def tier_page(
    session: Session, *, page: int, page_size: int, include_archived: bool
) -> tuple[Sequence[RowMapping], int]:
    tiers = select(QuotaTier)
    if not include_archived:
        tiers = tiers.where(QuotaTier.archived_at.is_(None))
    total = session.execute(
        select(func.count()).select_from(tiers.subquery())
    ).scalar_one()
    visible = (
        tiers.order_by(QuotaTier.is_default.desc(), QuotaTier.name, QuotaTier.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return session.execute(_with_tier_totals(visible)).mappings().all(), total


def tier_summary(session: Session, tier_id: str) -> RowMapping | None:
    query = _with_tier_totals(select(QuotaTier).where(QuotaTier.id == tier_id))
    return session.execute(query).mappings().one_or_none()
