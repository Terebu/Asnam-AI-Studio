"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from asnam import APP_NAME, __version__
from asnam.agent.runtime import runtime
from asnam.api.agent_routes import router as agent_router
from asnam.api.chat_routes import router as chat_router
from asnam.api.project_routes import router as project_router
from asnam.api.model_download_routes import router as model_download_router
from asnam.api.amcc_routes import router as amcc_router
from asnam.api.media_routes import router as media_router
from asnam.api.lab_routes import router as lab_router
from asnam.api.image_routes import router as image_router
from asnam.api.phase5_routes import router as phase5_router
from asnam.api.repair_routes import router as repair_router
from asnam.api.routes import router
from asnam.api.task_routes import router as task_router
from asnam.api.phase6_routes import router as phase6_router
from asnam.core import models as _models  # noqa: F401
from asnam.engines.llama_cpp import engine
from asnam.config import get_config
from asnam.core.database import init_database
from asnam.hardware.detector import detect_hardware
from asnam.logging_setup import setup_logging
from asnam.resources.governor import governor

logger = logging.getLogger("asnam")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config = get_config()
    setup_logging(config.logs_dir, config.log_level)
    init_database(config.db_path)
    hardware = detect_hardware(config.data_dir)
    from asnam.storage.governor import storage_governor

    storage_governor.load_policy()
    governor.start()
    recovered = runtime.recover_interrupted()
    if recovered:
        logger.info("Marked interrupted agent tasks for resume: %s", recovered)
    from asnam.tasks.manager import task_manager

    interrupted_jobs = task_manager.recover_interrupted()
    if interrupted_jobs:
        logger.info("Marked interrupted studio tasks: %s", interrupted_jobs)
    gpu_names = ", ".join(gpu.name for gpu in hardware.gpus) or "none"
    logger.info(
        "Starting %s %s on %s:%s | CPU=%s | RAM=%.1f GB | GPU=%s",
        APP_NAME,
        __version__,
        config.host,
        config.port,
        hardware.cpu.name,
        hardware.memory.total_bytes / (1024**3),
        gpu_names,
    )
    from asnam.lab.scheduling import schedule_manager
    await schedule_manager.start()
    try:
        yield
    finally:
        # Stop the opt-in timer before tearing down inference engines.
        await schedule_manager.stop()
        from asnam.tasks.manager import task_manager

        task_manager.interrupt_running_for_shutdown()
        governor.stop()
        engine.stop()
        from asnam.resources.scheduler import scheduler

        scheduler.release_image()
        from asnam.research.engine import close_browser

        close_browser()
        logger.info("Shutting down %s", APP_NAME)


def create_app() -> FastAPI:
    config = get_config()
    app = FastAPI(
        title=APP_NAME,
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "PUT", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def localhost_guard(request: Request, call_next):
        client = request.client.host if request.client else ""
        if client not in {"127.0.0.1", "localhost", "::1", "testclient"}:
            return JSONResponse(
                status_code=403,
                content={"detail": "ASNAM AI Studio accepts local connections only."},
            )
        return await call_next(request)

    app.include_router(router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(project_router, prefix="/api")
    app.include_router(model_download_router, prefix="/api")
    app.include_router(amcc_router, prefix="/api")
    app.include_router(media_router, prefix="/api")
    app.include_router(lab_router, prefix="/api")
    app.include_router(agent_router, prefix="/api")
    app.include_router(image_router, prefix="/api")
    app.include_router(phase5_router, prefix="/api")
    app.include_router(repair_router, prefix="/api")
    app.include_router(task_router, prefix="/api")
    app.include_router(phase6_router, prefix="/api")
    return app


app = create_app()


def run() -> None:
    import uvicorn

    config = get_config()
    uvicorn.run(
        "asnam.main:app",
        host=config.host,
        port=config.port,
        reload=False,
        log_level=config.log_level.lower(),
    )


if __name__ == "__main__":
    run()
