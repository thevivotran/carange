from datetime import date, timedelta

from app.models.database import (
    BudgetAllocation,
    FinancialProject,
    PaymentStatus,
    ProjectPayment,
    ProjectStatus,
    ProjectType,
    SavingsBundle,
    SavingsStatus,
    SavingsType,
    TransactionTemplate,
    TransactionType,
)
from app.services.fiscal_period import current_period_label, get_month_start_day
from app.services.forecast_service import build_forecast
from app.services.settings_service import set_setting


def test_empty_db_no_events_single_series_point(db_session):
    result = build_forecast(db_session, horizon_days=90)

    assert result["events"] == []
    assert len(result["series"]) == 1
    assert result["series"][0]["date"] == date.today()
    assert result["series"][0]["balance"] == result["starting_balance"]
    assert result["horizon_net"] == 0
    assert result["shortfall"]["breached"] is False


def test_template_projects_n_occurrences(db_session, expense_cat):
    today = date.today()
    tmpl = TransactionTemplate(
        name="Rent",
        amount=1_000_000,
        type=TransactionType.EXPENSE,
        category_id=expense_cat.id,
        is_active=True,
        cadence="monthly",
        next_run_at=today,
    )
    db_session.add(tmpl)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    tmpl_events = [e for e in result["events"] if e["source"] == "template"]
    # monthly cadence starting today over a 90-day horizon -> 4 occurrences
    # (day 0, +1mo, +2mo, +3mo all <= 90 days roughly)
    assert len(tmpl_events) >= 3
    for e in tmpl_events:
        assert e["signed"] == -1_000_000.0
        assert e["amount"] == 1_000_000.0
        assert e["entity_id"] == tmpl.id
        assert e["estimated"] is False


def test_income_template_is_positive(db_session, income_cat):
    today = date.today()
    tmpl = TransactionTemplate(
        name="Salary",
        amount=20_000_000,
        type=TransactionType.INCOME,
        category_id=income_cat.id,
        is_active=True,
        cadence="monthly",
        next_run_at=today,
    )
    db_session.add(tmpl)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=10)

    tmpl_events = [e for e in result["events"] if e["source"] == "template"]
    assert len(tmpl_events) == 1
    assert tmpl_events[0]["signed"] == 20_000_000.0


def test_pending_payment_in_window_is_negative_event(db_session):
    today = date.today()
    project = FinancialProject(
        name="Apartment",
        type=ProjectType.REAL_ESTATE,
        status=ProjectStatus.IN_PROGRESS,
        target_amount=1_000_000_000,
    )
    db_session.add(project)
    db_session.commit()

    payment = ProjectPayment(
        project_id=project.id,
        due_date=today + timedelta(days=10),
        amount=50_000_000,
        status=PaymentStatus.PENDING,
    )
    db_session.add(payment)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    pay_events = [e for e in result["events"] if e["source"] == "project_payment"]
    assert len(pay_events) == 1
    assert pay_events[0]["signed"] == -50_000_000.0
    assert pay_events[0]["label"] == "Apartment: payment"
    assert pay_events[0]["entity_id"] == payment.id
    assert pay_events[0]["date"] == today + timedelta(days=10)


def test_paid_payment_not_included(db_session):
    today = date.today()
    project = FinancialProject(
        name="Apartment",
        type=ProjectType.REAL_ESTATE,
        status=ProjectStatus.IN_PROGRESS,
        target_amount=1_000_000_000,
    )
    db_session.add(project)
    db_session.commit()

    payment = ProjectPayment(
        project_id=project.id,
        due_date=today + timedelta(days=10),
        amount=50_000_000,
        status=PaymentStatus.PAID,
    )
    db_session.add(payment)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    pay_events = [e for e in result["events"] if e["source"] == "project_payment"]
    assert pay_events == []


def test_savings_maturity_is_positive_event(db_session):
    today = date.today()
    bundle = SavingsBundle(
        name="Term Deposit",
        bank_name="VCB",
        type=SavingsType.FIXED_DEPOSIT,
        initial_deposit=10_000_000,
        current_amount=10_000_000,
        future_amount=10_500_000,
        interest_rate=5.0,
        start_date=today - timedelta(days=30),
        maturity_date=today + timedelta(days=20),
        status=SavingsStatus.ACTIVE,
    )
    db_session.add(bundle)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    mat_events = [e for e in result["events"] if e["source"] == "savings_maturity"]
    assert len(mat_events) == 1
    assert mat_events[0]["signed"] == 10_500_000.0
    assert mat_events[0]["label"] == "Term Deposit matures"
    assert mat_events[0]["entity_id"] == bundle.id


