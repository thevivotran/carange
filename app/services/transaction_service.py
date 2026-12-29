"""Transaction domain business logic."""

import csv
import logging
import io
import math
import os
import random
import re
import threading
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.database import (
    AuditField,
    Category,
    FinancialProject,
    PaymentStatus,
    ProjectPayment,
    SavingsBundle,
    SavingsStatus,
    Transaction,
    TransactionAuditLog,
    TransactionType,
)
from app.models.schemas import SavingsBundleCreate, TransactionCreate
from app.services.fiscal_period import fiscal_window_ym, get_month_start_day
from app.services.rules_service import apply_rules
from app.services.template_globals import invalidate_active_categories_cache
from app.services.savings_service import find_existing_savings_bundle as _find_existing_savings_bundle

log = logging.getLogger("app.transaction_service")

_KHAC_NAME_MAP = {"income": "Thu nhập khác", "expense": "Chi phí khác"}
_AUDIT_FIELDS = list(AuditField)

# Shared with ingest_service._is_anomaly (ingest-time review flag) and reused
# here as a reporting-time outlier filter — same thresholds, same env vars.
ANOMALY_MULTIPLIER = float(os.getenv("ANOMALY_MULTIPLIER", "3.0"))
ANOMALY_MIN_SAMPLES = int(os.getenv("ANOMALY_MIN_SAMPLES", "3"))
ANOMALY_WINDOW_DAYS = int(os.getenv("ANOMALY_WINDOW_DAYS", "90"))


def is_statistical_outlier(
    db: Session,
    category_id: int,
    tx_type: TransactionType,
    amount: float,
    as_of_date: date,
    exclude_tx_id: int | None = None,
) -> bool:
    """True if amount exceeds ANOMALY_MULTIPLIER x the category's trailing
    ANOMALY_WINDOW_DAYS-day average (requires >=ANOMALY_MIN_SAMPLES prior transactions).

    The baseline only looks at transactions strictly before as_of_date, so a
    transaction never inflates its own baseline. exclude_tx_id additionally
    excludes a specific row (e.g. the transaction under evaluation, if it has
    already been flushed with the same date).
    """
    cutoff = as_of_date - timedelta(days=ANOMALY_WINDOW_DAYS)
    query = db.query(
        func.count(Transaction.id).label("n"),
        func.avg(Transaction.amount).label("avg"),
    ).filter(
        Transaction.category_id == category_id,
        Transaction.type == tx_type,
        Transaction.date >= cutoff,
        Transaction.date < as_of_date,
        Transaction.deleted_at.is_(None),
    )
    if exclude_tx_id is not None:
        query = query.filter(Transaction.id != exclude_tx_id)
    row = query.first()
    if not row or row.n < ANOMALY_MIN_SAMPLES or not row.avg:
        return False
    return float(amount) > float(row.avg) * ANOMALY_MULTIPLIER


def check_duplicate(
    db: Session,
    trans_date: date,
    amount: float,
    trans_type: TransactionType,
    category_id: int,
    window_days: int = 1,
    savings_bundle_id: int | None = None,
) -> list[Transaction]:
    """Return up to 5 active transactions matching the given criteria within ±window_days.

    When ``savings_bundle_id`` is provided, the duplicate check widens the date
    window (7 days) because the user often retroactively enters deposits on the
    bank-statement date while the bundle's start_date is the actual deposit
    date — a tight 1-day window misses legitimate but offset duplicates. The
    bundle_id link makes the match unambiguous so we don't false-positive on
    unrelated same-amount transactions.
    """
    effective_window = window_days
    if savings_bundle_id is not None:
        effective_window = max(window_days, 7)

    query = db.query(Transaction).filter(
        Transaction.date >= trans_date - timedelta(days=effective_window),
        Transaction.date <= trans_date + timedelta(days=effective_window),
        Transaction.amount == amount,
        Transaction.type == trans_type,
        Transaction.category_id == category_id,
        Transaction.deleted_at.is_(None),
    )
    if savings_bundle_id is not None:
        query = query.filter(Transaction.savings_bundle_id == savings_bundle_id)
    return query.limit(5).all()


