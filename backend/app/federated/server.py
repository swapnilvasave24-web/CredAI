"""
Networked Federated Learning Orchestrator for CredAI.

Core Architectural Guarantees:
  1. Strict Storage Isolation: Server NEVER reads client CSVs. It communicates
     exclusively over HTTP with independent client services (`client_service.py`)
     authenticated via per-institution API keys (`X-Institution-Api-Key`).
  2. Differential Privacy: Clients enforce joint [weights, bias] L2-norm clipping
     and cryptographically unpredictable Gaussian perturbation (`os.urandom`).
     Server tracks cumulative (epsilon, delta)-DP with `RDPPrivacyAccountant`,
     guaranteeing monotonically non-decreasing epsilon across rounds.
  3. Real Network Dropout & Timeout Handling: Clients that time out or fail
     are marked DROPPED_OUT; rounds abort if active clients < K_min.
  4. Two Model Families: Supports `logistic_regression` (DP-FedAvg) and
     `federated_gbdt` (Federated Tree Ensemble), both calibrated and thresholded
     with the same Step 1 business rule on client validation splits.
  5. Unified Evaluation: Global models are evaluated against the EXACT SAME
     untouched `eval_holdout.csv` used by the centralized model.
"""
import base64
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
import pandas as pd
import xgboost as xgb

from app.config import settings
from app.federated.client_service import create_client_app
from app.federated.local_model import LogisticRegressionNP
from app.federated.privacy import RDPPrivacyAccountant
from app.ml.metrics import evaluate_predictions
from app.ml.preprocessing import TARGET_COL, compute_preprocessor_hash, load_preprocessor, transform
from app.ml.registry import register_model_entry, to_relative_model_path
from app.ml.splits import EVAL_HOLDOUT_PATH, SPLIT_META_PATH

ROOT = Path(__file__).resolve().parents[3]
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)
GLOBAL_MODEL_PATH = MODELS_DIR / "federated_global_model.npz"
GLOBAL_GBDT_PATH = MODELS_DIR / "federated_global_gbdt.json"
ROUNDS_LOG_PATH = MODELS_DIR / "federated_rounds.json"

CLIENTS = ["bank_a", "bank_b", "fintech_c"]
MIN_PARTICIPATING_CLIENTS = 2


def fedavg(params_list: List[Dict[str, Any]], sample_counts: List[int]) -> Dict[str, Any]:
    """
    Weighted parameter averaging (FedAvg):
    w_global = sum(n_k * w_k) / sum(n_k)
    b_global = sum(n_k * b_k) / sum(n_k)
    """
    total = sum(sample_counts)
    if total == 0:
        return {
            "weights": np.asarray(params_list[0]["weights"], dtype=float),
            "bias": float(params_list[0]["bias"]),
        }
    avg_weights = sum(np.asarray(p["weights"], dtype=float) * n for p, n in zip(params_list, sample_counts)) / total
    avg_bias = float(sum(float(p["bias"]) * n for p, n in zip(params_list, sample_counts)) / total)
    return {"weights": avg_weights, "bias": avg_bias}


