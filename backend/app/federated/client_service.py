"""
Independent Federated Client Microservice (FastAPI).

Designed to run in its own isolated container (`fl-bank-a`, `fl-bank-b`, `fl-fintech-c`)
with its own private data volume. The central FL server communicates exclusively
over HTTP with per-institution API key authentication (`X-Institution-Api-Key`),
and NEVER has access to client CSV files or raw applicant rows.
"""
import base64
import hmac
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import xgboost as xgb
from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, balanced_accuracy_score, roc_auc_score

from app.config import settings
from app.federated.local_model import LogisticRegressionNP
from app.federated.privacy import add_gaussian_noise, clip_joint_deltas
from app.ml.metrics import select_decision_threshold
from app.ml.preprocessing import TARGET_COL, compute_preprocessor_hash, load_preprocessor, transform

ROOT = Path(__file__).resolve().parents[3]


def _get_client_id() -> str:
    return os.getenv("CLIENT_ID", "bank_a")


def _get_data_dir() -> Path:
    env_dir = os.getenv("CLIENT_DATA_DIR")
    if env_dir:
        return Path(env_dir)
    return ROOT / "data" / "federated"


def _get_expected_api_key() -> str:
    return os.getenv("FEDERATED_CLIENT_API_KEY", "")


class FederatedRoundRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    run_id: str
    round_number: int
    model_family: str = "logistic_regression"  # "logistic_regression" | "federated_gbdt"
    global_params: Dict[str, Any]
    preprocessor_hash: Optional[str] = None
    local_epochs: int = Field(default=10, ge=1, le=200)
    clip_norm: float = Field(default=1.0, gt=0.0)
    noise_multiplier: float = Field(default=3.2, ge=0.0)
    n_participants: int = Field(default=3, ge=1)
    deterministic_test_seed: Optional[int] = None


class GlobalEvalRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    model_family: str = "logistic_regression"
    global_params: Dict[str, Any]
    strategy: str = "precision_floor"
    target_precision: float = 0.50
    cost_fn: float = 5.0
    cost_fp: float = 1.0