def write_audit_log(
    db: Session,
    transaction_id: int,
    before: dict,
    transaction: Transaction,
    now: datetime,
) -> None:
    """Write audit log entries for every field that changed between before and after."""
    for field in _AUDIT_FIELDS:
        old = before.get(field)
        new = getattr(transaction, field.value)
        if old != new:
            db.add(
                TransactionAuditLog(
                    transaction_id=transaction_id,
                    changed_at=now,
                    field_name=field,
                    old_value=str(old) if old is not None else None,
                    new_value=str(new) if new is not None else None,
                )
            )


def snapshot_audit_fields(transaction: Transaction) -> dict:
    """Capture current values of all audited fields."""
    return {f: getattr(transaction, f.value) for f in _AUDIT_FIELDS}


def get_or_create_category(
    db: Session,
    category_name: str,
    trans_type: TransactionType,
    cache: dict[tuple[str, TransactionType], Category] | None = None,
) -> Category:
    """Return an existing category by name+type, or create one with a random colour.

    Concurrent-safe: catches IntegrityError on flush (e.g. a unique index added
    later) and re-fetches the now-existing row.

    An optional ``cache`` dict (keyed by ``(name, type)``) lets bulk-import loops
    avoid a SELECT per row — pass the same dict across calls within one batch.
    """
    from sqlalchemy.exc import IntegrityError

    if category_name.strip() == "Khác":
        category_name = _KHAC_NAME_MAP.get(trans_type.value, category_name)

    cache_key = (category_name, trans_type)
    if cache is not None and cache_key in cache:
        return cache[cache_key]

    category = db.query(Category).filter(Category.name == category_name, Category.type == trans_type).first()
    if not category:
        colors = ["#EF4444", "#F59E0B", "#10B981", "#3B82F6", "#6366F1", "#8B5CF6", "#EC4899"]
        category = Category(
            name=category_name, type=trans_type, color=random.choice(colors), icon="circle", is_active=True
        )
        db.add(category)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            # Another process/thread inserted the same (name, type) row between our
            # SELECT and INSERT — re-fetch it.
            category = db.query(Category).filter(Category.name == category_name, Category.type == trans_type).first()
            if category is None:
                raise  # Genuine integrity error, not a race
        invalidate_active_categories_cache()

    if cache is not None:
        cache[cache_key] = category
    return category