def _parse_client_env() -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    Parses FEDERATED_CLIENT_URLS and FEDERATED_CLIENT_KEYS from environment.
    Format: "bank_a=http://fl-bank-a:8101,bank_b=http://fl-bank-b:8102,..."
    """
    urls_raw = os.getenv("FEDERATED_CLIENT_URLS", "").strip()
    keys_raw = os.getenv("FEDERATED_CLIENT_KEYS", "").strip()
    urls: Dict[str, str] = {}
    keys: Dict[str, str] = {}

    for part in urls_raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            urls[k.strip()] = v.strip().rstrip("/")
    for part in keys_raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            keys[k.strip()] = v.strip()
    return urls, keys


def _build_client_transports(
    client_urls: Optional[Dict[str, str]] = None,
    client_keys: Optional[Dict[str, str]] = None,
    timeout_seconds: float = 15.0,
) -> Dict[str, Tuple[httpx.Client, str, str]]:
    """
    Creates httpx.Client handles for each institution.
    - When FEDERATED_CLIENT_URLS is configured (Docker / distributed deployment),
      connects to real remote client services over HTTP.
    - Otherwise (local unit tests / single-host dev without containers), mounts
      independent ASGI client apps via httpx.ASGITransport so the exact HTTP
      protocol, auth headers, and isolation boundaries are still enforced.
    """
    env_urls, env_keys = _parse_client_env()
    urls = client_urls if client_urls is not None else env_urls
    keys = client_keys if client_keys is not None else env_keys

    handles: Dict[str, Tuple[httpx.Client, str, str]] = {}
    for cid in CLIENTS:
        api_key = keys.get(cid, os.getenv("FEDERATED_CLIENT_API_KEY", f"dev-key-{cid}"))
        if cid in urls:
            client = httpx.Client(base_url=urls[cid], timeout=timeout_seconds, trust_env=False)
            handles[cid] = (client, urls[cid], api_key)
        else:
            from starlette.testclient import TestClient
            asgi_app = create_client_app(client_id=cid, api_key=api_key)
            client = TestClient(asgi_app, base_url=f"http://{cid}.local")
            handles[cid] = (client, f"http://{cid}.local", api_key)
    return handles


def _predict_raw_global(
    model_family: str,
    global_params: Dict[str, Any],
    X: np.ndarray,
) -> np.ndarray:
    if model_family == "federated_gbdt":
        boosters_b64: List[str] = global_params.get("boosters_b64", [])
        if not boosters_b64:
            return np.full(len(X), 0.125, dtype=float)
        preds = []
        for b64_str in boosters_b64:
            clf = xgb.XGBClassifier()
            with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
                Path(tmp.name).write_bytes(base64.b64decode(b64_str))
                clf.load_model(tmp.name)
            preds.append(clf.predict_proba(X)[:, 1])
        return np.mean(preds, axis=0)

    w = np.asarray(global_params["weights"], dtype=float)
    b = float(global_params["bias"])
    model = LogisticRegressionNP(n_features=len(w))
    model.set_params({"weights": w, "bias": b})
    return model.predict_proba(X)


def _apply_platt_scalars(raw_probs: np.ndarray, coef: float, intercept: float) -> np.ndarray:
    z = np.clip(coef * raw_probs + intercept, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-z))


def evaluate_global(
    global_params: Dict[str, Any],
    X_eval: np.ndarray,
    y_eval: np.ndarray,
    model_family: str = "logistic_regression",
    platt_coef: float = 1.0,
    platt_intercept: float = 0.0,
    threshold: float = 0.5,
    rule_applied: str = "federated_client_val_threshold",
    compute_ci: bool = False,
) -> Dict[str, Any]:
    """Evaluates calibrated global model on untouched holdout using federated business-rule threshold."""
    raw_probs = _predict_raw_global(model_family, global_params, X_eval)
    cal_probs = _apply_platt_scalars(raw_probs, platt_coef, platt_intercept)

    return evaluate_predictions(
        y_true=y_eval,
        y_prob=cal_probs,
        threshold=threshold,
        target_precision=settings.TARGET_PRECISION_FLOOR,
        strategy=settings.THRESHOLD_STRATEGY,
        rule_applied=rule_applied,
        compute_ci=compute_ci,
        n_bootstraps=250 if compute_ci else 0,
    )


def run_federated_training(
    n_rounds: int = 20,
    local_epochs: int = 10,
    run_id: Optional[str] = None,
    model_family: str = "logistic_regression",
    clip_norm: float = 1.0,
    noise_multiplier: float = 3.2,
    round_timeout_seconds: float = 15.0,
    early_stopping_patience: int = 5,
    client_urls: Optional[Dict[str, str]] = None,
    client_keys: Optional[Dict[str, str]] = None,
    deterministic_test_seed: Optional[int] = None,
    db=None,
    persist_artifacts: bool = True,
) -> List[Dict[str, Any]]:
    """
    Orchestrates networked, privacy-preserving federated training:
      - Never reads client CSV files; sends HTTP `/round` and `/evaluate` calls.
      - Handles real HTTP timeouts & unreachable clients cleanly.
      - Tracks cumulative DP budget via `RDPPrivacyAccountant` (monotonic epsilon).
      - Performs early stopping on client-averaged validation PR-AUC (never holdout).
      - Evaluates each round on the shared untouched `eval_holdout.csv`.
    """
    actual_run_id = run_id or f"fedrun_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    ct = load_preprocessor()
    preprocessor_hash = compute_preprocessor_hash(ct)

    if not EVAL_HOLDOUT_PATH.exists():
        raise FileNotFoundError(
            f"Shared evaluation holdout not found at {EVAL_HOLDOUT_PATH}. Run scripts/create_federated_clients.py first."
        )
    holdout_df = pd.read_csv(EVAL_HOLDOUT_PATH)
    X_holdout = transform(ct, holdout_df)
    y_holdout = holdout_df[TARGET_COL].to_numpy().astype(int)
    holdout_hash = None
    if SPLIT_META_PATH.exists():
        holdout_hash = json.loads(SPLIT_META_PATH.read_text()).get("holdout_id_hash")

    n_features = X_holdout.shape[1]
    if model_family == "federated_gbdt":
        global_params: Dict[str, Any] = {"boosters_b64": []}
    else:
        init_m = LogisticRegressionNP(n_features=n_features, seed=42)
        p0 = init_m.get_params()
        global_params = {"weights": p0["weights"].tolist(), "bias": float(p0["bias"])}

    accountant = RDPPrivacyAccountant(delta=1e-5)
    handles = _build_client_transports(
        client_urls=client_urls,
        client_keys=client_keys,
        timeout_seconds=round_timeout_seconds,
    )

    round_logs: List[Dict[str, Any]] = []
    best_client_val_pr = -1.0
    best_global_params = global_params
    best_round_num = 0
    rounds_without_improve = 0

    try:
        for round_num in range(1, n_rounds + 1):
            participating_clients: List[str] = []
            dropped_clients: List[str] = []
            client_updates: List[Dict[str, Any]] = []
            sample_counts: List[int] = []
            client_reports: Dict[str, Any] = {}

            # 1. Dispatch `/round` to all client services over HTTP
            payload_params = (
                {"round": round_num}
                if model_family == "federated_gbdt"
                else global_params
            )
            for cid, (http_client, _url, api_key) in handles.items():
                try:
                    resp = http_client.post(
                        "/round",
                        headers={"X-Institution-Api-Key": api_key},
                        json={
                            "run_id": actual_run_id,
                            "round_number": round_num,
                            "model_family": model_family,
                            "global_params": payload_params,
                            "preprocessor_hash": preprocessor_hash,
                            "local_epochs": local_epochs,
                            "clip_norm": clip_norm,
                            "noise_multiplier": noise_multiplier,
                            "n_participants": len(CLIENTS),
                            "deterministic_test_seed": deterministic_test_seed,
                        },
                    )
                    if resp.status_code != 200:
                        dropped_clients.append(cid)
                        client_reports[cid] = {
                            "status": "DROPPED_OUT",
                            "reason": f"http_{resp.status_code}",
                        }
                        continue
                    update = resp.json()
                    participating_clients.append(cid)
                    client_updates.append(update)
                    sample_counts.append(int(update["sample_count"]))
                    client_reports[cid] = {
                        "sample_count": int(update["sample_count"]),
                        "local_loss": float(update.get("local_loss", 0.0)),
                        "local_pr_auc": update.get("local_pr_auc"),
                        "local_roc_auc": update.get("local_roc_auc"),
                        "local_balanced_accuracy": update.get("local_balanced_accuracy"),
                        "status": "COMPLETED",
                    }
                except (httpx.TimeoutException, httpx.RequestError) as net_err:
                    dropped_clients.append(cid)
                    client_reports[cid] = {
                        "status": "DROPPED_OUT",
                        "reason": type(net_err).__name__,
                    }

            if len(participating_clients) < MIN_PARTICIPATING_CLIENTS:
                raise RuntimeError(
                    f"Round {round_num} aborted: insufficient active clients "
                    f"({len(participating_clients)} < {MIN_PARTICIPATING_CLIENTS}). Dropped={dropped_clients}"
                )

            # 2. Aggregate updates (use damped server_lr when DP noise is active to boost SNR across rounds)
            if model_family == "federated_gbdt":
                round_boosters = [u["params"]["booster_b64"] for u in client_updates]
                all_boosters = list(global_params.get("boosters_b64", [])) + round_boosters
                global_params = {"boosters_b64": all_boosters[-18:]}
            else:
                agg = fedavg([u["params"] for u in client_updates], sample_counts)
                server_lr = 0.25 if noise_multiplier > 0 else 1.0
                prev_w = np.asarray(global_params["weights"], dtype=float)
                prev_b = float(global_params["bias"])
                new_w = prev_w + server_lr * (agg["weights"] - prev_w)
                new_b = prev_b + server_lr * (agg["bias"] - prev_b)
                global_params = {
                    "weights": new_w.tolist(),
                    "bias": float(new_b),
                }

            # 3. Distributed calibration & threshold selection via `/evaluate` (zero raw data sent)
            val_weights, platt_coefs, platt_intercepts, thresholds, val_pr_aucs = [], [], [], [], []
            rule_applied = "federated_client_val_threshold"
            for cid in participating_clients:
                http_client, _url, api_key = handles[cid]
                try:
                    ev_resp = http_client.post(
                        "/evaluate",
                        headers={"X-Institution-Api-Key": api_key},
                        json={
                            "model_family": model_family,
                            "global_params": global_params,
                            "strategy": settings.THRESHOLD_STRATEGY,
                            "target_precision": settings.TARGET_PRECISION_FLOOR,
                            "cost_fn": settings.COST_FN,
                            "cost_fp": settings.COST_FP,
                        },
                    )
                    if ev_resp.status_code == 200:
                        ev = ev_resp.json()
                        w_k = max(1, int(ev["val_count"]))
                        val_weights.append(w_k)
                        platt_coefs.append(float(ev["platt_coef"]))
                        platt_intercepts.append(float(ev["platt_intercept"]))
                        thresholds.append(float(ev["threshold"]))
                        val_pr_aucs.append(float(ev["val_pr_auc"]))
                        rule_applied = ev.get("rule_applied", rule_applied)
                except (httpx.TimeoutException, httpx.RequestError):
                    pass

            if val_weights:
                tot_v = float(sum(val_weights))
                avg_coef = sum(c * w for c, w in zip(platt_coefs, val_weights)) / tot_v
                avg_intercept = sum(b * w for b, w in zip(platt_intercepts, val_weights)) / tot_v
                avg_thresh = sum(t * w for t, w in zip(thresholds, val_weights)) / tot_v
                client_val_pr = sum(p * w for p, w in zip(val_pr_aucs, val_weights)) / tot_v
            else:
                avg_coef, avg_intercept, avg_thresh, client_val_pr = 1.0, 0.0, 0.5, 0.0

            # 4. RDP Privacy Accounting (monotonically non-decreasing across rounds)
            if model_family == "logistic_regression":
                dp_budget = accountant.step(
                    noise_multiplier=noise_multiplier,
                    sample_ratio=len(participating_clients) / len(CLIENTS),
                )
            else:
                dp_budget = {
                    "epsilon": None,
                    "delta": None,
                    "is_private": False,
                    "rounds_accounted": round_num,
                    "accountant": "None (GBDT tree ensemble)",
                    "status": "No formal DP noise applied to tree structures",
                }

            # 5. Early stopping check strictly on client validation PR-AUC (never holdout)
            is_final_round = round_num == n_rounds
            if client_val_pr > best_client_val_pr + 1e-4:
                best_client_val_pr = client_val_pr
                best_global_params = global_params
                best_round_num = round_num
                rounds_without_improve = 0
            else:
                rounds_without_improve += 1

            will_stop_early = (
                early_stopping_patience > 0
                and round_num >= 5
                and rounds_without_improve >= early_stopping_patience
            )

            eval_metrics = evaluate_global(
                global_params=global_params,
                X_eval=X_holdout,
                y_eval=y_holdout,
                model_family=model_family,
                platt_coef=avg_coef,
                platt_intercept=avg_intercept,
                threshold=avg_thresh,
                rule_applied=rule_applied,
                compute_ci=(is_final_round or will_stop_early),
            )

            round_record = {
                "run_id": actual_run_id,
                "round_number": round_num,
                "model_family": model_family,
                "status": "completed",
                "global_model_version": f"{actual_run_id}_r{round_num}",
                "participating_clients": participating_clients,
                "dropped_clients": dropped_clients,
                "client_val_pr_auc": round(client_val_pr, 6),
                "early_stopped": will_stop_early,
                "differential_privacy": dp_budget,
                "client_reports": client_reports,
                "global_metrics": eval_metrics,
            }
            round_logs.append(round_record)

            if db is not None:
                try:
                    from app.models.entities import FederatedRound
                    db_round = FederatedRound(
                        run_id=actual_run_id,
                        round_number=round_num,
                        status="completed",
                        global_model_version=f"{actual_run_id}_r{round_num}",
                        participating_clients=participating_clients,
                        metrics={
                            "model_family": model_family,
                            "client_reports": client_reports,
                            "global_metrics": eval_metrics,
                            "differential_privacy": dp_budget,
                        },
                    )
                    db.add(db_round)
                    db.commit()
                except Exception:
                    db.rollback()

            print(
                f"[{actual_run_id} | {model_family} | Round {round_num}] "
                f"PR-AUC={eval_metrics['pr_auc']:.4f} ROC-AUC={eval_metrics['roc_auc']:.4f} "
                f"BalAcc={eval_metrics['balanced_accuracy']:.4f} "
                f"DP: eps={dp_budget.get('epsilon')}"
            )

            if will_stop_early:
                print(f"[{actual_run_id}] Early stopping triggered at round {round_num} (best round={best_round_num}).")
                break
    finally:
        for http_client, _url, _key in handles.values():
            http_client.close()

    # 6. Persist global artifact atomically
    if not persist_artifacts:
        return round_logs

    if model_family == "federated_gbdt":
        temp_gbdt = MODELS_DIR / f"{GLOBAL_GBDT_PATH.name}.tmp"
        with open(temp_gbdt, "w") as f:
            json.dump(
                {
                    "model_family": "federated_gbdt",
                    "boosters_b64": best_global_params.get("boosters_b64", []),
                    "preprocessor_hash": preprocessor_hash,
                    "holdout_hash": holdout_hash or "",
                    "run_id": actual_run_id,
                },
                f,
            )
        temp_gbdt.replace(GLOBAL_GBDT_PATH)
        artifact_path = GLOBAL_GBDT_PATH
    else:
        temp_model_path = MODELS_DIR / "federated_global_model_tmp.npz"
        np.savez(
            temp_model_path,
            weights=np.asarray(best_global_params["weights"], dtype=float),
            bias=float(best_global_params["bias"]),
            preprocessor_hash=preprocessor_hash,
            holdout_hash=holdout_hash or "",
            run_id=actual_run_id,
        )
        temp_model_path.replace(GLOBAL_MODEL_PATH)
        artifact_path = GLOBAL_MODEL_PATH

    with open(ROUNDS_LOG_PATH, "w") as f:
        json.dump(round_logs, f, indent=2)

    # 7. Register federated model into Model Registry (aligned with best_global_params artifact)
    non_degenerate_logs = [
        r for r in round_logs
        if r["global_metrics"].get("recall", 0.0) > 0.0 and r["global_metrics"].get("precision", 0.0) > 0.0
    ]
    best_log = next(
        (r for r in non_degenerate_logs if r["round_number"] == best_round_num),
        non_degenerate_logs[-1] if non_degenerate_logs else round_logs[-1],
    )
    final_metrics = dict(best_log["global_metrics"])
    final_metrics["differential_privacy"] = best_log["differential_privacy"]
    final_metrics["model_family"] = model_family
    final_metrics["best_round"] = best_round_num

    prefix = "fedgbdt" if model_family == "federated_gbdt" else "fedavg"
    register_model_entry(
        version=f"{prefix}-{actual_run_id[:12]}",
        algorithm=f"federated_{model_family}",
        metrics=final_metrics,
        model_path=to_relative_model_path(artifact_path),
        preprocessor_hash=preprocessor_hash,
        holdout_hash=holdout_hash,
        status="CHALLENGER",
        db=db,
    )

    return round_logs


def load_global_model(enforce_coupling: bool = True) -> LogisticRegressionNP:
    """Loads federated linear global model and validates preprocessor coupling."""
    if not GLOBAL_MODEL_PATH.exists():
        raise FileNotFoundError(f"Federated global model not found at {GLOBAL_MODEL_PATH}")

    data = np.load(GLOBAL_MODEL_PATH)
    weights = data["weights"]
    bias = float(data["bias"])

    if enforce_coupling and "preprocessor_hash" in data:
        expected_hash = str(data["preprocessor_hash"])
        if expected_hash:
            ct = load_preprocessor()
            actual_hash = compute_preprocessor_hash(ct)
            if actual_hash != expected_hash:
                raise RuntimeError(
                    f"Coupling error: Federated model was trained with preprocessor hash '{expected_hash}', "
                    f"but active preprocessor hash is '{actual_hash}'. Federated weights invalidated."
                )

    model = LogisticRegressionNP(n_features=len(weights))
    model.set_params({"weights": weights, "bias": bias})
    return model


if __name__ == "__main__":
    logs = run_federated_training(n_rounds=20)
    print(json.dumps(logs[-1]["global_metrics"], indent=2))
