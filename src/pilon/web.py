"""Optional, local-only inspection of a caller-owned runtime.

Install ``pilon-discovery[web]`` and pass an existing ``LocalRuntime`` to
``create_app``. This unauthenticated adapter exposes that runtime's data; bind
only to loopback in a trusted local environment. It is not a hosted API.
Creating the app neither starts a server nor transfers ownership of the runtime.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import FastAPI

    from pilon.runtime import LocalRuntime


def create_app(runtime: LocalRuntime) -> FastAPI:
    """Inspect an existing runtime without executing, retrying, or changing work."""
    try:
        from fastapi import FastAPI, HTTPException
        from fastapi.responses import JSONResponse
    except ImportError:
        raise ImportError(
            'Web inspection requires: pip install "pilon-discovery[web]"'
        ) from None

    from pilon import __version__

    app = FastAPI(
        title="PILON local inspection",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.runtime = runtime

    def inspect(operation, *args, **kwargs):
        try:
            result = operation(*args, **kwargs)
            # Serialize here so serialization errors cannot reveal runtime data.
            response = JSONResponse(content=result)
        except Exception:
            raise HTTPException(503, "Runtime inspection unavailable.") from None
        if result is None:
            raise HTTPException(404, "Task not found.")
        return response

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/tasks")
    def tasks():
        return inspect(runtime.list_tasks, recover_expired=False)

    @app.get("/tasks/{task_id}")
    def task(task_id: str):
        return inspect(runtime.get_task, task_id, recover_expired=False)

    @app.get("/decisions")
    def decisions():
        return inspect(runtime.list_decisions)

    return app
