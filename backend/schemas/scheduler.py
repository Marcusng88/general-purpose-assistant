from pydantic import BaseModel


class SchedulerJobCreate(BaseModel):
    id: str | None = None
    name: str | None = None
    type: str = "cron"          # cron | interval | oneshot | heartbeat
    trigger_config: dict = {}   # {"cron":"0 7 * * *","tz":"UTC"} etc.
    prompt: str
    enabled: int = 1


class SchedulerJobPatch(BaseModel):
    name: str | None = None
    type: str | None = None
    trigger_config: dict | None = None
    prompt: str | None = None
    enabled: int | None = None


class SchedulerStatusResponse(BaseModel):
    running: bool
    job_count: int
    enabled_count: int
    last_heartbeat: str | None = None
    next_heartbeat: str | None = None
