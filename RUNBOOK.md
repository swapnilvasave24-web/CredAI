# CredAI Production Operations Runbook

## 1. System Architecture & Component Overview

CredAI is a privacy-first federated lending and risk assessment platform consisting of:
- **FastAPI Core (`backend/`)**: Asynchronous REST backend running Python 3.13 / Uvicorn.
- **React Frontend (`frontend/`)**: Vite-bundled React 18 / TypeScript single-page application.
- **PostgreSQL 16**: Primary relational database with schema state strictly managed by Alembic.
- **ML & Explainability Engine**: XGBoost 2.1+, TreeSHAP, Platt calibrator, and Population Stability Index (PSI) drift monitoring.
- **Federated Orchestrator**: Networked multi-process / containerized FedAvg & Federated-GBDT server (`backend`) communicating over authenticated HTTP (`X-Institution-Api-Key`) with three isolated institutional client services (`fl-bank-a`, `fl-bank-b`, `fl-fintech-c`), using joint `[weights, bias]` $L_2$ clipping, OS-CSPRNG Gaussian noise, and an RDP Differential Privacy accountant (secure aggregation is not implemented).

---

## 2. Production Deployment Procedures

### A. Quickstart with Production Docker Compose

1. **Configure Environment Variables:**
   Create `.env.production` (never commit to git):
   ```bash
   POSTGRES_USER=credai_prod_user
   POSTGRES_PASSWORD=GENERATE_SECURE_PASSWORD_HERE
   POSTGRES_DB=credai_prod
   JWT_SECRET_KEY=GENERATE_HEX_KEY_MIN_32_BYTES_e.g._openssl_rand_hex_32
   ACCESS_TOKEN_EXPIRE_MINUTES=60
   CORS_ORIGINS=https://app.credai.internal
   ```

2. **Launch Services:**
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
   ```

3. **Verify Health, Readiness & Observability:**
   ```bash
   curl -f http://localhost:8000/health
   curl -f http://localhost:8000/ready
   ```
   - **Frontend UI**: http://localhost:5173 (or 3000 in prod)
   - **Backend API (FL Server)**: http://localhost:8000
   - **Isolated FL Client Services**: `fl-bank-a:8101`, `fl-bank-b:8102`, `fl-fintech-c:8103` (each mounts only its own institutional volume; `backend` has no `data/federated` mount)
   - **Prometheus**: http://localhost:9090
   - **Grafana Dashboard**: http://localhost:3001
     - Username: `admin`
     - Password: `admin` (or configured `$GRAFANA_ADMIN_PASSWORD`)
     - Pre-configured datasource: `Prometheus` (http://prometheus:9090)

### B. Kubernetes Deployment

1. **Create Namespace and Secrets:**
   ```bash
   kubectl apply -f k8s/postgres.yaml
   kubectl create secret generic credai-secrets -n credai \
     --from-literal=POSTGRES_PASSWORD="<STRONG_PASSWORD>" \
     --from-literal=DATABASE_URL="postgresql+psycopg2://credai:<STRONG_PASSWORD>@postgres:5432/credai" \
     --from-literal=JWT_SECRET_KEY="$(openssl rand -hex 32)"
   ```

2. **Apply Deployments and Ingress:**
   ```bash
   kubectl apply -f k8s/backend.yaml
   kubectl apply -f k8s/frontend.yaml
   ```

---

## 3. Database Operations & Disaster Recovery

### Automated Backups
The `db-backup` container performs daily physical database dumps to the persistent `credai_backups` volume using `pg_dump -Fc`. Older dumps (> 7 days) are automatically pruned.

### Manual Backup On-Demand
```bash
docker exec -t credai-db-1 pg_dump -U credai -Fc credai_prod > ./backups/manual_backup_$(date +%Y%m%d_%H%M%S).dump
```

### Database Restoration Procedure
1. Stop application traffic to prevent write contention:
   ```bash
   docker compose -f docker-compose.prod.yml stop backend
   ```
2. Drop and recreate target database:
   ```bash
   docker exec -i credai-db-1 psql -U credai -c "DROP DATABASE credai_prod;"
   docker exec -i credai-db-1 psql -U credai -c "CREATE DATABASE credai_prod;"
   ```
3. Restore from dump file:
   ```bash
   docker exec -i credai-db-1 pg_restore -U credai -d credai_prod < ./backups/target_backup.dump
   ```
4. Run pending Alembic migrations:
   ```bash
   docker exec -t credai-backend-1 alembic upgrade head
   ```
5. Restart backend and verify readiness:
   ```bash
   docker compose -f docker-compose.prod.yml start backend
   curl http://localhost:8000/ready
   ```

---

## 4. ML Model Lifecycle, Drift Alerting & Hot-Reload Rollback

### Model Champion / Challenger Architecture
Centralized and Federated models are evaluated on an identical, untouched 20% holdout (`data/processed/eval_holdout.csv`, hash verified). Challenger promotion requires beating the Champion on **PR-AUC** by at least the bootstrap CI margin without degrading `recall_at_target_precision`; raw accuracy is never used for promotion.

### Model Promotion & Zero-Downtime Hot-Reload
Admins promote challenger models via `POST /admin/models/{version}/promote`. This immediately calls `reload_model_cache()` inside the running server without restarting containers.

### Drift Alert Triage (PSI Monitoring)
- **Metric**: `credai_model_drift_psi` gauge exposed on `/metrics`.
- **Thresholds**:
  - `PSI < 0.10`: Negligible drift. No action required.
  - `0.10 <= PSI < 0.25`: Moderate drift. Review population score distributions in Admin Dashboard.
  - `PSI >= 0.25`: Severe drift alert. Immediate model retraining triggered.

### Model Rollback Procedure
If a newly promoted model displays elevated inference errors or drift:
```bash
# Query active model registry entries
curl -H "Authorization: Bearer $ADMIN_TOKEN" http://localhost:8000/admin/models

# Re-promote known stable champion (e.g. xgb-centralized-v2)
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" http://localhost:8000/admin/models/xgb-centralized-v2/promote
```

---

## 5. Security & Tenant Isolation Incident Response

### Secret Rotation Protocol
If `JWT_SECRET_KEY` is compromised:
1. Generate new 64-character cryptographic hex key:
   ```bash
   NEW_KEY=$(openssl rand -hex 32)
   ```
2. Update `.env.production` or Kubernetes secret.
3. Restart backend instances (`docker compose -f docker-compose.prod.yml restart backend`).
4. All existing tokens will be immediately invalidated; users must re-authenticate.

### Tenant Isolation Audit
Institution data isolation is verified by automated regression test `test_strict_multi_tenant_isolation`. If an unauthorized tenant access alert is triggered:
1. Inspect audit records in `platform_audit_logs` where `action LIKE '%TENANT%'`.
2. Inspect server error logs for HTTP 403 Forbidden entries.
3. Lock offending account if credential compromise is suspected:
   ```bash
   curl -X PATCH -H "Authorization: Bearer $ADMIN_TOKEN" \
     http://localhost:8000/admin/users/<USER_ID>/status -d '{"is_active": false}'
   ```

