import html
import os
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.models.database import get_db, Category, SavingsBundle, SavingsStatus, TransactionType
from app.routers.fragments._helpers import render_fragment
from app.services.currency_format import CURRENCIES, DEFAULT_CURRENCY, inject_currency
from app.services.currency_format import register as register_currency_filters
from app.services.dashboard_layout import (
    NAV_ITEM_DESCRIPTIONS,
    NAV_ITEM_LABELS,
    NAV_PRESET_DESCRIPTIONS,
    NAV_PRESET_LABELS,
    NAV_PRESETS,
    PRESET_DESCRIPTIONS,
    PRESET_LABELS,
    PRESETS,
    SECTION_DESCRIPTIONS,
    SECTION_LABELS,
    TOGGLEABLE_NAV_ITEMS,
    TOGGLEABLE_SECTIONS,
    apply_dashboard_preset,
    apply_nav_preset,
    get_user_nav_items,
    get_user_sections,
    inject_nav_items,
    match_dashboard_preset,
    match_nav_preset,
    set_user_nav_items,
    set_user_sections,
)
from app.services.template_globals import register_template_globals
from app.services.sample_data_service import (
    SampleDataUnavailable,
    has_sample_data,
    load_sample_data,
    remove_sample_data,
)
from app.services.settings_service import (
    get_imap_credentials,
    get_setting,
    get_settings_bulk,
    same_imap_account,
    set_setting,
)
from app.services.vi_collation import vi_sort_key

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

register_currency_filters(templates.env)
templates.context_processors.append(inject_currency)
templates.context_processors.append(inject_nav_items)
# Make the global available to base.html when it lives inside this router's
# templates (the settings page renders base.html and uses the modal partial).
register_template_globals(templates.env)


def _layout_context(db: Session, user_id: int) -> dict:
    """Per-profile dashboard/nav toggle state for the two layout cards."""
    enabled_sections = get_user_sections(db, user_id)
    enabled_nav = get_user_nav_items(db, user_id)
    return {
        "dashboard_preset": match_dashboard_preset(enabled_sections) or "custom",
        "dashboard_presets": [
            {"key": key, "label": PRESET_LABELS[key], "description": PRESET_DESCRIPTIONS[key]} for key in PRESETS
        ],
        "dashboard_sections": [
            {
                "key": key,
                "label": SECTION_LABELS[key],
                "description": SECTION_DESCRIPTIONS[key],
                "enabled": key in enabled_sections,
            }
            for key in TOGGLEABLE_SECTIONS
        ],
        "nav_preset": match_nav_preset(enabled_nav) or "custom",
        "nav_presets": [
            {"key": key, "label": NAV_PRESET_LABELS[key], "description": NAV_PRESET_DESCRIPTIONS[key]}
            for key in NAV_PRESETS
        ],
        "nav_items": [
            {
                "key": key,
                "label": NAV_ITEM_LABELS[key],
                "description": NAV_ITEM_DESCRIPTIONS[key],
                "enabled": key in enabled_nav,
            }
            for key in TOGGLEABLE_NAV_ITEMS
        ],
    }


