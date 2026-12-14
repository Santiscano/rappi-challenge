from fastapi import APIRouter, Depends, status

from ..services.alertService import AlertService
from ..services.runReport import RunReport


router = APIRouter(
    prefix="/alerts",
    tags=["Alerts"]
)

@router.get("/run", response_model=RunReport)
def run_alerts() -> RunReport:
    """Run the alerting process once and return a summary report."""
    service = AlertService()
    report = service.run_once()
    return report.to_dict()