def test_low_point_detection(db_session):
    today = date.today()
    project = FinancialProject(
        name="Apartment",
        type=ProjectType.REAL_ESTATE,
        status=ProjectStatus.IN_PROGRESS,
        target_amount=1_000_000_000,
    )
    db_session.add(project)
    db_session.commit()

    payment = ProjectPayment(
        project_id=project.id,
        due_date=today + timedelta(days=5),
        amount=99_999_999_999,
        status=PaymentStatus.PENDING,
    )
    db_session.add(payment)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    low_point = result["low_point"]
    assert low_point["date"] == today + timedelta(days=5)
    assert low_point["balance"] == result["starting_balance"] - 99_999_999_999.0


def test_shortfall_true_when_balance_dips_below_buffer(db_session):
    today = date.today()
    set_setting(db_session, "forecast_buffer", "0")

    project = FinancialProject(
        name="Apartment",
        type=ProjectType.REAL_ESTATE,
        status=ProjectStatus.IN_PROGRESS,
        target_amount=1_000_000_000,
    )
    db_session.add(project)
    db_session.commit()

    payment = ProjectPayment(
        project_id=project.id,
        due_date=today + timedelta(days=5),
        amount=99_999_999_999,
        status=PaymentStatus.PENDING,
    )
    db_session.add(payment)
    db_session.commit()

    result = build_forecast(db_session, horizon_days=90)

    assert result["buffer"] == 0.0
    assert result["shortfall"]["breached"] is True
    assert result["shortfall"]["date"] == today + timedelta(days=5)


def test_boundary_event_on_end_included_one_day_past_excluded(db_session):
    today = date.today()
    horizon_days = 30
    end = today + timedelta(days=horizon_days)

    project = FinancialProject(
        name="Apartment",
        type=ProjectType.REAL_ESTATE,
        status=ProjectStatus.IN_PROGRESS,
        target_amount=1_000_000_000,
    )
    db_session.add(project)
    db_session.commit()

    on_end = ProjectPayment(
        project_id=project.id,
        due_date=end,
        amount=1_000_000,
        status=PaymentStatus.PENDING,
    )
    past_end = ProjectPayment(
        project_id=project.id,
        due_date=end + timedelta(days=1),
        amount=2_000_000,
        status=PaymentStatus.PENDING,
    )
    db_session.add_all([on_end, past_end])
    db_session.commit()

    result = build_forecast(db_session, horizon_days=horizon_days)

    pay_dates = {e["date"] for e in result["events"] if e["source"] == "project_payment"}
    assert end in pay_dates
    assert (end + timedelta(days=1)) not in pay_dates


def test_budget_headroom_estimate_events(db_session, expense_cat):
    day = get_month_start_day(db_session)
    label = current_period_label(date.today(), day)

    allocation = BudgetAllocation(
        category_id=expense_cat.id,
        year_month=label,
        amount=1_000_000,
    )
    db_session.add(allocation)
    db_session.commit()

    with_estimate = build_forecast(db_session, horizon_days=90, include_estimates=True)
    without_estimate = build_forecast(db_session, horizon_days=90, include_estimates=False)

    estimate_events = [e for e in with_estimate["events"] if e["source"] == "everyday_estimate"]
    assert len(estimate_events) >= 1
    assert all(e["estimated"] is True for e in estimate_events)
    assert with_estimate["estimate_source"] == "budget"
    [row] = with_estimate["estimates"]
    assert row["category_id"] == expense_cat.id
    assert row["basis"] == "budget"
    assert row["per_period"] == 1_000_000

    assert without_estimate["events"] == []
    assert with_estimate["low_point"]["balance"] <= without_estimate["low_point"]["balance"]


def test_spending_estimate_when_nothing_scheduled(db_session):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.models.database import Category, Transaction, TransactionType
    from app.services.forecast_service import build_forecast

    cat = Category(name="EstFood", type=TransactionType.EXPENSE, color="#111111", icon="x")
    db_session.add(cat)
    db_session.commit()
    today = date.today()
    for d in (30, 20, 10):
        db_session.add(
            Transaction(
                date=today - timedelta(days=d),
                amount=Decimal(700_000),
                type=TransactionType.EXPENSE,
                category_id=cat.id,
            )
        )
    db_session.commit()
    f = build_forecast(db_session, horizon_days=28)
    assert f["estimate_source"] == "spending_average"
    assert f["estimate_days"] == 30
    assert [e["source"] for e in f["events"]] == ["spending_estimate"] * 4
    assert f["events"][0]["signed"] == -2_100_000 / 30 * 7


def test_no_spending_estimate_without_enough_history(db_session):
    from app.services.forecast_service import build_forecast

    f = build_forecast(db_session, horizon_days=28)
    assert f["estimate_source"] is None


# ── History baseline ──────────────────────────────────────────────────────────

