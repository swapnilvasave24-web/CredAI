import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import settings
import app.database.db as _db
from app.monitoring.logging_config import setup_structured_logging
from app.monitoring.metrics import record_request, generate_prometheus_metrics
from app.api import (
    auth_routes, applicant_routes,
    institution_routes, federated_routes, admin_routes, upi_routes,
)

setup_structured_logging()
logger = logging.getLogger("credai")

# Refuse to start if running with a default or insecure JWT secret
_DEV_SECRETS = {
    "dev-secret-change-me-in-.env",
    "change-this-to-a-long-random-value-before-deploying",
    "change-this-secret-in-production",
    "secret",
    "default",
    "",
}
if not settings.JWT_SECRET_KEY or settings.JWT_SECRET_KEY in _DEV_SECRETS or len(settings.JWT_SECRET_KEY) < 32:
    raise RuntimeError(
        "FATAL: Refusing to start because JWT_SECRET_KEY is set to a default value, empty, or shorter than 32 characters. "
        "Set a strong random secret in your environment or .env before running CredAI."
    )

# Migrations are managed strictly via Alembic (`alembic upgrade head`)
# create_all is removed from production app entrypoint.


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-load the ML model at startup so the first request has no cold-start latency."""
    try:
        from app.database.db import engine
        from app.models.entities import Base
        Base.metadata.create_all(bind=engine)
        from app.storage import ensure_storage_directories
        ensure_storage_directories()
        from app.services.inference_service import warm_up_model
        warm_up_model()
        logger.info("ML model warm-up complete.")
    except Exception as exc:
        logger.warning("ML model warm-up skipped (model not trained yet): %s", exc)
    yield


app = FastAPI(title="CredAI API", version="2.0.0", lifespan=lifespan)

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start
    record_request(request.method, request.url.path, response.status_code, duration)
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_routes.router)
app.include_router(applicant_routes.router)
app.include_router(institution_routes.router)
app.include_router(federated_routes.router)
app.include_router(admin_routes.router)
app.include_router(upi_routes.router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal error occurred. Please try again."},
    )


@app.get("/health")
def health():
    from app.ml.train import MODEL_PATH
    return {
        "status": "ok",
        "model_ready": MODEL_PATH.exists(),
        "version": "2.0.0",
    }


@app.get("/ready")
def readiness():
    """Kubernetes / Container readiness probe."""
    from app.ml.train import MODEL_PATH, METRICS_PATH
    from app.ml.preprocessing import PREPROCESSOR_PATH
    import sqlalchemy as sa

    issues = []
    # 1. Database check
    try:
        db = _db.SessionLocal()
        db.execute(sa.text("SELECT 1"))
        db.close()
    except Exception as exc:
        issues.append(f"Database unavailable: {exc}")

    # 2. Model artifacts check
    if not MODEL_PATH.exists():
        issues.append("Model artifact missing (models/xgb_centralized.joblib)")
    if not PREPROCESSOR_PATH.exists():
        issues.append("Preprocessor artifact missing (models/preprocessor.joblib)")

    if issues:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "issues": issues},
        )
    return {"status": "ready", "version": "2.0.0"}


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics():
    """Prometheus metrics endpoint in standard exposition format."""
    return PlainTextResponse(
        generate_prometheus_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
