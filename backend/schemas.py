from pydantic import BaseModel


class AttachmentItem(BaseModel):
    name: str
    mime_type: str
    content: str  # base64 for binary/images, plain text for text files
    is_text: bool = False


class ChatRequest(BaseModel):
    message: str
    thread_id: str | None = None
    checkpoint_id: str | None = None
    attachments: list[AttachmentItem] | None = None


class ResumeRequest(BaseModel):
    """Resume execution after a human-in-the-loop interrupt."""

    thread_id: str
    decision: dict  # {"type": "approve"} | {"type": "reject", "reason": ...}


class TimeTravelRequest(BaseModel):
    """Re-run from a specific past checkpoint."""

    thread_id: str
    checkpoint_id: str


class CheckpointEntry(BaseModel):
    checkpointId: str
    createdAt: str
    messageCount: int
    next: list[str]


class ThreadHistoryResponse(BaseModel):
    history: list[CheckpointEntry]


class HealthResponse(BaseModel):
    status: str


# ── Scheduler schemas ─────────────────────────────────────────────────────────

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
