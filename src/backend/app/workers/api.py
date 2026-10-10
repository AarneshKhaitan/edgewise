"""API entrypoint. Uvicorn owns this process's signal lifecycle; no handlers are installed here."""

import uvicorn

from app.core.config import load_settings

if __name__ == "__main__":
    load_settings()  # fail fast before binding a port
    uvicorn.run("app.api.app:create_app", factory=True, host="0.0.0.0", port=8000)
