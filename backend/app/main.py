from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api import build_api_router
from .config import settings
from .core.jobs import close_execution_runtimes, recover_interrupted_jobs
from .runtime_paths import runtime_paths

# Import pipelines package so pipelines register themselves
from . import pipelines as _pipelines  # noqa: F401

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("director_studio")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        from .core.managed_runs.continuation import reconcile_stopping_runs, schedule_pending_runs
        await reconcile_stopping_runs()
        recovered = await recover_interrupted_jobs()
        if recovered:
            logger.info("recovered %d interrupted jobs on startup", len(recovered))
        schedule_pending_runs()
        yield
    finally:
        from .shot_workspace.tasks import close as close_workspace_tasks
        await close_workspace_tasks()
        await close_execution_runtimes()
        if settings.first_shot_llm_root:
            from .core.llm import get_llm_provider
            provider = get_llm_provider()
            if not settings.first_shot_external_model:
                await provider.lifecycle.close()
            await provider.client.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Director Studio",
        version="0.2.0",
        description="Extensible pre-production asset studio (pipelines + library + jobs).",
        lifespan=lifespan,
    )
    installed = bool(os.getenv("DS_MANAGED_TELA_URL"))
    if installed:
        from .first_run.api import router
        app.include_router(router)

        @app.middleware("http")
        async def local_only(request, call_next):
            from fastapi.responses import Response
            origin = f"http://127.0.0.1:{settings.port}"
            if (request.headers.get("host") != origin[7:] or
                    request.headers.get("origin", origin) != origin):
                return Response(status_code=403)
            return await call_next(request)

        @app.get("/first-shot", include_in_schema=False)
        @app.get("/", include_in_schema=False)
        @app.get("/index.html", include_in_schema=False)
        @app.get("/mobile", include_in_schema=False)
        def guided_entry():
            index = settings.frontend_dist / "index.html"
            if settings.first_shot_external_comfy:
                return FileResponse(index, headers={"Cache-Control": "no-store"})
            # Only the installer with its bundled ComfyUI manages image models.
            page = index.read_text(encoding="utf8").replace(
                "</head>", '<meta name="ds-image-models" content="managed"></head>', 1
            )
            return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[] if installed else ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(build_api_router())

    frontend_dist = settings.frontend_dist
    if frontend_dist.is_dir():
        if not installed:
            @app.get("/mobile", include_in_schema=False)
            async def mobile_entrypoint() -> FileResponse:
                return FileResponse(frontend_dist / "index.html")

        app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run(
        app if runtime_paths.frozen else "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=not runtime_paths.frozen,
    )


if __name__ == "__main__":
    run()
