"""
Autonomous Federated Client Worker.

Simulates an isolated process/container holding exclusively its own private
dataset partition. Raw data NEVER crosses the process boundary -- only
clipped, differentially-private parameter updates are emitted.
"""
from pathlib import Path
from typing import Dict, Any, Optional
import numpy as np
import pandas as pd

from app.federated.local_model import LogisticRegressionNP
from app.federated.privacy import clip_weight_deltas, add_gaussian_noise
from app.ml.preprocessing import load_preprocessor, transform, TARGET_COL

ROOT = Path(__file__).resolve().parents[3]
FED_DIR = ROOT / "data" / "federated"


class FederatedClientWorker:
    def __init__(self, client_name: str, data_dir: Optional[Path] = None):
        self.client_name = client_name
        self.data_dir = data_dir or FED_DIR
        self.train_path = self.data_dir / f"{client_name}_train.csv"
        self.val_path = self.data_dir / f"{client_name}_val.csv"
        self._ct = None
        self._X_train = None
        self._y_train = None
        self._X_val = None
        self._y_val = None

    def _ensure_local_data_loaded(self):
        """Loads ONLY this client's isolated partition into worker memory."""
        if self._X_train is not None:
            return

        if not self.train_path.exists():
            raise FileNotFoundError(f"Client '{self.client_name}' missing partition: {self.train_path}")

        if self._ct is None:
            self._ct = load_preprocessor()

        train_df = pd.read_csv(self.train_path)
        val_df = pd.read_csv(self.val_path)

        self._X_train = transform(self._ct, train_df)
        self._y_train = train_df[TARGET_COL].to_numpy()
        self._X_val = transform(self._ct, val_df)
        self._y_val = val_df[TARGET_COL].to_numpy()

    @property
    def sample_count(self) -> int:
        self._ensure_local_data_loaded()
        return len(self._X_train)

    def execute_round(
        self,
        global_params: Dict[str, Any],
        local_epochs: int = 20,
        clip_norm: float = 1.0,
        noise_multiplier: float = 0.2,
        seed: int = 42,
    ) -> Dict[str, Any]:
        """
        Executes local training on client-side private data:
          1. Initializes local model from server global parameters.
          2. Performs local gradient descent on private partition.
          3. Computes parameter delta (w_local - w_global).
          4. Clips delta to clip_norm (L2 sensitivity bounding).
          5. Adds Gaussian noise for Differential Privacy.
          6. Returns updated parameters + local sample count.
        """
        self._ensure_local_data_loaded()
        n_features = self._X_train.shape[1]

        local_model = LogisticRegressionNP(n_features=n_features)
        local_model.set_params(global_params)

        # 1. Local training
        report = local_model.local_train(
            self._X_train,
            self._y_train,
            epochs=local_epochs,
            seed=seed,
        )
        local_params = local_model.get_params()

        # 2. Compute deltas
        w_delta = local_params["weights"] - global_params["weights"]
        b_delta = local_params["bias"] - global_params["bias"]

        # 3. DP clipping
        clipped_w_delta, w_norm = clip_weight_deltas(w_delta, clip_norm=clip_norm)
        clipped_b_delta = float(np.clip(b_delta, -clip_norm, clip_norm))

        # 4. DP Gaussian perturbation
        noisy_w_delta = add_gaussian_noise(
            clipped_w_delta,
            clip_norm=clip_norm,
            noise_multiplier=noise_multiplier,
            n_participants=1,
            seed=seed,
        )
        noisy_b_delta = float(add_gaussian_noise(
            np.array([clipped_b_delta]),
            clip_norm=clip_norm,
            noise_multiplier=noise_multiplier,
            n_participants=1,
            seed=seed + 1,
        )[0])

        final_weights = global_params["weights"] + noisy_w_delta
        final_bias = float(global_params["bias"] + noisy_b_delta)

        # Local validation evaluation
        from sklearn.metrics import average_precision_score, balanced_accuracy_score, roc_auc_score
        val_probs = local_model.predict_proba(self._X_val)
        val_preds = (val_probs >= 0.5).astype(int)
        has_both = len(np.unique(self._y_val)) >= 2
        val_pr = float(average_precision_score(self._y_val, val_probs)) if has_both else float(np.mean(self._y_val))
        val_roc = float(roc_auc_score(self._y_val, val_probs)) if has_both else 0.5
        val_bal_acc = float(balanced_accuracy_score(self._y_val, val_preds)) if has_both else 0.5

        return {
            "client_name": self.client_name,
            "sample_count": len(self._X_train),
            "params": {"weights": final_weights, "bias": final_bias},
            "local_loss": float(report.get("local_loss", 0.0)),
            "local_pr_auc": val_pr,
            "local_roc_auc": val_roc,
            "local_balanced_accuracy": val_bal_acc,
            "weight_l2_norm": float(w_norm),
            "dp_applied": True,
            "clip_norm": clip_norm,
        }

