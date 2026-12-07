"""Cash-flow forecast service — projects the running liquid-cash balance.

Three layers, from most to least certain:

1. **Scheduled** — recurring templates, pending project payments (overdue ones
   land on today), maturing savings bundles. Exact dates and amounts.
2. **Estimated** — the money that moves every period but is not scheduled
   anywhere (groceries, transport, family extras…). Per category, per fiscal
   period:
     - budgeted categories use the budget allocation minus what is already spent
       and scheduled for that period;
     - other categories use the *median* unscheduled amount of the last
       LOOKBACK_PERIODS complete periods (median so one-off months don't leak
       into every future month). Template-generated transactions and the
       monthly equivalent of each category's active templates are removed from
       history first, so scheduled bills are never counted twice.
   A category that usually moves once per period (e.g. a monthly transfer) is
   placed on its usual day; everything else is spread evenly over the period.
3. **Range** — how much the unscheduled total varied between past periods
   (25th–75th percentile), drawn as a lighter/heavier band around the line.

Pure read-only function: no writes, no commits.
"""

import logging
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models.database import (
    Category,
    FinancialProject,
    PaymentStatus,
    ProjectPayment,
    SavingsBundle,
    SavingsStatus,
    Transaction,
    TransactionTemplate,
    TransactionType,
)
from app.services.budget_service import compute_budget_rows
from app.services.cadence import iter_occurrences
from app.services.currency_format import get_current_currency
from app.services.fiscal_period import (
    current_period_label,
    fiscal_window,
    get_month_start_day,
    shift_period_label,
)
from app.services.ledger import liquid_cash
from app.services.settings_service import get_setting

log = logging.getLogger(__name__)

LOOKBACK_PERIODS = 6  # complete fiscal periods used for the typical-spending baseline
MIN_HISTORY_PERIODS = 2  # fewer complete periods than this → no history baseline
MIN_BAND_PERIODS = 3  # fewer than this → no lighter/heavier range
FIRST_PERIOD_GRACE_DAYS = 7  # a period counts as complete history if records began this early in it
LUMPY_MAX_TXNS = 1  # median txns/period at or below this → place on the usual day
BEYOND_HORIZON_LIMIT = 3

# Fallback when there is too little history for a per-category baseline.
SPENDING_LOOKBACK_DAYS = 90
MIN_HISTORY_DAYS = 14

# Occurrences per month, used to strip a template's share out of category history.
MONTHLY_EQUIVALENT = {"daily": 365 / 12, "weekly": 52 / 12, "monthly": 1.0, "quarterly": 1 / 3, "yearly": 1 / 12}

EVERYDAY_SPENDING_LABEL = "Everyday spending"
OTHER_INCOME_LABEL = "Other income"
IRREGULAR_LABEL = "Irregular spending"
IRREGULAR_KEY = (TransactionType.EXPENSE.value, None)  # pseudo-category for one-offs


