from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from .. import evaluation, metrics
from ..db import get_session
from ..models import EvaluationRun
from ..orchestrator import runner
from ..security import Principal, require

router = APIRouter(prefix="/api", tags=["insights"])


@router.get("/dashboard")
def dashboard(db: DB = Depends(get_session), include_eval: bool = False,
              minutes_per_task: float = Query(default=20.0, ge=1, le=480), p: Principal = Depends(require("operator"))):
    """Metrics computed from stored records. Costs are simulated (fixed price table, no model calls)."""
    return metrics.compute(db, include_eval=include_eval, minutes_per_task=minutes_per_task)


@router.post("/evaluations", status_code=201)
async def run_evaluation(p: Principal = Depends(require("admin"))):
    """Run the 20 scripted scenarios (takes a few seconds). Evaluation tasks are flagged and hidden from the
    operational views by default."""
    res = await run_in_threadpool(evaluation.run_suite)
    return {"metrics": res["metrics"], "results": res["results"]}


@router.get("/evaluations")
def list_evaluations(db: DB = Depends(get_session), p: Principal = Depends(require("operator"))):
    runs = db.execute(select(EvaluationRun).order_by(EvaluationRun.id.desc()).limit(20)).scalars().all()
    return [{"id": r.id, "suite": r.suite, "created_at": r.created_at, "metrics": r.metrics} for r in runs]


@router.get("/evaluations/{run_id}")
def get_evaluation(run_id: int, db: DB = Depends(get_session), p: Principal = Depends(require("operator"))):
    r = db.get(EvaluationRun, run_id)
    if r is None:
        raise HTTPException(404, "Evaluation run not found")
    return {"id": r.id, "suite": r.suite, "created_at": r.created_at, "metrics": r.metrics, "results": r.results}


@router.post("/admin/recover")
def recover(force: bool = False, p: Principal = Depends(require("admin"))):
    """Resume tasks whose worker stopped (stale heartbeat). `force=true` also takes non-stale running tasks."""
    return {"submitted": runner.recover(force=force)}
