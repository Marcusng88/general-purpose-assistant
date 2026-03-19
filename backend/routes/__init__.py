"""Route package — aggregates all sub-routers."""

from fastapi import APIRouter

from routes.chat import router as chat_router
from routes.health import router as health_router
from routes.notifications import router as notifications_router
from routes.scheduler import router as scheduler_router
from routes.workspace import router as workspace_router

router = APIRouter()
router.include_router(chat_router)
router.include_router(workspace_router)
router.include_router(scheduler_router)
router.include_router(notifications_router)
router.include_router(health_router)