def build_forecast(
    db: Session,
    horizon_days: int = 90,
    include_estimates: bool = True,
    starting_balance: float | None = None,
) -> dict[str, Any]:
    """Build a running-balance cash-flow forecast over the given horizon.

    ``include_estimates=False`` returns the scheduled layer only.
    ``starting_balance`` overrides the ledger's liquid cash (e.g. the family's real
    bank total when the ledger has no opening balance); the ledger figure is still
    returned as ``ledger_balance``.
    """
    ledger_balance = liquid_cash(db)
    start_balance = ledger_balance if starting_balance is None else float(starting_balance)
    currency = get_current_currency(db)
    buffer = float(get_setting(db, "forecast_buffer", "0") or 0)
    day = get_month_start_day(db)

    start = date.today()
    end = start + timedelta(days=horizon_days)
    periods = _periods_covering(start, end, day)
    cur_label = periods[0][0]

    events: list[dict[str, Any]] = []

    # ── Recurring templates ──────────────────────────────────────────────────
    _warn_templates_without_next_run(db)
    templates = (
        db.query(TransactionTemplate)
        .filter(
            TransactionTemplate.is_active.is_(True),
            TransactionTemplate.cadence.isnot(None),
            TransactionTemplate.next_run_at.isnot(None),
        )
        .all()
    )
    # Scheduled amounts per (type, category, period) — over whole periods, not just the
    # horizon, so a budget for a period cut short by the horizon still nets its bills.
    scheduled_by_period: dict[tuple[str, int, str], float] = defaultdict(float)
    template_monthly_equiv: dict[tuple[str, int], float] = defaultdict(float)
    period_end = periods[-1][2]
    for tmpl in templates:
        amount = float(tmpl.amount)
        ttype = _type_value(tmpl.type)
        template_monthly_equiv[(ttype, tmpl.category_id)] += amount * MONTHLY_EQUIVALENT.get(tmpl.cadence, 0.0)
        signed = amount if ttype == TransactionType.INCOME.value else -amount
        for occ in iter_occurrences(tmpl.cadence, first=max(tmpl.next_run_at, start), until=period_end):
            scheduled_by_period[(ttype, tmpl.category_id, _label_for(occ, periods))] += amount
            if occ <= end:
                events.append(_event(occ, tmpl.name, signed, "template", tmpl.id, category_id=tmpl.category_id))

    # ── Pending project payments (overdue ones are still owed → today) ───────
    _warn_undated_payments(db)
    payments = (
        db.query(ProjectPayment)
        .options(joinedload(ProjectPayment.project))
        .join(FinancialProject, ProjectPayment.project_id == FinancialProject.id)
        .filter(
            ProjectPayment.status == PaymentStatus.PENDING,
            ProjectPayment.due_date.isnot(None),
            ProjectPayment.due_date <= end,
            FinancialProject.deleted_at.is_(None),
        )
        .all()
    )
    for payment in payments:
        overdue = payment.due_date < start
        ev = _event(
            start if overdue else payment.due_date,
            f"{payment.project.name}: payment",
            -float(payment.amount),
            "project_payment",
            payment.id,
        )
        if overdue:
            ev["overdue_since"] = payment.due_date
        events.append(ev)

    # ── Maturing savings bundles ─────────────────────────────────────────────
    bundles = (
        db.query(SavingsBundle)
        .filter(
            SavingsBundle.status == SavingsStatus.ACTIVE,
            SavingsBundle.maturity_date.isnot(None),
            SavingsBundle.maturity_date >= start,
            SavingsBundle.maturity_date <= end,
            SavingsBundle.deleted_at.is_(None),
        )
        .all()
    )
    for bundle in bundles:
        events.append(
            _event(
                bundle.maturity_date,
                f"{bundle.name} matures",
                float(bundle.future_amount),
                "savings_maturity",
                bundle.id,
            )
        )

    # ── Estimated unscheduled flows ──────────────────────────────────────────
    estimate_source = None
    estimate_days = 0
    history_periods = 0
    estimates: list[dict[str, Any]] = []
    band_spread = None  # (lighter, heavier) unscheduled-spend deviation per period
    if include_estimates:
        profiles, history_periods, period_totals = _history_profiles(db, day, cur_label, template_monthly_equiv)
        budgets = {
            row["category_id"]: row
            for row in compute_budget_rows(db, cur_label, day)
            if float(row["monthly_allocation"]) > 0
        }
        est_events, estimates = _estimate_events(db, periods, start, end, profiles, budgets, scheduled_by_period)
        events.extend(est_events)
        if est_events:
            estimate_source = "history" if profiles else "budget"
        if len(period_totals) >= MIN_BAND_PERIODS:
            q1, q2, q3 = statistics.quantiles(period_totals, n=4, method="inclusive")
            band_spread = (max(0.0, q2 - q1), max(0.0, q3 - q2))

        # Too little history for a baseline and nothing else to show → a flat line tells the
        # user nothing, so project the average weekly net flow instead.
        if not events:
            weekly, estimate_days = _weekly_net_from_history(db, start)
            if weekly is not None:
                estimate_source = "spending_average"
                for i in range(1, horizon_days // 7 + 1):
                    events.append(
                        _event(
                            start + timedelta(days=7 * i),
                            "Typical week (from your recent spending)",
                            weekly,
                            "spending_estimate",
                            None,
                            estimated=True,
                        )
                    )

    events.sort(key=lambda e: (e["date"], e["estimated"], e["signed"]))

    # ── Running balance series (+ lighter/heavier range) ─────────────────────
    series = [{"date": start, "balance": start_balance}]
    balance = start_balance
    for event in events:
        balance += event["signed"]
        series.append({"date": event["date"], "balance": balance})
    if band_spread:
        lighter, heavier = band_spread
        for point in series:
            frac = _elapsed_period_fraction(point["date"], start, periods) if point is not series[0] else 0.0
            point["high"] = point["balance"] + lighter * frac
            point["low"] = point["balance"] - heavier * frac

    # ── Derived outputs ──────────────────────────────────────────────────────
    low_point = min(series, key=lambda p: (p["balance"], p["date"]))
    horizon_net = sum(e["signed"] for e in events)
    shortfall = _first_below(series, buffer, "balance")
    shortfall_risk = _first_below(series, buffer, "low") if band_spread and not shortfall["breached"] else None

    return {
        "horizon_days": horizon_days,
        "start_date": start,
        "end_date": end,
        "starting_balance": start_balance,
        "ledger_balance": ledger_balance,
        "balance_overridden": starting_balance is not None,
        "ending_balance": balance,
        "currency": currency,
        "buffer": buffer,
        "events": events,
        "series": series,
        "low_point": {"date": low_point["date"], "balance": low_point["balance"]},
        "horizon_net": horizon_net,
        "shortfall": shortfall,
        "shortfall_risk": shortfall_risk,
        "has_range": band_spread is not None,
        "periods": _period_summaries(events, periods, start, end, start_balance),
        "estimates": estimates,
        "estimate_source": estimate_source,
        "estimate_days": estimate_days,
        "history_periods": history_periods,
        "beyond_horizon": _beyond_horizon(db, end),
        "undated_payments": _undated_payments(db),
    }


# ── Helpers: periods & events ────────────────────────────────────────────────


def _periods_covering(start: date, end: date, day: int) -> list[tuple[str, date, date]]:
    """Fiscal periods (label, start, end) that overlap [start, end], in order."""
    label = current_period_label(start, day)
    out = []
    while True:
        p_start, p_end = fiscal_window(label, day)
        if p_start > end:
            return out
        out.append((label, p_start, p_end))
        label = shift_period_label(label, 1)


def _label_for(d: date, periods: list[tuple[str, date, date]]) -> str | None:
    for label, p_start, p_end in periods:
        if p_start <= d <= p_end:
            return label
    return None


def _type_value(t) -> str:
    return t.value if hasattr(t, "value") else str(t)


def _event(d, label, signed, source, entity_id, *, estimated=False, category_id=None) -> dict[str, Any]:
    return {
        "date": d,
        "label": label,
        "amount": abs(signed),
        "signed": signed,
        "source": source,
        "estimated": estimated,
        "entity_id": entity_id,
        "category_id": category_id,
    }


def _first_below(series, buffer: float, key: str) -> dict[str, Any]:
    for point in series:
        if point[key] < buffer:
            return {"breached": True, "date": point["date"], "balance": point[key]}
    return {"breached": False, "date": None, "balance": None}


def _elapsed_period_fraction(d: date, start: date, periods) -> float:
    """How many fiscal periods' worth of days lie between start and d (inclusive) —
    used to grow the lighter/heavier range as the forecast reaches further out."""
    total = 0.0
    for _, p_start, p_end in periods:
        lo = max(p_start, start)
        if d < lo:
            break
        hi = min(p_end, d)
        total += ((hi - lo).days + 1) / ((p_end - p_start).days + 1)
    return total


# ── Helpers: history baseline ────────────────────────────────────────────────


def _history_profiles(db: Session, day: int, cur_label: str, template_monthly_equiv):
    """Per (type, category) typical unscheduled amount per period from history.

    Returns (profiles, n_complete_periods, unscheduled_expense_total_per_period).
    """
    first_txn = db.query(func.min(Transaction.date)).filter(Transaction.deleted_at.is_(None)).scalar()
    if first_txn is None:
        return {}, 0, []
    windows = []
    for k in range(LOOKBACK_PERIODS, 0, -1):
        label = shift_period_label(cur_label, -k)
        p_start, p_end = fiscal_window(label, day)
        if first_txn <= p_start + timedelta(days=FIRST_PERIOD_GRACE_DAYS):
            windows.append((label, p_start, p_end))
    n = len(windows)
    if n < MIN_HISTORY_PERIODS:
        return {}, 0, []
    cur_start, _ = fiscal_window(cur_label, day)

    # Scheduled elsewhere → excluded from history: project payments (pending payments
    # are their own events) and savings maturities (bundle events).
    rows = (
        db.query(Transaction.date, Transaction.type, Transaction.category_id, Transaction.amount, Transaction.source)
        .filter(
            Transaction.deleted_at.is_(None),
            Transaction.date >= windows[0][1],
            Transaction.project_id.is_(None),
            ~((Transaction.type == TransactionType.INCOME) & Transaction.savings_bundle_id.isnot(None)),
        )
        .all()
    )

    # key → per-period [total, template_total, non-template txn count, offsets]
    hist: dict[tuple[str, int], list[list]] = defaultdict(lambda: [[0.0, 0.0, 0, []] for _ in range(n)])
    current: dict[tuple[str, int], list[float]] = defaultdict(lambda: [0.0, 0.0])  # total, template total
    for d, ttype, cat_id, amount, source in rows:
        key = (_type_value(ttype), cat_id)
        is_template = source == "template"
        if d >= cur_start:
            current[key][0] += float(amount)
            current[key][1] += float(amount) if is_template else 0.0
            continue
        for i, (_, p_start, p_end) in enumerate(windows):
            if p_start <= d <= p_end:
                bucket = hist[key][i]
                bucket[0] += float(amount)
                if is_template:
                    bucket[1] += float(amount)
                else:
                    bucket[2] += 1
                    bucket[3].append((d - p_start).days)
                break

    profiles: dict[tuple[str, int], dict[str, Any]] = {}
    expense_totals = [0.0] * n
    for key, buckets in hist.items():
        equiv = template_monthly_equiv.get(key, 0.0)
        unscheduled = [max(0.0, b[0] - max(b[1], equiv)) for b in buckets]
        if key[0] == TransactionType.EXPENSE.value:
            expense_totals = [a + b for a, b in zip(expense_totals, unscheduled)]
        typical = statistics.median(unscheduled)
        if typical <= 0:
            continue
        offsets = [o for b in buckets for o in b[3]]
        cur_total, cur_tmpl = current.get(key, (0.0, 0.0))
        profiles[key] = {
            "typical": typical,
            "lumpy": statistics.median(b[2] for b in buckets) <= LUMPY_MAX_TXNS and bool(offsets),
            "offset": int(statistics.median(offsets)) if offsets else 0,
            "spent_current": max(0.0, cur_total - cur_tmpl),
        }

    # A typical month always has *some* one-off (travel, gifts, a repair), just never in the
    # same category — so the per-category medians add up to less than a typical month.
    # The gap becomes its own estimate, spread over the period in proportion to time.
    irregular = statistics.median(expense_totals) - sum(
        p["typical"] for k, p in profiles.items() if k[0] == TransactionType.EXPENSE.value
    )
    if irregular > 0:
        profiles[IRREGULAR_KEY] = {"typical": irregular, "lumpy": False, "offset": 0, "prorate": True}
    return profiles, n, expense_totals


def _estimate_events(db, periods, start, end, profiles, budgets, scheduled_by_period):
    """Turn budgets + history profiles into estimated events and a per-category summary."""
    expense = TransactionType.EXPENSE.value
    keys = set(profiles) | {(expense, cat_id) for cat_id in budgets}
    if not keys:
        return [], []
    names = dict(db.query(Category.id, Category.name).filter(Category.id.in_({k[1] for k in keys} - {None})).all())
    names[None] = IRREGULAR_LABEL

    events: list[dict[str, Any]] = []
    daily: dict[tuple[date, str], float] = defaultdict(float)
    summary: dict[tuple[str, int], dict[str, Any]] = {}

    for key in sorted(keys, key=lambda k: (k[0], k[1] is None, names.get(k[1]) or "")):
        ttype, cat_id = key
        profile = profiles.get(key)
        budget = budgets.get(cat_id) if ttype == expense else None
        name = names.get(cat_id) or "Other"
        in_horizon = 0.0
        per_period = None

        for idx, (label, p_start, p_end) in enumerate(periods):
            is_current = idx == 0
            scheduled = scheduled_by_period.get((ttype, cat_id, label), 0.0)
            if budget is not None:
                per_period = float(budget["monthly_allocation"])
                spent = float(budget["this_month_spent"]) if is_current else 0.0
                remaining = per_period - spent - scheduled
            elif is_current and profile.get("prorate"):
                per_period = profile["typical"]
                remaining = per_period * ((p_end - start).days + 1) / ((p_end - p_start).days + 1)
            else:
                per_period = profile["typical"]
                remaining = per_period - (profile["spent_current"] if is_current else 0.0)
            if remaining <= 0:
                continue

            lo, hi = max(p_start, start), min(p_end, end)
            signed_sign = -1 if ttype == expense else 1
            if profile and profile["lumpy"]:
                d = min(p_start + timedelta(days=profile["offset"]), p_end)
                if d < start:
                    # Usual day already passed this period without it happening: spending is
                    # still likely (→ today); income is not counted on (conservative).
                    if ttype != expense:
                        continue
                    d = start
                if d > end:
                    continue
                events.append(
                    _event(
                        d,
                        name,
                        signed_sign * remaining,
                        "category_estimate",
                        cat_id,
                        estimated=True,
                        category_id=cat_id,
                    )
                )
                in_horizon += remaining
            else:
                per_day = remaining / ((p_end - lo).days + 1)
                for i in range((hi - lo).days + 1):
                    daily[(lo + timedelta(days=i), ttype)] += per_day
                in_horizon += per_day * ((hi - lo).days + 1)

        if in_horizon > 0:
            summary[key] = {
                "category_id": cat_id,
                "category_name": name,
                "type": ttype,
                "basis": "budget" if budget is not None else "history",
                "per_period": per_period,
                "in_horizon": in_horizon,
                "timing": _timing_text(key, profile),
            }

    for (d, ttype), amount in daily.items():
        if amount <= 0:
            continue
        is_expense = ttype == expense
        events.append(
            _event(
                d,
                EVERYDAY_SPENDING_LABEL if is_expense else OTHER_INCOME_LABEL,
                -amount if is_expense else amount,
                "everyday_estimate",
                None,
                estimated=True,
            )
        )
    estimates = sorted(summary.values(), key=lambda s: (s["type"] != expense, -s["in_horizon"]))
    return events, estimates


def _timing_text(key, profile) -> str:
    if key == IRREGULAR_KEY:
        return "one-offs like trips, gifts, repairs"
    if profile and profile["lumpy"]:
        return f"usually day {profile['offset'] + 1} of the period"
    return "spread out"


def _period_summaries(events, periods, start, end, start_balance) -> list[dict[str, Any]]:
    """Per fiscal period: scheduled vs estimated in/out and the balance it ends on."""
    out = []
    balance = start_balance
    i = 0
    for label, p_start, p_end in periods:
        lo, hi = max(p_start, start), min(p_end, end)
        row = {
            "label": label,
            "start": lo,
            "end": hi,
            "partial": lo != p_start or hi != p_end,
            "opening_balance": balance,
            "income_scheduled": 0.0,
            "income_estimated": 0.0,
            "outflow_scheduled": 0.0,
            "outflow_estimated": 0.0,
            "low_balance": balance,
        }
        while i < len(events) and events[i]["date"] <= hi:
            ev = events[i]
            bucket = ("income_" if ev["signed"] > 0 else "outflow_") + ("estimated" if ev["estimated"] else "scheduled")
            row[bucket] += abs(ev["signed"])
            balance += ev["signed"]
            row["low_balance"] = min(row["low_balance"], balance)
            i += 1
        row["net"] = balance - row["opening_balance"]
        row["closing_balance"] = balance
        out.append(row)
    return out


# ── Helpers: commitments outside the forecast ────────────────────────────────


def _pending_payments_query(db: Session):
    return (
        db.query(ProjectPayment)
        .options(joinedload(ProjectPayment.project))
        .join(FinancialProject, ProjectPayment.project_id == FinancialProject.id)
        .filter(ProjectPayment.status == PaymentStatus.PENDING, FinancialProject.deleted_at.is_(None))
    )


def _beyond_horizon(db: Session, end: date) -> list[dict[str, Any]]:
    """The next few dated project payments after the horizon, so big ones aren't a surprise."""
    rows = (
        _pending_payments_query(db)
        .filter(ProjectPayment.due_date > end)
        .order_by(ProjectPayment.due_date, ProjectPayment.id)
        .limit(BEYOND_HORIZON_LIMIT)
        .all()
    )
    return [{"date": p.due_date, "label": f"{p.project.name}: payment", "amount": float(p.amount)} for p in rows]


def _undated_payments(db: Session) -> list[dict[str, Any]]:
    """Pending project payments with no due date — owed, but invisible to the forecast."""
    rows = _pending_payments_query(db).filter(ProjectPayment.due_date.is_(None)).order_by(ProjectPayment.id).all()
    return [{"label": f"{p.project.name}: payment", "amount": float(p.amount), "entity_id": p.id} for p in rows]


def _warn_templates_without_next_run(db: Session) -> None:
    skipped = (
        db.query(func.count(TransactionTemplate.id))
        .filter(
            TransactionTemplate.is_active.is_(True),
            TransactionTemplate.cadence.isnot(None),
            TransactionTemplate.next_run_at.is_(None),
        )
        .scalar()
    )
    if skipped:
        log.warning(
            "forecast: %d active recurring template(s) skipped because next_run_at is NULL — they will "
            "not appear in the forecast until they are triggered at least once.",
            skipped,
        )


def _warn_undated_payments(db: Session) -> None:
    skipped = (
        db.query(func.count(ProjectPayment.id))
        .filter(ProjectPayment.status == PaymentStatus.PENDING, ProjectPayment.due_date.is_(None))
        .scalar()
    )
    if skipped:
        log.warning("forecast: %d PENDING project payment(s) skipped because due_date is NULL.", skipped)


def _weekly_net_from_history(db: Session, today: date) -> tuple[float | None, int]:
    """Average weekly net flow over the last SPENDING_LOOKBACK_DAYS (or since the first
    transaction, if that is more recent). None when there is under MIN_HISTORY_DAYS of history."""
    window_start = today - timedelta(days=SPENDING_LOOKBACK_DAYS)
    first = (
        db.query(func.min(Transaction.date))
        .filter(Transaction.deleted_at.is_(None), Transaction.date >= window_start, Transaction.date < today)
        .scalar()
    )
    if first is None:
        return None, 0
    days = (today - first).days
    if days < MIN_HISTORY_DAYS:
        return None, days
    totals = dict(
        db.query(Transaction.type, func.sum(Transaction.amount))
        .filter(Transaction.deleted_at.is_(None), Transaction.date >= first, Transaction.date < today)
        .group_by(Transaction.type)
        .all()
    )
    net = float(totals.get(TransactionType.INCOME) or 0) - float(totals.get(TransactionType.EXPENSE) or 0)
    return net / days * 7, days