def create_transaction(db: Session, data: TransactionCreate) -> Transaction:
    """Create a Transaction, optionally creating a linked SavingsBundle atomically."""
    transaction_data = data.model_dump(exclude={"savings_bundle"})
    savings_bundle_id = data.savings_bundle_id

    try:
        # Resolve category to get DB instance (for savings category detection)
        if data.category_id:
            category = db.query(Category).filter(Category.id == data.category_id).first()
            if category and category.is_savings_category:
                transaction_data["is_savings_related"] = True

        if data.is_savings_related and data.savings_bundle:
            bundle_data: SavingsBundleCreate = data.savings_bundle
            # Dedupe: if an ACTIVE bundle with the same case-insensitive name and
            # bank already exists, link the transaction to it instead of creating
            # a duplicate bundle (and the duplicate initial-deposit expense that
            # would inflate cash_on_hand). Matches against non-deleted bundles only.
            existing_bundle = _find_existing_savings_bundle(db, name=bundle_data.name, bank_name=bundle_data.bank_name)
            if existing_bundle is not None:
                log.info(
                    "create_transaction: linking to existing savings bundle id=%s "
                    "for name=%r bank=%r (skipping duplicate creation)",
                    existing_bundle.id,
                    bundle_data.name,
                    bundle_data.bank_name,
                )
                savings_bundle_id = existing_bundle.id
            else:
                db_bundle = SavingsBundle(
                    name=bundle_data.name,
                    bank_name=bundle_data.bank_name,
                    type=bundle_data.type,
                    initial_deposit=bundle_data.initial_deposit,
                    current_amount=bundle_data.initial_deposit,
                    future_amount=bundle_data.future_amount,
                    interest_rate=bundle_data.interest_rate,
                    start_date=bundle_data.start_date,
                    maturity_date=bundle_data.maturity_date,
                    notes=bundle_data.notes,
                    status=SavingsStatus.ACTIVE,
                )
                db.add(db_bundle)
                db.flush()
                savings_bundle_id = db_bundle.id

        transaction_data["savings_bundle_id"] = savings_bundle_id

        db_tx = Transaction(**transaction_data)
        db.add(db_tx)
        db.flush()

        # Apply rules (may override category, set auto_approve).
        # Guard the tx.type <-> category.type invariant: if a rule overrides
        # to a category of the OPPOSITE type, revert the override and log a
        # warning instead of silently corrupting aggregations.
        action = apply_rules(db, db_tx)
        if action.category_id is not None and action.category_id != db_tx.category_id:
            new_cat = db.query(Category).filter(Category.id == action.category_id).first()
            if new_cat is not None and new_cat.type != db_tx.type:
                log.warning(
                    "Rule tried to set category_id=%s (type=%s) on tx.type=%s; "
                    "ignoring override to preserve type invariant.",
                    action.category_id,
                    new_cat.type.value if new_cat.type else None,
                    db_tx.type.value if db_tx.type else None,
                )
            else:
                db_tx.category_id = action.category_id

        if action.force_needs_review:
            db_tx.needs_review = True

        db.commit()
        db.refresh(db_tx)

        from app.services.settings_service import get_telegram_config

        _tg_cfg = get_telegram_config(db)

        _ping_fields = {
            "tx_id": db_tx.id,
            "amount": db_tx.amount,
            "tx_type": db_tx.type.value if db_tx.type else "expense",
            "cat_name": db_tx.category.name if db_tx.category else "?",
            "description": db_tx.description or "",
            "source": db_tx.source or "manual",
            "needs_review": bool(db_tx.needs_review),
            "bot_token": _tg_cfg["telegram_bot_token"],
            "chat_id": _tg_cfg["telegram_chat_id"],
            "app_url": _tg_cfg["app_url"],
            "telegram_hide_amounts": _tg_cfg.get("telegram_hide_amounts", "false"),
        }

        try:
            if db_tx.type == TransactionType.EXPENSE and db_tx.category_id:
                from app.services.budget_context import budget_snapshot
                from app.services.fiscal_period import current_period_label, get_month_start_day

                _day = get_month_start_day(db)
                _label = current_period_label(db_tx.date, _day)
                _snap = budget_snapshot(db, db_tx.category_id, _label, day=_day)
                if _snap:
                    _ping_fields["budget_snapshot"] = _snap
        except Exception as exc:
            log.warning("Budget snapshot failed for tx %d: %s", db_tx.id, exc)

        def _ping(fields: dict) -> None:
            try:
                from app.notify import telegram as _tg

                _tg.send_transaction_ping_fields(fields)
            except Exception as exc:
                log.warning("Telegram ping failed for tx %d: %s", fields["tx_id"], exc)

        threading.Thread(target=_ping, args=(_ping_fields,), daemon=True).start()

        return db_tx
    except Exception:
        db.rollback()
        raise


def cascade_delete_payment(db: Session, transaction_id: int) -> None:
    """Revert a linked ProjectPayment to PENDING and recompute project totals."""
    payment = db.query(ProjectPayment).filter(ProjectPayment.transaction_id == transaction_id).first()
    if not payment:
        return
    payment.status = PaymentStatus.PENDING
    payment.transaction_id = None
    project = db.query(FinancialProject).filter(FinancialProject.id == payment.project_id).first()
    if project:
        all_payments = db.query(ProjectPayment).filter(ProjectPayment.project_id == project.id).all()
        project.target_amount = sum(p.amount for p in all_payments)
        project.current_amount = sum(p.amount for p in all_payments if p.status == PaymentStatus.PAID)