def _get_all_settings(db: Session, user_id: int) -> dict:
    savings_bundles = (
        db.query(SavingsBundle.id, SavingsBundle.name)
        .filter(SavingsBundle.status == SavingsStatus.ACTIVE, SavingsBundle.deleted_at.is_(None))
        .order_by(SavingsBundle.name)
        .all()
    )

    general = get_settings_bulk(
        db,
        {
            "savings_target_pct": "25",
            "fi_target_vnd": "",
            "baby_fund_bundle_id": "",
            "savings_deposit_category_id": "",
            "display_currency": DEFAULT_CURRENCY,
            "month_start_day": "1",
            "forecast_buffer": "0",
        },
    )

    email = get_settings_bulk(
        db,
        {
            "imap_host": os.getenv("IMAP_HOST", "imap.gmail.com"),
            "imap_user": os.getenv("IMAP_USER", ""),
            "imap_folder": os.getenv("IMAP_FOLDER", "INBOX"),
            "email_poll_interval": os.getenv("POLL_INTERVAL", "300"),
        },
    )

    telegram = get_settings_bulk(
        db,
        {
            "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
            "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
            "app_url": os.getenv("APP_URL", ""),
            "telegram_hide_amounts": os.getenv("TELEGRAM_HIDE_AMOUNTS", "false"),
            "telegram_budget_alerts_enabled": os.getenv("TELEGRAM_BUDGET_ALERTS_ENABLED", "true"),
        },
    )

    thresholds = get_settings_bulk(
        db,
        {
            "review_threshold": os.getenv("REVIEW_THRESHOLD", "0.95"),
            "anomaly_multiplier": os.getenv("ANOMALY_MULTIPLIER", "3.0"),
            "anomaly_min_samples": os.getenv("ANOMALY_MIN_SAMPLES", "3"),
            "stuck_timeout_min": os.getenv("STUCK_TIMEOUT_MIN", "30"),
            "max_retries": os.getenv("MAX_EMAIL_RETRIES", "3"),
        },
    )

    expense_categories = sorted(
        db.query(Category.id, Category.name)
        .filter(
            Category.type == TransactionType.EXPENSE,
            Category.is_active == True,
        )
        .all(),
        key=lambda c: vi_sort_key(c.name),
    )

    return {
        **general,
        **email,
        **telegram,
        **thresholds,
        "savings_bundles": [{"id": r.id, "name": r.name} for r in savings_bundles],
        "expense_categories": [{"id": r.id, "name": r.name} for r in expense_categories],
        "currencies": [{"code": code, "label": cfg["label"]} for code, cfg in CURRENCIES.items()],
        **_layout_context(db, user_id),
        "sample_data_loaded": has_sample_data(db),
        # masks: show placeholder bullet if a secret is already set
        "imap_password_set": bool(get_imap_credentials(db)[2]),
        "telegram_bot_token_set": bool(telegram["telegram_bot_token"]),
    }


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request, db: Session = Depends(get_db)):
    from app.services.fiscal_period import get_month_start_day, suggest_salary_day

    context = {"active_menu": "settings", **_get_all_settings(db, request.state.user.id)}

    month_start_day = get_month_start_day(db)
    suggested_day = suggest_salary_day(db)
    if suggested_day == month_start_day:
        suggested_day = None
    context["month_start_day"] = month_start_day
    context["suggested_day"] = suggested_day
    if suggested_day:
        context["suggested_day_label"] = f"{suggested_day}{_ordinal_suffix(suggested_day)}"

    return templates.TemplateResponse(request, "settings/settings.html", context)


