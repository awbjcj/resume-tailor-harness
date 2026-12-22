from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select, text, true
from sqlalchemy.orm import Session

from resume_tailor_harness.api.deps import require_admin
from resume_tailor_harness.api.errors import ApiException
from resume_tailor_harness.api.schemas.admin_quotas import (
    CreditReconciliationIn,
    CreditReconciliationOut,
    CreditReservationList,
    CreditReservationOut,
    CreditSummaryOut,
    LlmRateCreate,
    LlmRateOut,
    LlmRatePage,
    QuotaAccountOut,
    QuotaAccountPage,
    QuotaAccountPatch,
    QuotaLedgerEntryOut,
    QuotaLedgerPage,
    QuotaOperationCommit,
    QuotaOperationOut,
    QuotaOperationPage,
    QuotaOperationPreviewCreate,
    QuotaOperationPreviewOut,
    QuotaPlatformSummary,
    QuotaTierCreate,
    QuotaTierOut,
    QuotaTierPage,
    QuotaTierPatch,
    SubscriptionCommand,
    SubscriptionOut,
)
from resume_tailor_harness.api.schemas.base import Pagination
from resume_tailor_harness.tenancy.context import UserContext
from resume_tailor_harness.tenancy.costs import (
    invalidate_rate_cache,
    normalize_provider,
)
from resume_tailor_harness.tenancy.openai_credit_budget import (
    CreditBudgetError,
    reconcile,
    snapshot,
)
from resume_tailor_harness.tenancy.quota_queries import (
    account_page,
    account_summary,
    tier_page,
    tier_summary,
)
from resume_tailor_harness.tenancy.quota_tiers import update_tier
from resume_tailor_harness.tenancy.quotas import (
    IdempotencyConflictError,
    InsufficientCreditError,
    StaleQuotaPreviewError,
    create_operation_preview,
    execute_operation,
    update_member_quota,
)
from resume_tailor_harness.tenancy.system_db import (
    LlmRate,
    OpenAICreditReservation,
    QuotaLedgerEntry,
    QuotaOperation,
    QuotaTier,
    UsageEvent,
    User,
)
from resume_tailor_harness.tenancy.usage import UsageSettlementError

router = APIRouter(prefix="/admin", tags=["admin-quotas"])


@router.get("/openai-credit/summary", response_model=CreditSummaryOut)
def credit_summary(_context: UserContext = Depends(require_admin)) -> CreditSummaryOut:
    try:
        return CreditSummaryOut.model_validate(snapshot(), from_attributes=True)
    except CreditBudgetError as exc:
        raise ApiException(409, "CREDIT_UNAVAILABLE", str(exc)) from exc