class ClientNodeState:
    def __init__(self, client_id: Optional[str] = None, data_dir: Optional[Path] = None):
        self.client_id = client_id or _get_client_id()
        self.data_dir = data_dir or _get_data_dir()
        self._ct = None
        self._preprocessor_hash: Optional[str] = None
        self._X_train: Optional[np.ndarray] = None
        self._y_train: Optional[np.ndarray] = None
        self._X_val: Optional[np.ndarray] = None
        self._y_val: Optional[np.ndarray] = None

    def ensure_loaded(self) -> None:
        if self._X_train is not None:
            return
        train_path = self.data_dir / f"{self.client_id}_train.csv"
        val_path = self.data_dir / f"{self.client_id}_val.csv"
        if not train_path.exists() or not val_path.exists():
            raise FileNotFoundError(
                f"Client '{self.client_id}' partition missing in {self.data_dir}"
            )
        self._ct = load_preprocessor()
        self._preprocessor_hash = compute_preprocessor_hash(self._ct)
        train_df = pd.read_csv(train_path)
        val_df = pd.read_csv(val_path)
        self._X_train = transform(self._ct, train_df)
        self._y_train = train_df[TARGET_COL].to_numpy().astype(int)
        self._X_val = transform(self._ct, val_df)
        self._y_val = val_df[TARGET_COL].to_numpy().astype(int)

    @property
    def sample_count(self) -> int:
        self.ensure_loaded()
        return int(len(self._X_train))

    @property
    def val_count(self) -> int:
        self.ensure_loaded()
        return int(len(self._X_val))

    def execute_round(self, req: FederatedRoundRequest) -> Dict[str, Any]:
        self.ensure_loaded()
        if req.preprocessor_hash and req.preprocessor_hash != self._preprocessor_hash:
            raise HTTPException(
                status_code=409,
                detail=f"Preprocessor hash mismatch on client {self.client_id}: "
                       f"server={req.preprocessor_hash}, client={self._preprocessor_hash}",
            )

        if req.model_family == "federated_gbdt":
            return self._execute_gbdt_round(req)
        return self._execute_logreg_round(req)

    def _execute_logreg_round(self, req: FederatedRoundRequest) -> Dict[str, Any]:
        n_features = self._X_train.shape[1]
        init_w = np.asarray(req.global_params["weights"], dtype=float)
        init_b = float(req.global_params["bias"])
        if len(init_w) != n_features:
            raise HTTPException(status_code=400, detail=f"Feature dim mismatch: {len(init_w)} != {n_features}")

        local_model = LogisticRegressionNP(n_features=n_features)
        local_model.set_params({"weights": init_w, "bias": init_b})

        seed_train = req.deterministic_test_seed if req.deterministic_test_seed is not None else req.round_number
        report = local_model.local_train(
            self._X_train,
            self._y_train,
            epochs=req.local_epochs,
            seed=seed_train,
        )
        local_params = local_model.get_params()

        # Joint [weights, bias] delta clipping so bias sensitivity is bounded too
        w_delta = local_params["weights"] - init_w
        b_delta = local_params["bias"] - init_b
        clipped_w, clipped_b, orig_norm = clip_joint_deltas(w_delta, b_delta, clip_norm=req.clip_norm)

        # Cryptographically unpredictable Gaussian perturbation when deterministic_test_seed is None
        joint_clipped = np.concatenate([clipped_w, np.array([clipped_b])])
        noisy_joint = add_gaussian_noise(
            joint_clipped,
            clip_norm=req.clip_norm,
            noise_multiplier=req.noise_multiplier,
            n_participants=req.n_participants,
            seed=req.deterministic_test_seed,
        )
        final_weights = init_w + noisy_joint[:-1]
        final_bias = float(init_b + noisy_joint[-1])

        val_probs = local_model.predict_proba(self._X_val)
        val_preds = (val_probs >= 0.5).astype(int)
        has_both = len(np.unique(self._y_val)) >= 2

        return {
            "client_name": self.client_id,
            "model_family": "logistic_regression",
            "sample_count": int(len(self._X_train)),
            "val_count": int(len(self._X_val)),
            "params": {
                "weights": final_weights.tolist(),
                "bias": final_bias,
            },
            "local_loss": float(report["local_loss"]),
            "local_pr_auc": float(average_precision_score(self._y_val, val_probs)) if has_both else 0.0,
            "local_roc_auc": float(roc_auc_score(self._y_val, val_probs)) if has_both else 0.5,
            "local_balanced_accuracy": float(balanced_accuracy_score(self._y_val, val_preds)) if has_both else 0.5,
            "joint_l2_norm_before_clip": float(orig_norm),
            "dp_applied": req.noise_multiplier > 0,
            "clip_norm": req.clip_norm,
        }

    def _execute_gbdt_round(self, req: FederatedRoundRequest) -> Dict[str, Any]:
        """
        Trains a local XGBoost boosting stage on this client's private data and
        returns only the serialized booster JSON (no training rows or sample IDs).
        """
        scale_pos = float((self._y_train == 0).sum()) / max(float((self._y_train == 1).sum()), 1.0)
        booster_clf = xgb.XGBClassifier(
            n_estimators=15,
            max_depth=3,
            learning_rate=0.06,
            subsample=0.8,
            colsample_bytree=0.8,
            min_child_weight=10,
            reg_lambda=5.0,
            scale_pos_weight=scale_pos,
            eval_metric="aucpr",
            random_state=(req.deterministic_test_seed or 42) + req.round_number,
            n_jobs=1,
        )
        booster_clf.fit(self._X_train, self._y_train, verbose=False)

        with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
            booster_clf.save_model(tmp.name)
            model_bytes = Path(tmp.name).read_bytes()
        model_b64 = base64.b64encode(model_bytes).decode("ascii")

        val_probs = booster_clf.predict_proba(self._X_val)[:, 1]
        val_preds = (val_probs >= 0.5).astype(int)
        has_both = len(np.unique(self._y_val)) >= 2

        return {
            "client_name": self.client_id,
            "model_family": "federated_gbdt",
            "sample_count": int(len(self._X_train)),
            "val_count": int(len(self._X_val)),
            "params": {"booster_b64": model_b64},
            "local_loss": 0.0,
            "local_pr_auc": float(average_precision_score(self._y_val, val_probs)) if has_both else 0.0,
            "local_roc_auc": float(roc_auc_score(self._y_val, val_probs)) if has_both else 0.5,
            "local_balanced_accuracy": float(balanced_accuracy_score(self._y_val, val_preds)) if has_both else 0.5,
            "dp_applied": False,
            "note": "Federated GBDT exchanges serialized tree structures only; formal Gaussian DP applies to linear FedAvg.",
        }

    def evaluate_global_locally(self, req: GlobalEvalRequest) -> Dict[str, Any]:
        """
        Evaluates the current global model on this client's private validation set
        and returns ONLY scalar calibration & threshold parameters (zero rows/labels).
        """
        self.ensure_loaded()
        if req.model_family == "federated_gbdt":
            boosters_b64: List[str] = req.global_params.get("boosters_b64", [])
            if not boosters_b64:
                raw_probs = np.full(len(self._X_val), 0.125)
            else:
                preds_list = []
                for b64_str in boosters_b64:
                    clf = xgb.XGBClassifier()
                    with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
                        Path(tmp.name).write_bytes(base64.b64decode(b64_str))
                        clf.load_model(tmp.name)
                    preds_list.append(clf.predict_proba(self._X_val)[:, 1])
                raw_probs = np.mean(preds_list, axis=0)
        else:
            w = np.asarray(req.global_params["weights"], dtype=float)
            b = float(req.global_params["bias"])
            m = LogisticRegressionNP(n_features=len(w))
            m.set_params({"weights": w, "bias": b})
            raw_probs = m.predict_proba(self._X_val)

        # Fit 1D Platt calibrator on raw logit/prob -> 2 scalars only
        platt_coef, platt_intercept = 1.0, 0.0
        if len(np.unique(self._y_val)) >= 2:
            lr_cal = LogisticRegression()
            lr_cal.fit(raw_probs.reshape(-1, 1), self._y_val)
            platt_coef = float(lr_cal.coef_[0][0])
            platt_intercept = float(lr_cal.intercept_[0])
            cal_probs = lr_cal.predict_proba(raw_probs.reshape(-1, 1))[:, 1]
        else:
            cal_probs = raw_probs

        t_info = select_decision_threshold(
            self._y_val,
            cal_probs,
            strategy=req.strategy,
            target_precision=req.target_precision,
            cost_fn=req.cost_fn,
            cost_fp=req.cost_fp,
        )
        has_both = len(np.unique(self._y_val)) >= 2
        val_pr = float(average_precision_score(self._y_val, cal_probs)) if has_both else 0.0

        return {
            "client_name": self.client_id,
            "val_count": int(len(self._y_val)),
            "val_pr_auc": val_pr,
            "platt_coef": platt_coef,
            "platt_intercept": platt_intercept,
            "threshold": float(t_info["threshold"]),
            "rule_applied": t_info["rule_applied"],
        }


