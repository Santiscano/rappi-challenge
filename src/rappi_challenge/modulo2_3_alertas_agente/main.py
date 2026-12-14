import asyncio
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .ports.api import router as alerts_router
from .ports.scheluder import run_scheduler


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    stop_event = threading.Event()
    scheduler_thread = threading.Thread(
        target=run_scheduler,
        kwargs={"stop_event": stop_event},
        name="alert-scheduler",
        daemon=True,
    )
    scheduler_thread.start()
    try:
        yield
    finally:
        stop_event.set()
        await asyncio.to_thread(scheduler_thread.join)


app = FastAPI(
    title="Rappi Alert Agent",
    version="1.0.0",
    description="API for the Rappi Alert Agent, which runs alerting processes and provides reports.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(alerts_router, prefix="/api")