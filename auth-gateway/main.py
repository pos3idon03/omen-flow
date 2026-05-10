"""Entry point."""

import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8100"))
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host="0.0.0.0",
        port=port,
        reload=os.environ.get("UVICORN_RELOAD", "").lower() in ("1", "true", "yes"),
    )