def soft_delete_transaction(db: Session, transaction_id: int) -> Transaction:
    """Soft-delete a transaction and cascade to linked project payment."""
    tx = db.query(Transaction).filter(Transaction.id == transaction_id, Transaction.deleted_at.is_(None)).first()
    if tx is None:
        raise LookupError("Transaction not found")
    try:
        cascade_delete_payment(db, transaction_id)
        tx.deleted_at = datetime.now(timezone.utc)
        db.commit()
        return tx
    except Exception:
        db.rollback()
        raise


def restore_transaction(db: Session, transaction_id: int) -> Transaction:
    """Restore a soft-deleted transaction."""
    tx = db.query(Transaction).filter(Transaction.id == transaction_id, Transaction.deleted_at.isnot(None)).first()
    if tx is None:
        raise LookupError("Transaction not found in trash")
    tx.deleted_at = None
    db.commit()
    db.refresh(tx)
    return tx


def _build_transaction_from_row(
    db: Session,
    trans_date: date,
    amount: float,
    trans_type: TransactionType,
    category_id: int,
    description: str | None = None,
    payment_method: str = "cash",
) -> Transaction:
    """Instantiate and add a plain Transaction to the session (no flush/commit).

    Caller is responsible for flushing after the batch.
    """
    tx = Transaction(
        date=trans_date,
        amount=amount,
        type=trans_type,
        category_id=category_id,
        description=description,
        payment_method=payment_method,
        is_savings_related=False,
    )
    db.add(tx)
    return tx


def _is_csv_duplicate(
    db: Session,
    trans_date: date,
    amount: float,
    trans_type: TransactionType,
    category_id: int,
    description: str | None = None,
) -> bool:
    """Exact-match duplicate check used during CSV import (no date window)."""
    q = db.query(Transaction).filter(
        Transaction.date == trans_date,
        Transaction.amount == amount,
        Transaction.type == trans_type,
        Transaction.category_id == category_id,
        Transaction.deleted_at.is_(None),
    )
    if description:
        q = q.filter(Transaction.description == description)
    else:
        q = q.filter(Transaction.description.is_(None))
    return q.first() is not None


