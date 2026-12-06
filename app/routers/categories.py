from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from typing import List

from app.models.database import get_db, Category, Transaction
from app.models.schemas import Category as CategorySchema, CategoryCreate, CategoryUpdate
from app.services.dashboard_service import VALID_KPI_ROLES, invalidate_dashboard_cache
from app.services.template_globals import invalidate_active_categories_cache
from app.services.vi_collation import vi_sort_key

router = APIRouter()


def _validate_kpi_role(kpi_role) -> None:
    if kpi_role is not None and kpi_role not in VALID_KPI_ROLES:
        raise HTTPException(status_code=400, detail=f"kpi_role must be one of {sorted(VALID_KPI_ROLES)} or null")


@router.get("/", response_model=List[CategorySchema])
def get_categories(type: str = None, is_active: bool = None, db: Session = Depends(get_db)):
    query = (
        db.query(Category, func.count(Transaction.id).label("tx_count"))
        .outerjoin(Transaction, and_(Transaction.category_id == Category.id, Transaction.deleted_at.is_(None)))
        .group_by(Category.id)
    )

    if type:
        query = query.filter(Category.type == type)
    if is_active is not None:
        query = query.filter(Category.is_active == is_active)

    results = sorted(query.all(), key=lambda r: (r[0].type.value, vi_sort_key(r[0].name)))
    categories = []
    for cat, count in results:
        cat.transaction_count = count
        categories.append(cat)
    return categories


@router.get("/{category_id}", response_model=CategorySchema)
def get_category(category_id: int, db: Session = Depends(get_db)):
    result = (
        db.query(
            Category,
            func.count(Transaction.id).label("tx_count"),
        )
        .outerjoin(Transaction, and_(Transaction.category_id == Category.id, Transaction.deleted_at.is_(None)))
        .filter(Category.id == category_id)
        .group_by(Category.id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail="Category not found")
    category, count = result
    category.transaction_count = count
    return category


@router.post("/", response_model=CategorySchema)
def create_category(category: CategoryCreate, db: Session = Depends(get_db)):
    # Check if category with same name and type already exists
    existing = db.query(Category).filter(Category.name == category.name, Category.type == category.type).first()

    if existing:
        raise HTTPException(status_code=400, detail="Category with this name and type already exists")

    _validate_kpi_role(category.kpi_role)

    db_category = Category(**category.model_dump())
    db.add(db_category)
    db.commit()
    db.refresh(db_category)
    invalidate_active_categories_cache()
    if db_category.kpi_role:
        invalidate_dashboard_cache(db)
    return db_category


@router.put("/{category_id}", response_model=CategorySchema)
def update_category(category_id: int, category: CategoryUpdate, db: Session = Depends(get_db)):
    db_category = db.query(Category).filter(Category.id == category_id).first()
    if not db_category:
        raise HTTPException(status_code=404, detail="Category not found")

    # Check for duplicate name
    if category.name != db_category.name:
        existing = (
            db.query(Category)
            .filter(Category.name == category.name, Category.type == category.type, Category.id != category_id)
            .first()
        )

        if existing:
            raise HTTPException(status_code=400, detail="Category with this name already exists")

    update_data = category.model_dump(exclude_unset=True)
    if "kpi_role" in update_data:
        _validate_kpi_role(update_data["kpi_role"])

    kpi_role_changed = "kpi_role" in update_data and update_data["kpi_role"] != db_category.kpi_role

    for key, value in update_data.items():
        setattr(db_category, key, value)

    db.commit()
    db.refresh(db_category)
    invalidate_active_categories_cache()
    if kpi_role_changed:
        invalidate_dashboard_cache(db)
    return db_category


@router.delete("/{category_id}")
def delete_category(category_id: int, db: Session = Depends(get_db)):
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    # Block if ANY transactions reference this category — including soft-deleted ones,
    # because they may be restored and would need a valid category.
    transaction_count = db.query(Transaction).filter(Transaction.category_id == category_id).count()
    if transaction_count > 0:
        active_count = (
            db.query(Transaction)
            .filter(
                Transaction.category_id == category_id,
                Transaction.deleted_at.is_(None),
            )
            .count()
        )
        detail = (
            f"Cannot delete category. It has {active_count} active transactions. Deactivate it instead."
            if active_count
            else (
                f"Cannot delete category. It has {transaction_count - active_count} transactions"
                " in Trash that may be restored. Empty the Trash first."
            )
        )
        raise HTTPException(status_code=400, detail=detail)

    db.delete(category)
    db.commit()
    invalidate_active_categories_cache()
    return {"message": "Category deleted successfully"}


@router.post("/{category_id}/merge-into/{target_id}")
def merge_category(category_id: int, target_id: int, db: Session = Depends(get_db)):
    source = db.query(Category).filter(Category.id == category_id).first()
    if not source:
        raise HTTPException(status_code=404, detail="Source category not found")
    target = db.query(Category).filter(Category.id == target_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Target category not found")
    if source.type != target.type:
        raise HTTPException(status_code=400, detail="Cannot merge categories of different types")
    count = db.query(Transaction).filter(Transaction.category_id == category_id).update({"category_id": target_id})
    db.delete(source)
    db.commit()
    invalidate_active_categories_cache()
    return {"message": f"Merged {count} transactions into {target.name}", "moved": count}


@router.patch("/{category_id}/toggle-active")
def toggle_category_active(category_id: int, db: Session = Depends(get_db)):
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    category.is_active = not category.is_active
    db.commit()
    invalidate_active_categories_cache()

    return {
        "message": f"Category {'activated' if category.is_active else 'deactivated'}",
        "is_active": category.is_active,
    }
