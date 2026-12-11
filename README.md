# CredAI — Privacy-Preserving Federated Credit Scoring

CredAI is a research prototype that predicts credit risk from a mix of
traditional and alternative financial data, using a networked Federated Learning
system across three isolated institutional client microservices (`bank_a`,
`bank_b`, `fintech_c`), with TreeSHAP explanations, probability calibration,
and group fairness diagnostics.

**Read this before anything else:** see [Honesty & Scope](#7-honesty--scope)
below. This is a research prototype, not a production lending system.

---

## 1. What's real vs. simulated

| Component | Status |
|---|---|
| XGBoost centralized model, trained & evaluated | **Real** — Stratified 5-fold PR-AUC tuning (`RandomizedSearchCV`), disjoint train/early-stop/calibration/threshold splits, Platt scaling, 95% bootstrap CIs |
| SHAP explanations | **Real** — computed per-prediction via `TreeExplainer` using a `train_fit`-only background sample (`models/shap_background.csv`), no templated text |
| Federated Learning (`logistic_regression` DP-FedAvg & `federated_gbdt`) | **Real multi-process / containerized HTTP system** — 3 isolated FastAPI client services (`fl-bank-a`, `fl-bank-b`, `fl-fintech-c`) with API-key auth and separate data volumes; server never reads client CSVs |
| Differential Privacy | **Real RDP Accountant** — joint `[weights, bias]` L2 clipping (`clip_norm`), OS-CSPRNG (`os.urandom`) Gaussian noise, and monotonically non-decreasing cumulative $(\epsilon, \delta)$-DP tracking |
| Secure Aggregation | **NOT implemented** — explicitly disclosed; privacy relies on per-client clipping + DP noise + isolated container volumes + API-key auth |
| Fairness evaluation | **Real** — computed from actual model predictions on `data/processed/eval_holdout.csv`, grouped by `CODE_GENDER` and `AGE_GROUP` with 95% bootstrap CIs |
| Authentication / RBAC | **Real** — bcrypt password hashing, JWT sessions, server-enforced role checks |
| Database | **Real** — SQLAlchemy ORM; SQLite for local dev, Postgres 16 via Docker Compose |
| **Dataset** | **Synthetic by default (`DATA_SOURCE=synthetic`), clearly labeled** — switchable to real Kaggle data (`DATA_SOURCE=homecredit`) |

### Dataset — `DATA_SOURCE=synthetic|homecredit`

This repo does **not** ship the real Kaggle "Home Credit Default Risk" dataset
(it is 2+ GB and requires Kaggle credentials).

- **`DATA_SOURCE=synthetic` (CI / demo default):** `scripts/generate_homecredit_like_data.py`
  generates a 20,000-row synthetic dataset matching the Home Credit relational schema.
  Because the synthetic generator uses linear log-odds, a plain `LogisticRegression`
  baseline matches or slightly outperforms `XGBoost` on raw ranking on synthetic data.
  Every report, metric JSON, and model card stamps `SYNTHETIC` and **must not** be
  cited as real-world lending performance.
- **`DATA_SOURCE=homecredit` (real data):** supply Kaggle credentials in `.env`
  and run `scripts/download_data.py` + `scripts/prepare_data.py` to build the
  identical processed schema from real Home Credit tables.
- The **alternative-data layer** (UPI transactions, utility-payment reliability,
  savings rate) is **always synthetic** (`is_synthetic: true` on SHAP contributors).

Full details: [`data/README.md`](data/README.md).

---

## 2. Architecture

```
credai/
├── backend/            FastAPI server + isolated FL client microservice
│   └── app/
│       ├── api/            REST routes per role (auth, applicant, institution, admin, federated)
│       ├── auth/           JWT + bcrypt
│       ├── database/       SQLAlchemy engine/session + Alembic migrations
│       ├── ml/             preprocessing, PR-AUC-tuned XGBoost, metrics/CIs, registry
│       ├── federated/      client_service.py (isolated HTTP node), server.py, privacy.py (RDP)
│       ├── explainability/ TreeSHAP wrapper (train_fit background)
│       └── fairness/       group fairness metrics + bootstrap CIs
├── frontend/           React + TypeScript + Tailwind (Vite)
├── data/               raw / processed (train_pool.csv + eval_holdout.csv) / federated
├── models/             trained artifacts, preprocessor, metrics JSONs, MODEL_CARD.md
├── scripts/            data generation, preparation, Dirichlet partitioning, training, seeding
├── tests/              pytest suite (99 tests)
├── docker-compose.yml  db + backend (FL server) + 3 isolated FL client containers + frontend + prom/grafana
└── .env.example
```

### Evaluation & Model Selection Policy (Never Optimizes for Accuracy)

With a ~12.5% positive default rate, a trivial majority-class predictor achieves
**87.5% accuracy** while catching **0% of defaults**. Therefore:
- **Primary selection & promotion metric:** **PR-AUC** (Average Precision).
- **Secondary ranking metric:** **ROC-AUC**.
- **Operating threshold:** Selected on the disjoint `threshold` split (never holdout)
  via configurable business rules in `backend/app/config.py`:
  - `THRESHOLD_STRATEGY=precision_floor`: maximize recall subject to `precision >= TARGET_PRECISION_FLOOR` (default `0.50`), with **no** artificial `[0.15, 0.50]` clipping.
  - `THRESHOLD_STRATEGY=min_cost`: minimize expected cost (`COST_FN * FN + COST_FP * FP`).
- **Raw accuracy** is retained **only** inside `informational` metadata and is
  excluded from tuning, model-card headline tables, registry promotion, and UI headline cards.

---

## 3. Verified Holdout Evaluation (`data/processed/eval_holdout.csv`, 4,000 rows, Synthetic)

Evaluated on the untouched 4,000-row holdout (`holdout_hash = a65cb559af06ce6b`):

| Model | PR-AUC (95% CI) | ROC-AUC (95% CI) | Precision | Recall | Recall@P≥0.50 |
|---|---|---|---|---|---|
| **Centralized XGBoost (Calibrated)** | `0.6169` `[0.5825, 0.6607]` | `0.8998` `[0.8865, 0.9132]` | `0.5342` | `0.6880` | `0.7120` |
| **LogisticRegression Baseline** | `0.6342` `[0.5924, 0.6772]` | `0.9082` `[0.8962, 0.9184]` | `0.4979` | `0.7120` | `0.7060` |
| **Federated GBDT (10 rds, non-DP)** | `0.4934` `[0.4568, 0.5356]` | `0.8588` `[0.8425, 0.8739]` | `0.4321` | `0.5220` | `0.4600` |
| **Federated DP-FedAvg LogReg (σ=3.2, ε=2.22)** | `0.2444` `[0.2172, 0.2790]` | `0.6539` `[0.6276, 0.6746]` | `0.0000` | `0.0000` | `0.0640` |
| **Majority-Class Baseline** | `0.1250` `[0.1155, 0.1370]` | `0.5000` `[0.5000, 0.5000]` | `0.0000` | `0.0000` | `0.0000` |

### Privacy-Utility Tradeoff (Networked DP-FedAvg across 3 Dirichlet α=0.5 Non-IID Clients)

Partition heterogeneity (`label_rate_spread = 0.2753`): `bank_a` (`4,508` rows, `6.37%` pos),
`bank_b` (`4,683` rows, `31.22%` pos), `fintech_c` (`6,809` rows, `3.69%` pos).

| `noise_multiplier` (σ) | Rounds Completed | Cumulative ε (`δ=1e-5`) | PR-AUC | ROC-AUC | Recall@P≥0.50 |
|---|---|---|---|---|---|
| `0.0` (no DP noise) | 9 (early stop) | `None` | `0.6230` | `0.9052` | `0.6960` |
| `1.0` | 20 | `31.5129` | `0.5994` | `0.8970` | `0.6640` |
| `2.0` | 13 (early stop) | `10.3376` | `0.3024` | `0.7261` | `0.0680` |
| `3.2` (target ε ≤ 8) | 8 (early stop) | `4.6463` | `0.3454` | `0.7449` | `0.1560` |

---

## 4. Three roles

| Role | Can do | Cannot do |
|---|---|---|
| **Applicant** | register/login, complete profile, submit assessment, view own score/SHAP/history | see other applicants' data, institution data, or admin controls |
| **Institution** (`Bank A` / `Bank B` / `FinTech C`) | view own local node stats, own model metrics, federated round history, review consented applications | see another institution's raw data, start federated training, access admin |
| **Admin** | view platform stats, trigger centralized/federated training, promote challengers (PR-AUC gated), view fairness & drift | — |

All boundaries are enforced **server-side** and covered by `tests/test_authorization.py`.

---

## 5. Running locally (no Docker)

```bash
cd credai
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt

# 1. Data pipeline (synthetic by default; set DATA_SOURCE=homecredit for Kaggle data)
python scripts/generate_homecredit_like_data.py
python scripts/prepare_data.py
python scripts/generate_synthetic_data.py
python scripts/create_federated_clients.py

# 2. Train centralized XGBoost + baselines + MODEL_CARD.md
python scripts/train_baseline.py

# 3. Start 3 isolated federated client microservices (optional; in-process ASGI fallback used if unset)
CLIENT_ID=bank_a CLIENT_API_KEY=dev-key-bank-a CLIENT_DATA_DIR=data/federated uvicorn app.federated.client_service:app --port 8101 &
CLIENT_ID=bank_b CLIENT_API_KEY=dev-key-bank-b CLIENT_DATA_DIR=data/federated uvicorn app.federated.client_service:app --port 8102 &
CLIENT_ID=fintech_c CLIENT_API_KEY=dev-key-fintech-c CLIENT_DATA_DIR=data/federated uvicorn app.federated.client_service:app --port 8103 &

# 4. Run federated training
python scripts/train_federated.py --rounds 20 --noise-multiplier 3.2

# 5. Seed demo accounts and start API
python scripts/seed_demo_data.py
cd backend && uvicorn app.main:app --reload --port 8000
```

### Frontend & Tests

```bash
cd frontend && npm install --legacy-peer-deps && npm run dev   # http://localhost:5173
cd .. && pytest -q                                             # 99 tests pass
```

---

## 6. Running with Docker

`docker-compose.yml` defines `db` (Postgres 16), `backend` (FL server, **no** `data/federated` access), `fl-bank-a`, `fl-bank-b`, `fl-fintech-c` (each with its own isolated volume), `frontend`, `prometheus`, and `grafana`:

```bash
cp .env.example .env
docker compose up -d --build
```

---

## 7. Honesty & Scope

- The **CredAI Credit Score (300–850) is not an official credit-bureau score** (not CIBIL, not FICO).
- The **Loan Recommendation is an AI suggestion**, not a binding credit decision.
- Default metrics are computed on **synthetic** Home-Credit-schema data (`DATA_SOURCE=synthetic`).
- **Secure aggregation is NOT implemented**: individual client updates are protected by per-client joint L2 clipping + CSPRNG Gaussian DP noise + isolated container storage + API-key auth, not cryptographic MPC/SecAgg.
- Fairness metrics are empirical diagnostics on `CODE_GENDER` and `AGE_GROUP`, not legal certification.
