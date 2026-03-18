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
