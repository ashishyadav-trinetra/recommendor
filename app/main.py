import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.config import get_settings
from app.core.database import check_db_connection
from app.nlp.embedder import load_model, is_loaded
from app.services.cache import ping as redis_ping
from app.routers import recommend
from app.models.schemas import HealthResponse

settings = get_settings()
logging.basicConfig(level=settings.log_level.upper())
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ───────────────────────────────────────────────────────────────
    logger.info("Starting Medicine Recommender API...")
    load_model()  # pre-load embedding model into memory
    logger.info("Ready ✓")
    yield
    # ── Shutdown ──────────────────────────────────────────────────────────────
    logger.info("Shutting down...")


app = FastAPI(
    title="Medicine Recommender API",
    version="1.0.0",
    description="Composition-based and semantic medicine recommendation engine",
    lifespan=lifespan,
)

# ── Middleware ────────────────────────────────────────────────────────────────
origins = [o.strip() for o in settings.cors_origins.split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(recommend.router)


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="ok",
        db=check_db_connection(),
        redis=redis_ping(),
        model_loaded=is_loaded(),
    )


@app.get("/")
async def root():
    return {"message": "Medicine Recommender API", "docs": "/docs"}
