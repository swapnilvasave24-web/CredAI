#!/bin/sh
set -e

cd /app

# Run alembic migrations
if [ -f "backend/alembic.ini" ]; then
  echo "[entrypoint] Running Alembic database migrations..."
  alembic -c backend/alembic.ini upgrade head
fi

# Only run the full data/model pipeline if models don't already exist.
# This makes container restarts fast; delete /app/models to force a rebuild.
if [ ! -f "/app/models/xgb_centralized.joblib" ]; then
  echo "[entrypoint] No trained model found — running data + training pipeline (DATA_SOURCE=${DATA_SOURCE:-synthetic})..."
  if [ "${DATA_SOURCE:-synthetic}" = "homecredit" ]; then
    python scripts/download_data.py
  else
    python scripts/generate_homecredit_like_data.py
  fi
  python scripts/prepare_data.py
  python scripts/generate_synthetic_data.py
  python scripts/create_federated_clients.py
  python scripts/train_baseline.py
  python scripts/seed_demo_data.py
  echo "[entrypoint] Pipeline complete."
else
  echo "[entrypoint] Existing trained model found — skipping data/training pipeline."
  python scripts/seed_demo_data.py || true
fi

cd /app/backend
exec "$@"

