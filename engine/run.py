"""Boot the Compute Frontier engine (FastAPI + the atlas's background source refresh)."""
from __future__ import annotations

import uvicorn

from .config import CONFIG


def main() -> None:
    uvicorn.run(
        "engine.server:app",
        host=CONFIG.engine_host,
        port=CONFIG.engine_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