def create_client_app(
    client_id: Optional[str] = None,
    data_dir: Optional[Path] = None,
    api_key: Optional[str] = None,
) -> FastAPI:
    state = ClientNodeState(client_id=client_id, data_dir=data_dir)
    expected_key = api_key if api_key is not None else _get_expected_api_key()
    app = FastAPI(title=f"CredAI Federated Client ({state.client_id})")

    def _verify_auth(x_api_key: Optional[str]):
        if expected_key:
            if not x_api_key or not hmac.compare_digest(x_api_key, expected_key):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or missing institution API key.",
                )

    @app.get("/health")
    def health(x_institution_api_key: Optional[str] = Header(default=None)):
        _verify_auth(x_institution_api_key)
        state.ensure_loaded()
        return {
            "status": "ready",
            "client_id": state.client_id,
            "n_train": state.sample_count,
            "n_val": state.val_count,
            "preprocessor_hash": state._preprocessor_hash,
        }

    @app.post("/round")
    def run_round(
        req: FederatedRoundRequest,
        x_institution_api_key: Optional[str] = Header(default=None),
    ):
        _verify_auth(x_institution_api_key)
        return state.execute_round(req)

    @app.post("/evaluate")
    def evaluate_local(
        req: GlobalEvalRequest,
        x_institution_api_key: Optional[str] = Header(default=None),
    ):
        _verify_auth(x_institution_api_key)
        return state.evaluate_global_locally(req)

    return app


app = create_client_app()