def parse_csv_vietnamese(content: bytes, db: Session) -> dict:
    """Parse and import a Vietnamese-format CSV. Returns stats dict."""
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = content.decode("utf-8")

    reader = csv.DictReader(io.StringIO(decoded))
    fieldnames = reader.fieldnames or []

    required_mappings = {"Năm": "year", "Tháng": "month", "Loại": "category"}
    found_columns: dict[str, str] = {}
    for col in fieldnames:
        col_stripped = col.strip()
        if col_stripped in required_mappings:
            found_columns[required_mappings[col_stripped]] = col

    missing = [v for v in required_mappings.values() if v not in found_columns]
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    stats: dict = {"income": 0, "expense": 0, "skipped": 0, "errors": []}
    month_start_day = get_month_start_day(db)

    # First pass: parse all rows, resolve categories, collect pending transactions
    pending: list[tuple] = []
    min_date: date | None = None
    max_date: date | None = None

    category_cache: dict[tuple[str, TransactionType], Category] = {}
    rows = list(reader)
    for row_num, row in enumerate(rows, start=2):
        try:
            year_str = row.get(found_columns["year"], "").strip()
            month_str = row.get(found_columns["month"], "").strip()
            year = int(year_str) if year_str else 0
            month = int(month_str) if month_str else 0

            thu_key = next((col for col in row if col.strip() == "Thu"), None)
            chi_key = next((col for col in row if col.strip() == "Chi"), None)

            thu_str = row.get(thu_key, "0").strip().replace(",", "").replace(".", "") if thu_key else "0"
            chi_str = row.get(chi_key, "0").strip().replace(",", "").replace(".", "") if chi_key else "0"

            thu = float(thu_str) if thu_str else 0
            chi = float(chi_str) if chi_str else 0

            category_name = row.get(found_columns["category"], "").strip()
            desc_key = next((col for col in row if col.strip() == "Ghi chú"), None)
            description = row.get(desc_key, "").strip() if desc_key else None

            if not year or not month:
                stats["skipped"] += 1
                continue
            if not category_name:
                stats["errors"].append(f"Row {row_num}: Missing category name")
                stats["skipped"] += 1
                continue

            transaction_date, _ = fiscal_window_ym(year, month, month_start_day)

            if min_date is None or transaction_date < min_date:
                min_date = transaction_date
            if max_date is None or transaction_date > max_date:
                max_date = transaction_date

            if thu > 0:
                cat = get_or_create_category(db, category_name, TransactionType.INCOME, category_cache)
                pending.append((transaction_date, thu, TransactionType.INCOME, cat.id, description))

            if chi > 0:
                cat = get_or_create_category(db, category_name, TransactionType.EXPENSE, category_cache)
                pending.append((transaction_date, chi, TransactionType.EXPENSE, cat.id, description))

            if thu == 0 and chi == 0:
                stats["skipped"] += 1

        except Exception as e:
            stats["errors"].append(f"Row {row_num}: {e!s}")
            stats["skipped"] += 1

    # Build in-memory dedup set from existing transactions in the date range
    # Vietnamese parser only checks duplicates on (date, amount, type, category_id) with description IS NULL
    existing_tuples: set[tuple] = set()
    if min_date is not None and max_date is not None:
        existing = (
            db.query(Transaction)
            .filter(
                Transaction.date >= min_date,
                Transaction.date <= max_date,
                Transaction.deleted_at.is_(None),
                Transaction.description.is_(None),
            )
            .all()
        )
        for t in existing:
            existing_tuples.add((t.date, t.amount, t.type, t.category_id))

    # Second pass: filter duplicates and create transactions
    for transaction_date, amount, trans_type, category_id, description in pending:
        if (transaction_date, amount, trans_type, category_id) in existing_tuples:
            stats["skipped"] += 1
            continue
        _build_transaction_from_row(db, transaction_date, amount, trans_type, category_id, description)
        if trans_type == TransactionType.INCOME:
            stats["income"] += 1
        else:
            stats["expense"] += 1

    db.flush()
    db.commit()
    return stats


def _exported_text(value: str) -> str:
    """Undo the quote the CSV export puts before a value a spreadsheet would run
    as a formula (csvTextCell in transactions/list.html)."""
    value = value.strip()
    return value[1:] if re.match(r"'+[=+\-@\t\r]", value) else value