@router.get("/openai-credit/reservations", response_model=CreditReservationList)
def credit_reservations(
    request: Request,
    _context: UserContext = Depends(require_admin),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> CreditReservationList:
    with Session(request.app.state.system_engine) as session:
        rows = list(session.execute(
            select(OpenAICreditReservation)
            .where(OpenAICreditReservation.status.in_(("reserved", "submitted")))
            .order_by(OpenAICreditReservation.created_at, OpenAICreditReservation.id)
            .offset(offset)
            .limit(limit + 1)
        ).scalars())
        return CreditReservationList(
            reservations=[CreditReservationOut.model_validate(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )


@router.post("/openai-credit/reservations/{reservation_id}/reconcile", response_model=CreditReconciliationOut)
def reconcile_credit_reservation(
    reservation_id: str,
    body: CreditReconciliationIn,
    _context: UserContext = Depends(require_admin),
) -> CreditReconciliationOut:
    try:
        reconcile(
            reservation_id,
            unbilled=body.outcome == "unbilled",
            **body.model_dump(exclude={"outcome"}),
        )
    except CreditBudgetError as exc:
        raise ApiException(409, "CREDIT_RECONCILIATION_FAILED", str(exc)) from exc
    except UsageSettlementError as exc:
        raise ApiException(409, "CREDIT_RECONCILIATION_FAILED", "Usage could not be settled") from exc
    return CreditReconciliationOut(ok=True)


@router.get("/quota-summary")
def quota_summary(
    request: Request,
    _context: UserContext = Depends(require_admin),
) -> QuotaPlatformSummary:
    now = datetime.now(timezone.utc)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    if now.month == 12:
        next_reset = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        next_reset = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)
    with Session(request.app.state.system_engine) as session:
        spend, unpriced = session.execute(
            select(
                func.coalesce(func.sum(UsageEvent.quota_cost_micros), 0),
                func.coalesce(
                    func.sum(func.iif(UsageEvent.pricing_status != "PRICED", 1, 0)), 0
                ),
            ).where(UsageEvent.ts >= month_start, UsageEvent.own_key.is_(False))
        ).one()
    cap = request.app.state.settings.global_monthly_cost_quota_micros
    return QuotaPlatformSummary(
        monthly_spend_micros=int(spend),
        monthly_cap_micros=cap,
        remaining_micros=max(0, cap - int(spend)),
        unpriced_call_count=int(unpriced),
        next_reset_at=next_reset,
    )


def _pagination(page: int, page_size: int, total: int) -> Pagination:
    return Pagination(
        page=page,
        page_size=page_size,
        total_items=total,
        total_pages=(total + page_size - 1) // page_size,
    )


def _tier_out(session: Session, tier_id: str) -> QuotaTierOut:
    row = tier_summary(session, tier_id)
    if row is None:
        raise ApiException(404, "NOT_FOUND", "No such quota tier")
    return QuotaTierOut.model_validate(row)


@router.get("/quota-tiers")
def list_tiers(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    include_archived: bool = False,
    _context: UserContext = Depends(require_admin),
) -> QuotaTierPage:
    with Session(request.app.state.system_engine) as session:
        rows, total = tier_page(
            session, page=page, page_size=page_size, include_archived=include_archived
        )
        return QuotaTierPage(
            data=[QuotaTierOut.model_validate(row) for row in rows],
            pagination=_pagination(page, page_size, total),
        )


@router.post("/quota-tiers", status_code=201)
def create_tier(
    body: QuotaTierCreate,
    request: Request,
    _context: UserContext = Depends(require_admin),
) -> QuotaTierOut:
    with Session(request.app.state.system_engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        if session.get(QuotaTier, body.id) is not None:
            raise ApiException(409, "TIER_EXISTS", "Quota tier already exists")
        tier = QuotaTier(**body.model_dump(exclude={"reason"}))
        session.add(tier)
        session.commit()
        return _tier_out(session, body.id)


@router.get("/quota-tiers/{tier_id}")
def get_tier(
    tier_id: str,
    request: Request,
    _context: UserContext = Depends(require_admin),
) -> QuotaTierOut:
    with Session(request.app.state.system_engine) as session:
        return _tier_out(session, tier_id)


@router.patch("/quota-tiers/{tier_id}")
def patch_tier(
    tier_id: str,
    body: QuotaTierPatch,
    request: Request,
    context: UserContext = Depends(require_admin),
) -> QuotaTierOut:
    with Session(request.app.state.system_engine) as session:
        try:
            update_tier(
                session,
                tier_id,
                actor_user_id=context.user_id,
                **body.model_dump(exclude_unset=True),
            )
        except LookupError as exc:
            raise ApiException(404, "NOT_FOUND", str(exc)) from exc
        except ValueError as exc:
            raise ApiException(409, "DEFAULT_TIER_REQUIRED", str(exc)) from exc
        session.commit()
        return _tier_out(session, tier_id)


@router.get("/quota-accounts")
def list_accounts(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    search: str | None = None,
    tier: str | None = None,
    status: str | None = None,
    balance: str | None = None,
    disabled: bool | None = None,
    _context: UserContext = Depends(require_admin),
) -> QuotaAccountPage:
    rows, total = account_page(
        request.app.state.system_engine,
        page=page,
        page_size=page_size,
        search=search,
        tier=tier,
        status=status,
        balance=balance,
        disabled=disabled,
    )
    return QuotaAccountPage(
        data=[QuotaAccountOut.model_validate(row) for row in rows],
        pagination=_pagination(page, page_size, total),
    )


@router.get("/quota-accounts/{user_id}")
def get_account(
    user_id: str,
    request: Request,
    _context: UserContext = Depends(require_admin),
) -> QuotaAccountOut:
    row = account_summary(request.app.state.system_engine, user_id)
    if row is None:
        raise ApiException(404, "NOT_FOUND", "No such member")
    return QuotaAccountOut.model_validate(row)


@router.get("/quota-accounts/{user_id}/ledger")
def account_ledger(
    user_id: str,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    _context: UserContext = Depends(require_admin),
) -> QuotaLedgerPage:
    with Session(request.app.state.system_engine) as session:
        user = session.get(User, user_id)
        if user is None or user.role == "admin":
            raise ApiException(404, "NOT_FOUND", "No such member")
        query = select(QuotaLedgerEntry).where(QuotaLedgerEntry.user_id == user_id)
        total = int(
            session.execute(
                select(func.count()).select_from(query.subquery())
            ).scalar_one()
        )
        rows = (
            session.execute(
                query.order_by(QuotaLedgerEntry.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return QuotaLedgerPage(
            data=[QuotaLedgerEntryOut.model_validate(row) for row in rows],
            pagination=_pagination(page, page_size, total),
        )


@router.post("/quota-accounts/{user_id}/subscription")
def manage_subscription(
    user_id: str, body: SubscriptionCommand, request: Request,
    context: UserContext = Depends(require_admin),
) -> SubscriptionOut:
    from resume_tailor_harness.tenancy.subscriptions import apply_subscription

    try:
        result = apply_subscription(
            request.app.state.system_engine, user_id, actor_user_id=context.user_id,
            **body.model_dump(),
        )
    except LookupError as exc:
        raise ApiException(404, "NOT_FOUND", str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise ApiException(409, exc.code, str(exc)) from exc
    except ValueError as exc:
        raise ApiException(409, "SUBSCRIPTION_CONFLICT", str(exc)) from exc
    return SubscriptionOut.model_validate(result)


@router.patch("/quota-accounts/{user_id}")
def patch_account(
    user_id: str,
    body: QuotaAccountPatch,
    request: Request,
    context: UserContext = Depends(require_admin),
) -> QuotaAccountOut:
    try:
        update_member_quota(
            request.app.state.system_engine,
            user_id,
            actor_user_id=context.user_id,
            **body.model_dump(exclude_unset=True),
        )
    except LookupError as exc:
        raise ApiException(404, "NOT_FOUND", str(exc)) from exc
    except ValueError as exc:
        raise ApiException(409, "TIER_UNAVAILABLE", str(exc)) from exc
    return get_account(user_id, request, context)


@router.post("/quota-operation-previews", status_code=201)
def preview_operation(
    body: QuotaOperationPreviewCreate,
    request: Request,
    context: UserContext = Depends(require_admin),
) -> QuotaOperationPreviewOut:
    try:
        preview = create_operation_preview(
            request.app.state.system_engine,
            actor_user_id=context.user_id,
            **body.model_dump(),
        )
    except ValueError as exc:
        raise ApiException(422, "INVALID_QUOTA_OPERATION", str(exc)) from exc
    count = len(json.loads(preview.target_user_ids))
    return QuotaOperationPreviewOut(
        id=preview.id,
        target_type=preview.target_type,
        target_value=preview.target_value,
        action_type=preview.action_type,
        amount_micros=preview.amount_micros,
        affected_count=count,
        total_effect_micros=count * (preview.amount_micros or 0),
        expires_at=preview.expires_at,
    )


@router.post("/quota-operations", status_code=201)
def commit_operation(
    body: QuotaOperationCommit,
    request: Request,
    context: UserContext = Depends(require_admin),
) -> QuotaOperationOut:
    try:
        operation = execute_operation(
            request.app.state.system_engine,
            actor_user_id=context.user_id,
            **body.model_dump(),
        )
    except StaleQuotaPreviewError as exc:
        raise ApiException(409, exc.code, str(exc)) from exc
    except InsufficientCreditError as exc:
        raise ApiException(409, exc.code, str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise ApiException(409, exc.code, str(exc)) from exc
    return QuotaOperationOut.model_validate(operation)


@router.get("/quota-operations")
def list_operations(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    _context: UserContext = Depends(require_admin),
) -> QuotaOperationPage:
    with Session(request.app.state.system_engine) as session:
        total = int(
            session.execute(
                select(func.count()).select_from(QuotaOperation)
            ).scalar_one()
        )
        rows = (
            session.execute(
                select(QuotaOperation)
                .order_by(QuotaOperation.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return QuotaOperationPage(
            data=[QuotaOperationOut.model_validate(row) for row in rows],
            pagination=_pagination(page, page_size, total),
        )


@router.get("/llm-rates")
def list_rates(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=100),
    _context: UserContext = Depends(require_admin),
) -> LlmRatePage:
    with Session(request.app.state.system_engine) as session:
        total = int(
            session.execute(select(func.count()).select_from(LlmRate)).scalar_one()
        )
        rows = (
            session.execute(
                select(LlmRate)
                .order_by(
                    LlmRate.provider, LlmRate.model, LlmRate.effective_from.desc()
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        return LlmRatePage(
            data=[LlmRateOut.model_validate(row) for row in rows],
            pagination=_pagination(page, page_size, total),
        )


@router.post("/llm-rates", status_code=201)
def create_rate(
    body: LlmRateCreate,
    request: Request,
    context: UserContext = Depends(require_admin),
) -> LlmRateOut:
    values = body.model_dump(exclude={"reason"})
    values["provider"] = normalize_provider(body.provider)
    if (
        body.context_max_tokens is not None
        and body.context_max_tokens < body.context_min_tokens
    ):
        raise ApiException(
            422, "INVALID_CONTEXT_BAND", "Context maximum is below minimum"
        )
    with Session(request.app.state.system_engine) as session:
        context_max_clause = (
            LlmRate.context_max_tokens.is_(None)
            if body.context_max_tokens is None
            else LlmRate.context_max_tokens == body.context_max_tokens
        )
        # A peak row and an off-peak row can legitimately share the same
        # provider/model/context band/effective window (they're active in
        # disjoint hours). rate_period is None for every non-DeepSeek rate
        # today, so both clauses below are a no-op for existing callers.
        #
        # Predecessor auto-close only fires for an exact period match: a
        # flat (None) row spans every hour, so silently closing it because a
        # narrower "peak" row arrived would strand off-peak calls with no
        # active rate. Forcing that case through the overlap rejection below
        # makes the admin close/replace the flat row explicitly instead.
        predecessor_period_clause = (
            LlmRate.rate_period.is_(None)
            if body.rate_period is None
            else LlmRate.rate_period == body.rate_period
        )
        # Overlap rejection is broader than predecessor-matching: a flat row
        # conflicts with a row of *any* period (it already covers those
        # hours), and an incoming flat row conflicts with any existing row.
        # Only two explicit, different periods (peak vs. off_peak) are
        # disjoint enough to coexist in the same window.
        overlap_period_clause = (
            true()
            if body.rate_period is None
            else or_(
                LlmRate.rate_period.is_(None),
                LlmRate.rate_period == body.rate_period,
            )
        )
        predecessor = (
            session.execute(
                select(LlmRate)
                .where(
                    LlmRate.provider == values["provider"],
                    LlmRate.model == body.model,
                    LlmRate.context_min_tokens == body.context_min_tokens,
                    context_max_clause,
                    predecessor_period_clause,
                    LlmRate.effective_to.is_(None),
                    LlmRate.effective_from < body.effective_from,
                )
                .order_by(LlmRate.effective_from.desc())
            )
            .scalars()
            .first()
        )
        if predecessor is not None:
            predecessor.effective_to = body.effective_from
            session.flush()
        incoming_context_end_clause = (
            true()
            if body.context_max_tokens is None
            else LlmRate.context_min_tokens <= body.context_max_tokens
        )
        incoming_effective_end_clause = (
            true()
            if body.effective_to is None
            else LlmRate.effective_from < body.effective_to
        )
        overlap = session.execute(
            select(LlmRate.id).where(
                LlmRate.provider == values["provider"],
                LlmRate.model == body.model,
                overlap_period_clause,
                or_(
                    LlmRate.context_max_tokens.is_(None),
                    LlmRate.context_max_tokens >= body.context_min_tokens,
                ),
                incoming_context_end_clause,
                or_(
                    LlmRate.effective_to.is_(None),
                    LlmRate.effective_to > body.effective_from,
                ),
                incoming_effective_end_clause,
            )
        ).first()
        if overlap:
            session.rollback()
            raise ApiException(
                409,
                "RATE_RANGE_OVERLAP",
                "Rate effective range overlaps an existing version",
            )
        rate = LlmRate(id=uuid.uuid4().hex, created_by=context.user_id, **values)
        session.add(rate)
        session.commit()
        session.refresh(rate)
        # has_active_rate caches this lookup on the shared-key hot path; an
        # admin edit must be visible to the next call, not in 60 seconds.
        invalidate_rate_cache(request.app.state.system_engine)
        return LlmRateOut.model_validate(rate)
