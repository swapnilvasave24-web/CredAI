import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchor the default SQLite file to the project root regardless of the
# process's current working directory, so `uvicorn` (run from backend/)
# and the scripts/ pipeline (run from repo root) always share one DB file.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_SQLITE_PATH = _PROJECT_ROOT / "credai.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{_DEFAULT_SQLITE_PATH}")
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "dev-secret-change-me-in-.env")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8
    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000")

    # Data pipeline source: "synthetic" (CI/demo) or "homecredit" (real Kaggle tables)
    DATA_SOURCE: str = os.getenv("DATA_SOURCE", "synthetic")

    # Threshold selection business rules (never optimizes for raw accuracy)
    THRESHOLD_STRATEGY: str = os.getenv("THRESHOLD_STRATEGY", "precision_floor")  # "precision_floor" | "min_cost"
    TARGET_PRECISION_FLOOR: float = float(os.getenv("TARGET_PRECISION_FLOOR", "0.50"))
    COST_FN: float = float(os.getenv("COST_FN", "5.0"))
    COST_FP: float = float(os.getenv("COST_FP", "1.0"))

    # Hard loan affordability thresholds (never overridden by high credit score)
    MAX_EMI_TO_INCOME_RATIO: float = float(os.getenv("MAX_EMI_TO_INCOME_RATIO", "0.50"))
    MAX_DTI_RATIO: float = float(os.getenv("MAX_DTI_RATIO", "0.60"))
    MAX_LOAN_TO_INCOME_RATIO: float = float(os.getenv("MAX_LOAN_TO_INCOME_RATIO", "60.0"))
    DEFAULT_ANNUAL_INTEREST_RATE: float = float(os.getenv("DEFAULT_ANNUAL_INTEREST_RATE", "0.14"))
    DEFAULT_LOAN_TENURE_MONTHS: int = int(os.getenv("DEFAULT_LOAN_TENURE_MONTHS", "36"))

settings = Settings()