def parse_csv_english(content: bytes, db: Session) -> dict:
    """Parse and import an English-format CSV. Returns stats dict."""
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = content.decode("utf-8")

    reader = csv.DictReader(io.StringIO(decoded))
    fieldnames = reader.fieldnames or []

    field_map: dict[str, str] = {}
    for col in fieldnames:
        col_lower = col.strip().lower()
        if col_lower in ["date", "transaction_date"]:
            field_map["date"] = col
        elif col_lower in ["amount", "so_tien", "amount_vnd"]:
            field_map["amount"] = col
        elif col_lower in ["type", "transaction_type"]:
            field_map["type"] = col
        elif col_lower in ["category", "loai", "danh_muc", "category_name"]:
            field_map["category"] = col
        elif col_lower in ["description", "desc", "ghi_chu", "note", "notes"]:
            field_map["description"] = col
        elif col_lower in ["payment_method", "payment", "pttt", "phuong_thuc"]:
            field_map["payment_method"] = col

    required = ["date", "amount", "type", "category"]
    missing = [r for r in required if r not in field_map]
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}. Required: date, amount, type, category")

    stats: dict = {"income": 0, "expense": 0, "skipped": 0, "errors": []}
    valid_payments = ["cash", "credit_card", "debit_card", "bank_transfer", "mobile_payment", "other"]

    # First pass: parse all rows, resolve categories, collect pending transactions
    pending: list[tuple] = []
    min_date: date | None = None
    max_date: date | None = None

    category_cache: dict[tuple[str, TransactionType], Category] = {}
    rows = list(reader)
    for row_num, row in enumerate(rows, start=2):
        try:
            date_str = row.get(field_map["date"], "").strip()
            try:
                transaction_date = date.fromisoformat(date_str)
            except Exception:
                stats["errors"].append(f"Row {row_num}: Invalid date format '{date_str}'")
                stats["skipped"] += 1
                continue

            amount_str = row.get(field_map["amount"], "0").strip().replace(",", "")
            try:
                amount = float(amount_str)
                if not math.isfinite(amount):
                    raise ValueError("non-finite")
            except Exception:
                stats["errors"].append(f"Row {row_num}: Invalid amount '{amount_str}'")
                stats["skipped"] += 1
                continue
            if amount == 0:
                stats["errors"].append(f"Row {row_num}: Amount must be non-zero")
                stats["skipped"] += 1
                continue

            type_str = row.get(field_map["type"], "").strip().lower()
            if type_str in ["income", "thu", "in"]:
                trans_type = TransactionType.INCOME
            elif type_str in ["expense", "chi", "out"]:
                trans_type = TransactionType.EXPENSE
            else:
                stats["errors"].append(f"Row {row_num}: Invalid type '{type_str}'")
                stats["skipped"] += 1
                continue

            # Income rows must not have negative amounts; expense rows may
            # (refunds/credits). The sign on the persisted amount is the
            # user's sign — we no longer force abs() on the amount.
            if trans_type == TransactionType.INCOME and amount < 0:
                stats["errors"].append(f"Row {row_num}: Income amount must be non-negative, got {amount}")
                stats["skipped"] += 1
                continue

            category_name = _exported_text(row.get(field_map["category"], ""))
            if not category_name:
                stats["errors"].append(f"Row {row_num}: Missing category")
                stats["skipped"] += 1
                continue

            category = get_or_create_category(db, category_name, trans_type, category_cache)
            description = _exported_text(row.get(field_map.get("description", ""), "")) or None
            payment_method = row.get(field_map.get("payment_method", ""), "cash").strip().lower().replace(" ", "_")
            if payment_method not in valid_payments:
                payment_method = "cash"

            if min_date is None or transaction_date < min_date:
                min_date = transaction_date
            if max_date is None or transaction_date > max_date:
                max_date = transaction_date

            pending.append((transaction_date, amount, trans_type, category.id, description, payment_method))

        except Exception as e:
            stats["errors"].append(f"Row {row_num}: {e!s}")
            stats["skipped"] += 1

    # Build in-memory dedup set from existing transactions in the date range
    existing_tuples: set[tuple] = set()
    if min_date is not None and max_date is not None:
        existing = (
            db.query(Transaction)
            .filter(
                Transaction.date >= min_date,
                Transaction.date <= max_date,
                Transaction.deleted_at.is_(None),
            )
            .all()
        )
        for t in existing:
            # Store the actual description value (None if NULL, empty string if empty, etc.)
            existing_tuples.add((t.date, t.amount, t.type, t.category_id, t.description))

    # Second pass: filter duplicates and create transactions
    for transaction_date, amount, trans_type, category_id, description, payment_method in pending:
        # Replicate _is_csv_duplicate logic: falsy description → check description IS NULL
        check_desc = description if description else None
        key = (transaction_date, amount, trans_type, category_id, check_desc)
        if key in existing_tuples:
            stats["skipped"] += 1
            continue

        _build_transaction_from_row(db, transaction_date, amount, trans_type, category_id, description, payment_method)

        if trans_type == TransactionType.INCOME:
            stats["income"] += 1
        else:
            stats["expense"] += 1

    db.flush()
    db.commit()
    return stats