@router.post("/general")
async def save_general(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    currency = str(form.get("display_currency", "")).strip().upper()
    if currency in CURRENCIES:
        set_setting(db, "display_currency", currency)
    return render_fragment(request, "settings/_saved.html", {}, toast="General settings saved")


@router.post("/forecast-buffer")
async def save_forecast_buffer(request: Request, db: Session = Depends(get_db)):
    from app.services.dashboard_service import invalidate_dashboard_cache

    form = await request.form()
    try:
        value = float(str(form.get("forecast_buffer", "")).strip())
    except ValueError:
        raise HTTPException(400, "forecast_buffer must be a number")
    if value < 0:
        raise HTTPException(400, "forecast_buffer must be non-negative")

    if value == int(value):
        value_str = str(int(value))
    else:
        value_str = str(value)

    set_setting(db, "forecast_buffer", value_str)
    invalidate_dashboard_cache(db)
    return render_fragment(request, "settings/_saved.html", {}, toast="Cash buffer saved")


@router.post("/dashboard-goals")
async def save_dashboard_goals(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    for key in ("savings_target_pct", "fi_target_vnd", "baby_fund_bundle_id"):
        if key in form:
            set_setting(db, key, str(form[key]).strip())
    return render_fragment(request, "settings/_saved.html", {}, toast="Dashboard goals saved")


def _ordinal_suffix(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def _last_day_of_prev_month(today: date) -> int:
    import calendar

    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return calendar.monthrange(y, m)[1]


@router.post("/pay-cycle")
async def save_pay_cycle(request: Request, db: Session = Depends(get_db)):
    from app.services.dashboard_service import invalidate_dashboard_cache
    from app.services.fiscal_period import (
        MAX_DAY,
        MIN_DAY,
        current_period_label,
        fiscal_window,
        get_month_start_day,
    )

    old_day = get_month_start_day(db)

    form = await request.form()
    raw = str(form.get("month_start_day", "1")).strip()
    try:
        day = int(raw)
    except ValueError:
        msg = f"Pay-cycle day must be an integer between {MIN_DAY} and {MAX_DAY}, got {raw!r}."
        return HTMLResponse(
            f"<div class='text-red-600'>{html.escape(msg)}</div>",
            status_code=400,
        )
    if not (MIN_DAY <= day <= MAX_DAY):
        return HTMLResponse(
            f"<div class='text-red-600'>Pay-cycle day must be between {MIN_DAY} and {MAX_DAY}, got {day}.</div>",
            status_code=400,
        )
    set_setting(db, "month_start_day", str(day))
    invalidate_dashboard_cache(db)

    changed = day != old_day
    context = {"changed": changed}
    if changed:
        today = date.today()
        label = current_period_label(today, day)
        start, end = fiscal_window(label, day)
        prev_day = day - 1 if day > 1 else _last_day_of_prev_month(today)
        context.update(
            day=day,
            day_suffix=_ordinal_suffix(day),
            prev_day=prev_day,
            prev_day_suffix=_ordinal_suffix(prev_day),
            window_start=start.strftime("%b %d"),
            window_end=end.strftime("%b %d, %Y"),
        )

    return render_fragment(
        request,
        "settings/_pay_cycle_saved.html",
        context,
        toast="Pay cycle saved",
    )


@router.post("/dashboard")
async def save_dashboard(request: Request, db: Session = Depends(get_db)):
    """Per-profile dashboard sections: a preset quick-apply button submits
    `preset=<key>`; the Save button submits the `sections` checkbox list."""
    form = await request.form()
    user_id = request.state.user.id
    preset = str(form.get("preset", "")).strip()
    if preset in PRESETS:
        apply_dashboard_preset(db, user_id, preset)
        toast = f"Dashboard layout set to {PRESET_LABELS[preset]}"
    else:
        set_user_sections(db, user_id, form.getlist("sections"))
        toast = "Dashboard layout saved"
    return render_fragment(request, "settings/_dashboard_layout_card.html", _layout_context(db, user_id), toast=toast)


@router.post("/navigation")
async def save_navigation(request: Request, db: Session = Depends(get_db)):
    """Per-profile nav items: preset quick-apply or `nav_items` checkbox list."""
    form = await request.form()
    user_id = request.state.user.id
    preset = str(form.get("preset", "")).strip()
    if preset in NAV_PRESETS:
        apply_nav_preset(db, user_id, preset)
        toast = f"Navigation menu set to {NAV_PRESET_LABELS[preset]}"
    else:
        set_user_nav_items(db, user_id, form.getlist("nav_items"))
        toast = "Navigation menu saved"
    return render_fragment(request, "settings/_navigation_card.html", _layout_context(db, user_id), toast=toast)


@router.post("/sample-data/load")
def load_sample_data_route(request: Request, db: Session = Depends(get_db)):
    from app.services.dashboard_service import invalidate_dashboard_cache

    try:
        count = load_sample_data(db)
    except SampleDataUnavailable as exc:
        return render_fragment(
            request,
            "settings/_sample_data_card.html",
            {"sample_data_loaded": False},
            toast=str(exc),
            toast_type="error",
        )
    if count:
        invalidate_dashboard_cache(db)
    toast = (
        f"Loaded {count} sample records — explore the dashboard, then remove them anytime from here."
        if count
        else "Sample data is already loaded."
    )
    return render_fragment(request, "settings/_sample_data_card.html", {"sample_data_loaded": True}, toast=toast)


@router.post("/sample-data/remove")
def remove_sample_data_route(request: Request, db: Session = Depends(get_db)):
    from app.services.dashboard_service import invalidate_dashboard_cache

    removed = remove_sample_data(db)
    if removed:
        invalidate_dashboard_cache(db)
    toast = f"Removed {removed} sample records." if removed else "No sample data to remove."
    return render_fragment(request, "settings/_sample_data_card.html", {"sample_data_loaded": False}, toast=toast)


@router.post("/email")
async def save_email(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    keys = ("imap_host", "imap_user", "imap_folder", "email_poll_interval")
    values = {key: str(form[key]).strip() for key in keys if key in form}
    new_pw = str(form.get("imap_password", "")).strip()

    host, user, old_pw = get_imap_credentials(db)
    new_account = (
        values.get("imap_host", host) or os.getenv("IMAP_HOST") or "imap.gmail.com",
        values.get("imap_user", user) or os.getenv("IMAP_USER", ""),
    )
    account_changed = not same_imap_account((host, user), new_account)
    # Removed before the new host/user is written, so the two are never paired.
    if account_changed and get_setting(db, "imap_password"):
        set_setting(db, "imap_password", "")

    for key, value in values.items():
        set_setting(db, key, value)
    if new_pw:
        set_setting(db, "imap_password", new_pw)

    if account_changed and old_pw and not get_imap_credentials(db)[2]:
        return render_fragment(
            request,
            "settings/_saved.html",
            {},
            toast="Email settings saved. The mail account changed, so enter the app password again.",
            toast_type="error",
        )
    return render_fragment(request, "settings/_saved.html", {}, toast="Email settings saved")


@router.post("/telegram")
async def save_telegram(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    chat_id = str(form.get("telegram_chat_id", "")).strip()
    if chat_id:
        set_setting(db, "telegram_chat_id", chat_id)
    new_token = str(form.get("telegram_bot_token", "")).strip()
    if new_token:
        set_setting(db, "telegram_bot_token", new_token)
    if "app_url" in form:
        set_setting(db, "app_url", str(form.get("app_url", "")).strip())
    set_setting(db, "telegram_hide_amounts", "true" if form.get("telegram_hide_amounts") else "false")
    set_setting(db, "telegram_budget_alerts_enabled", "true" if form.get("telegram_budget_alerts_enabled") else "false")
    return render_fragment(request, "settings/_saved.html", {}, toast="Telegram settings saved")


@router.post("/telegram/test")
async def test_telegram(request: Request, db: Session = Depends(get_db)):
    from app.notify import telegram as _tg

    ok = _tg.send_message("✅ Carange test message — Telegram is configured correctly.", db)
    if ok:
        return render_fragment(request, "settings/_saved.html", {}, toast="Test message sent!")
    return render_fragment(
        request,
        "settings/_saved.html",
        {},
        toast="Failed to send — check bot token and chat ID",
        toast_type="error",
    )


@router.get("/integrations/health", response_class=HTMLResponse)
def integrations_health(request: Request, db: Session = Depends(get_db)):
    from app.services.integration_health import get_integration_health

    return render_fragment(request, "settings/_integration_health.html", {"integrations": get_integration_health(db)})


@router.get("/integrations/alert", response_class=HTMLResponse)
def integrations_alert(request: Request, db: Session = Depends(get_db)):
    """Sidebar chip — empty unless an integration has been failing for a day."""
    from app.services.integration_health import any_integration_failing

    failing = any_integration_failing(db)
    response = render_fragment(request, "settings/_integration_alert.html", {"failing": failing})
    response.headers["Cache-Control"] = "private, max-age=60"
    return response


@router.post("/email/test")
def test_email_connection(request: Request, db: Session = Depends(get_db)):
    from app.services.integration_health import check_imap_login

    ok, message = check_imap_login(db)
    return render_fragment(request, "settings/_saved.html", {}, toast=message, toast_type="success" if ok else "error")


@router.post("/thresholds")
async def save_thresholds(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    keys = ("review_threshold", "anomaly_multiplier", "anomaly_min_samples", "stuck_timeout_min", "max_retries")
    for key in keys:
        if key in form:
            set_setting(db, key, str(form[key]).strip())
    return render_fragment(request, "settings/_saved.html", {}, toast="Threshold settings saved")


@router.post("/savings-deposit-category")
async def save_savings_deposit_category(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    value = str(form.get("savings_deposit_category_id", "")).strip()
    set_setting(db, "savings_deposit_category_id", value)
    return render_fragment(request, "settings/_saved.html", {}, toast="Savings defaults saved")
