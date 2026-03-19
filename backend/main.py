import uvicorn
from pathlib import Path
from config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "api:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        reload_dirs=[str(Path(__file__).parent)],
        reload_excludes=[
            "**/.venv/**",
            "**/__pycache__/**",
            "*.db",
            "*.db-shm",
            "*.db-wal",
            "**/workspace/**",
        ],
    )