from decimal import Decimal  # noqa: E402

from app.models.database import Category, Transaction  # noqa: E402
from app.services.fiscal_period import fiscal_window, shift_period_label  # noqa: E402


def _past_period_starts(db_session, n):
    """Start dates of the n complete fiscal periods before the current one, oldest first."""
    day = get_month_start_day(db_session)
    label = current_period_label(date.today(), day)
    return [fiscal_window(shift_period_label(label, -k), day)[0] for k in range(n, 0, -1)]


def _add_tx(db_session, d, amount, cat, ttype=TransactionType.EXPENSE, source="manual"):
    db_session.add(Transaction(date=d, amount=Decimal(amount), type=ttype, category_id=cat.id, source=source))


def test_history_baseline_projects_typical_spend_into_future_months(db_session, expense_cat):
    # Groceries: 3 shops a month, 1M each → typical 3M per period.
    for p_start in _past_period_starts(db_session, 3):
        for offset in (2, 10, 20):
            _add_tx(db_session, p_start + timedelta(days=offset), 1_000_000, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=90)

    assert f["estimate_source"] == "history"
    assert f["history_periods"] == 3
    [row] = f["estimates"]
    assert row["basis"] == "history"
    assert row["per_period"] == 3_000_000
    assert row["timing"] == "spread out"
    # Every full future period carries the whole typical amount.
    for p in f["periods"][1:]:
        if not p["partial"]:
            assert abs(p["outflow_estimated"] - 3_000_000) < 1
    # No spend yet this period → the remaining current period still gets estimated spend.
    assert f["periods"][0]["outflow_estimated"] > 0


def test_history_baseline_does_not_double_count_templates(db_session, expense_cat):
    """Template-generated rows and the template's monthly amount are stripped from history."""
    starts = _past_period_starts(db_session, 3)
    for p_start in starts:
        _add_tx(db_session, p_start + timedelta(days=1), 2_000_000, expense_cat, source="template")
        _add_tx(db_session, p_start + timedelta(days=5), 300_000, expense_cat)
        _add_tx(db_session, p_start + timedelta(days=15), 200_000, expense_cat)
    db_session.add(
        TransactionTemplate(
            name="Rent",
            amount=2_000_000,
            type=TransactionType.EXPENSE,
            category_id=expense_cat.id,
            is_active=True,
            cadence="monthly",
            next_run_at=date.today() + timedelta(days=3),
        )
    )
    db_session.commit()

    f = build_forecast(db_session, horizon_days=60)

    [row] = f["estimates"]
    assert row["per_period"] == 500_000


def test_once_a_month_category_lands_on_its_usual_day(db_session, expense_cat):
    for p_start in _past_period_starts(db_session, 3):
        _add_tx(db_session, p_start + timedelta(days=4), 5_000_000, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=120)

    lumps = [e for e in f["events"] if e["source"] == "category_estimate"]
    assert lumps, "expected the monthly transfer to be placed as single events"
    assert all(e["signed"] == -5_000_000 for e in lumps)
    day = get_month_start_day(db_session)
    for e in lumps:
        p_start = fiscal_window(current_period_label(e["date"], day), day)[0]
        # On its usual day — or today, when that day already passed this period without it.
        assert e["date"] == p_start + timedelta(days=4) or e["date"] == date.today()
    assert f["estimates"][0]["timing"] == "usually day 5 of the period"


def test_one_off_month_does_not_become_a_monthly_estimate(db_session, expense_cat):
    travel = Category(name="Travel", type=TransactionType.EXPENSE, color="#000000", icon="x")
    db_session.add(travel)
    db_session.commit()
    starts = _past_period_starts(db_session, 3)
    for p_start in starts:
        _add_tx(db_session, p_start + timedelta(days=3), 1_000_000, expense_cat)
    _add_tx(db_session, starts[0] + timedelta(days=8), 30_000_000, travel)  # one trip
    db_session.commit()

    f = build_forecast(db_session, horizon_days=60)

    names = {r["category_name"] for r in f["estimates"]}
    assert "Travel" not in names
    assert "Irregular spending" not in names  # the median month had no one-off


def test_irregular_gap_covers_one_offs_spread_across_categories(db_session, expense_cat):
    """A different one-off category each month: no single category's median catches it,
    but a typical month still has one — that gap becomes 'Irregular spending'."""
    cats = []
    for i in range(3):
        c = Category(name=f"OneOff{i}", type=TransactionType.EXPENSE, color="#000000", icon="x")
        db_session.add(c)
        cats.append(c)
    db_session.commit()
    for p_start, c in zip(_past_period_starts(db_session, 3), cats):
        _add_tx(db_session, p_start + timedelta(days=3), 1_000_000, expense_cat)
        _add_tx(db_session, p_start + timedelta(days=9), 4_000_000, c)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=60)

    rows = {r["category_name"]: r for r in f["estimates"]}
    assert rows["Irregular spending"]["per_period"] == 4_000_000
    assert rows[expense_cat.name]["per_period"] == 1_000_000


