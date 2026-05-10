import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.features.pdf_store import start_cleanup_task
from app.routes.ocr import router as ocr_router
from app.routes.pdf import router as pdf_router

logger = logging.getLogger(__name__)
_warmup_executor = ThreadPoolExecutor(max_workers=1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_cleanup_task()
    loop = asyncio.get_running_loop()
    logger.info("Blocking startup until PPStructureV3 worker is ready …")
    await loop.run_in_executor(_warmup_executor, _run_warmup)
    logger.info("Warmup done — server ready to accept requests")
    yield
    _run_shutdown()
    _warmup_executor.shutdown(wait=False)


def _run_warmup() -> None:
    from app.features.ocr_reader import warmup
    warmup()


def _run_shutdown() -> None:
    from app.features.ocr_reader import shutdown
    shutdown()


app = FastAPI(title="Documents Reader", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(pdf_router, prefix="/pdf", tags=["pdf"])
app.include_router(ocr_router, prefix="/ocr", tags=["ocr"])


@app.get("/health")
async def health_check():
    return {"status": "ok"}
