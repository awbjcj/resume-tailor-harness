"""Current tier membership and admin edits that affect an entire tier."""

import json
from datetime import UTC, datetime
from typing import TypedDict, Unpack

from sqlalchemy import Subquery, and_, case, func, select, text
from sqlalchemy.orm import Session

from resume_tailor_harness.mail.account_notifications import (
    add_quota_entry,
    enqueue_account_email,
)
from resume_tailor_harness.tenancy.system_db import (
    MemberSubscription,
    QuotaAccount,
    QuotaLedgerEntry,
    QuotaPeriod,
    QuotaTier,
    User,
)


def current_tier_members(now: datetime) -> Subquery:
    """One row per member, even before the first grant or after a term expires.

    A retained ledger can outlive membership. Only a live period linked to
    the same member and tier can contribute spend or accept allowance edits.
    """
    expired = and_(
        MemberSubscription.status == "ACTIVE", MemberSubscription.expires_at <= now
    )
    tier_id = case((expired, "FREE"), else_=func.coalesce(QuotaAccount.tier_id, "FREE"))
    return (
        select(
            User.id.label("user_id"),
            tier_id.label("tier_id"),
            QuotaPeriod.id.label("period_id"),
            QuotaPeriod.spent_micros,
        )
        .select_from(User)
        .outerjoin(QuotaAccount, QuotaAccount.user_id == User.id)
        .outerjoin(MemberSubscription, MemberSubscription.user_id == User.id)
        .outerjoin(
            QuotaPeriod,
            and_(
                QuotaPeriod.id == QuotaAccount.active_period_id,
                QuotaPeriod.user_id == User.id,
                QuotaPeriod.tier_id == tier_id,
                QuotaPeriod.closed_at.is_(None),
                QuotaPeriod.starts_at <= now,
                QuotaPeriod.ends_at > now,
            ),
        )
        .where(User.role != "admin")
        .subquery()
    )


class TierChanges(TypedDict, total=False):
    name: str
    cycle_unit: str
    cycle_count: int
    allowance_micros: int | None
    archived: bool | None


def update_tier(
    session: Session,
    tier_id: str,
    *,
    actor_user_id: str,
    reason: str,
    **changes: Unpack[TierChanges],
) -> None:
    """Update the tier, its current allowances and notices under one writer."""
    session.execute(text("BEGIN IMMEDIATE"))
    tier = session.get(QuotaTier, tier_id)
    if tier is None:
        raise LookupError("No such quota tier")
    if changes.get("archived") and tier.is_default:
        raise ValueError("The FREE tier cannot be archived")

    now = datetime.now(UTC)
    before = (
        tier.name,
        tier.cycle_unit,
        tier.cycle_count,
        tier.archived_at is not None,
    )
    tier.name = changes.get("name", tier.name)
    tier.cycle_unit = changes.get("cycle_unit", tier.cycle_unit)
    tier.cycle_count = changes.get("cycle_count", tier.cycle_count)
    tier.allowance_micros = changes.get("allowance_micros", tier.allowance_micros)
    archived = changes.get("archived")
    if archived is not None and archived != (tier.archived_at is not None):
        tier.archived_at = now if archived else None
    notify = before != (
        tier.name,
        tier.cycle_unit,
        tier.cycle_count,
        tier.archived_at is not None,
    )
    update_allowance = "allowance_micros" in changes
    if not notify and not update_allowance:
        return

    members = current_tier_members(now)
    rows = (
        select(User, QuotaAccount, QuotaPeriod)
        .select_from(members)
        .join(User, User.id == members.c.user_id)
        .outerjoin(QuotaAccount, QuotaAccount.user_id == User.id)
        .outerjoin(QuotaPeriod, QuotaPeriod.id == members.c.period_id)
        .where(members.c.tier_id == tier.id)
    )
    for user, account, period in session.execute(rows):
        if notify:
            enqueue_account_email(
                session,
                user,
                "tier_updated",
                {
                    "Quota tier": tier.name,
                    "Renewal cycle": f"{tier.cycle_count} {tier.cycle_unit.lower()}",
                    "Available for new assignments": "No"
                    if tier.archived_at
                    else "Yes",
                },
            )
        if (
            not update_allowance
            or account is None
            or period is None
            or account.quota_override_micros is not None
            or period.allowance_micros == tier.allowance_micros
        ):
            continue
        previous = period.allowance_micros
        period.allowance_micros = tier.allowance_micros
        add_quota_entry(
            session,
            QuotaLedgerEntry(
                user_id=user.id,
                period_id=period.id,
                kind="TIER_ALLOWANCE_CHANGE",
                amount_micros=0,
                actor_user_id=actor_user_id,
                reason=reason,
                snapshot_json=json.dumps(
                    {
                        "before": {"allowanceMicros": previous},
                        "after": {"allowanceMicros": tier.allowance_micros},
                    }
                ),
            ),
        )