def test_range_band_brackets_the_balance(db_session, expense_cat):
    for p_start, amount in zip(_past_period_starts(db_session, 4), (1_000_000, 2_000_000, 3_000_000, 6_000_000)):
        _add_tx(db_session, p_start + timedelta(days=2), amount / 2, expense_cat)
        _add_tx(db_session, p_start + timedelta(days=12), amount / 2, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=90)

    assert f["has_range"] is True
    assert f["series"][0]["low"] == f["series"][0]["high"] == f["starting_balance"]
    last = f["series"][-1]
    assert last["low"] < last["balance"] < last["high"]


def test_no_history_baseline_with_under_two_complete_periods(db_session, expense_cat):
    p_start = _past_period_starts(db_session, 1)[0]
    _add_tx(db_session, p_start + timedelta(days=1), 1_000_000, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=60)

    assert f["history_periods"] == 0
    assert not [e for e in f["events"] if e["source"] in ("everyday_estimate", "category_estimate")]


# ── Periods, balance override, commitments ────────────────────────────────────


def test_period_summaries_reconcile_with_series(db_session, expense_cat, income_cat):
    today = date.today()
    for name, ttype, cat, amount in (
        ("Salary", TransactionType.INCOME, income_cat, 10_000_000),
        ("Rent", TransactionType.EXPENSE, expense_cat, 4_000_000),
    ):
        db_session.add(
            TransactionTemplate(
                name=name,
                amount=amount,
                type=ttype,
                category_id=cat.id,
                is_active=True,
                cadence="monthly",
                next_run_at=today + timedelta(days=5),
            )
        )
    for p_start in _past_period_starts(db_session, 3):
        _add_tx(db_session, p_start + timedelta(days=6), 1_000_000, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=90)

    periods = f["periods"]
    assert periods[0]["start"] == today and periods[-1]["end"] == f["end_date"]
    assert abs(sum(p["net"] for p in periods) - f["horizon_net"]) < 1
    assert abs(periods[-1]["closing_balance"] - f["ending_balance"]) < 1
    assert abs(f["ending_balance"] - f["series"][-1]["balance"]) < 1
    for a, b in zip(periods, periods[1:]):
        assert a["closing_balance"] == b["opening_balance"]
    assert sum(p["income_scheduled"] for p in periods) >= 20_000_000


def test_starting_balance_override(db_session, expense_cat):
    _add_tx(db_session, date.today() - timedelta(days=1), 3_000_000, expense_cat)
    db_session.commit()

    f = build_forecast(db_session, horizon_days=30, starting_balance=50_000_000)

    assert f["ledger_balance"] == -3_000_000
    assert f["starting_balance"] == 50_000_000
    assert f["balance_overridden"] is True
    assert f["series"][0]["balance"] == 50_000_000
    assert f["shortfall"]["breached"] is False


def _project(db_session):
    project = FinancialProject(
        name="House", type=ProjectType.REAL_ESTATE, status=ProjectStatus.IN_PROGRESS, target_amount=1
    )
    db_session.add(project)
    db_session.commit()
    return project


def test_overdue_pending_payment_lands_today(db_session):
    project = _project(db_session)
    due = date.today() - timedelta(days=5)
    db_session.add(ProjectPayment(project_id=project.id, due_date=due, amount=7_000_000, status=PaymentStatus.PENDING))
    db_session.commit()

    f = build_forecast(db_session, horizon_days=30)

    [ev] = [e for e in f["events"] if e["source"] == "project_payment"]
    assert ev["date"] == date.today()
    assert ev["overdue_since"] == due
    assert ev["signed"] == -7_000_000


def test_commitments_beyond_horizon_and_undated_are_reported(db_session):
    project = _project(db_session)
    today = date.today()
    for days, amount in ((200, 1_000_000), (100, 2_000_000), (400, 3_000_000), (500, 4_000_000)):
        db_session.add(
            ProjectPayment(
                project_id=project.id,
                due_date=today + timedelta(days=days),
                amount=amount,
                status=PaymentStatus.PENDING,
            )
        )
    db_session.add(ProjectPayment(project_id=project.id, due_date=None, amount=9_000_000, status=PaymentStatus.PENDING))
    db_session.commit()

    f = build_forecast(db_session, horizon_days=30)

    assert [p["amount"] for p in f["beyond_horizon"]] == [2_000_000, 1_000_000, 3_000_000]
    assert [p["amount"] for p in f["undated_payments"]] == [9_000_000]
