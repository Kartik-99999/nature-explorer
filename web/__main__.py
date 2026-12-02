"""Package entry point allowing `python3 -m web` to run the standalone web atlas."""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "127.0.0.1")
    uvicorn.run("web.api:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
