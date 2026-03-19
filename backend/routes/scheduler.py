"""Scheduler management endpoints."""

from fastapi import APIRouter, HTTPException, Query

from routes.deps import SchedulerDep
from schemas import SchedulerJobCreate, SchedulerJobPatch, SchedulerStatusResponse

router = APIRouter(prefix="/scheduler")


@router.get("/status", response_model=SchedulerStatusResponse)
async def scheduler_status(svc: SchedulerDep) -> SchedulerStatusResponse:
    data = await svc.get_status()
    return SchedulerStatusResponse(**data)


@router.get("/jobs")
async def scheduler_list_jobs(svc: SchedulerDep) -> dict:
    jobs = await svc.list_jobs()
    return {"jobs": jobs}


@router.post("/jobs", status_code=201)
async def scheduler_create_job(body: SchedulerJobCreate, svc: SchedulerDep) -> dict:
    job_def = body.model_dump(exclude_none=True)
    return await svc.add_job(job_def)


@router.get("/jobs/{job_id}")
async def scheduler_get_job(job_id: str, svc: SchedulerDep) -> dict:
    job = await svc.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return job


@router.patch("/jobs/{job_id}")
async def scheduler_update_job(job_id: str, body: SchedulerJobPatch, svc: SchedulerDep) -> dict:
    patch = body.model_dump(exclude_none=True)
    try:
        return await svc.update_job(job_id, patch)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/jobs/{job_id}", status_code=204)
async def scheduler_delete_job(job_id: str, svc: SchedulerDep) -> None:
    try:
        await svc.remove_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/jobs/{job_id}/run", status_code=202)
async def scheduler_run_now(job_id: str, svc: SchedulerDep) -> dict:
    try:
        await svc.run_now(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"triggered": job_id}


@router.get("/jobs/{job_id}/runs")
async def scheduler_run_history(
    job_id: str, svc: SchedulerDep, limit: int = Query(20, ge=1, le=200)
) -> dict:
    runs = await svc.get_run_history(job_id, limit=limit)
    return {"runs": runs}


@router.post("/reload")
async def scheduler_reload(svc: SchedulerDep) -> dict:
    return await svc.reload_from_file()
