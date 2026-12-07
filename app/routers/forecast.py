from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.models.database import get_db
from app.services.forecast_service import build_forecast

router = APIRouter()


@router.get("/data")
def forecast_data(
    horizon: int = 90,
    start_balance: float | None = None,
    estimates: bool = True,
    db: Session = Depends(get_db),
):
    horizon = max(7, min(365, horizon))  # clamp
    # FastAPI's encoder serialises the date fields as ISO strings.
    return build_forecast(db, horizon_days=horizon, include_estimates=estimates, starting_balance=start_balance)
