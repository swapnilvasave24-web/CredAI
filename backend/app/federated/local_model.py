"""
Local model used by each federated client (Bank A / Bank B / FinTech C):
a logistic-regression classifier trained with mini-batch gradient descent,
implemented directly in NumPy so weights are trivially serializable
plain arrays -- exactly what gets exchanged with the FedAvg server.

The federated mechanics (weight averaging by FedAvg, multi-round
orchestration, local-only raw data) ensure clients train locally on
their respective data partitions while the central orchestrator aggregates
weight updates.
"""
import numpy as np


class LogisticRegressionNP:
    def __init__(self, n_features: int, seed: int = 42):
        rng = np.random.default_rng(seed)
        self.weights = rng.normal(0, 0.01, size=n_features)
        self.bias = 0.0

    def get_params(self):
        return {"weights": self.weights.copy(), "bias": self.bias}

    def set_params(self, params):
        self.weights = params["weights"].copy()
        self.bias = float(params["bias"])

    @staticmethod
    def _sigmoid(z):
        return 1 / (1 + np.exp(-np.clip(z, -30, 30)))

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        return self._sigmoid(X @ self.weights + self.bias)

    def local_train(self, X: np.ndarray, y: np.ndarray, epochs: int = 20,
                     lr: float = 0.1, batch_size: int = 64, l2: float = 1e-3,
                     seed: int = 0) -> dict:
        """Trains starting from current weights (which were just set from the
        global model), returns updated params + local eval metrics."""
        rng = np.random.default_rng(seed)
        n = len(X)
        pos_weight = (y == 0).sum() / max((y == 1).sum(), 1)
        sample_weight = np.where(y == 1, pos_weight, 1.0)

        for _ in range(epochs):
            idx = rng.permutation(n)
            for start in range(0, n, batch_size):
                batch_idx = idx[start:start + batch_size]
                xb, yb, wb = X[batch_idx], y[batch_idx], sample_weight[batch_idx]
                preds = self.predict_proba(xb)
                error = (preds - yb) * wb
                grad_w = xb.T @ error / len(batch_idx) + l2 * self.weights
                grad_b = error.mean()
                self.weights -= lr * grad_w
                self.bias -= lr * grad_b

        final_preds = self.predict_proba(X)
        loss = -np.mean(
            sample_weight * (y * np.log(final_preds + 1e-9) + (1 - y) * np.log(1 - final_preds + 1e-9))
        )
        from sklearn.metrics import average_precision_score, balanced_accuracy_score, roc_auc_score
        y_bin = (final_preds >= 0.5).astype(int)
        has_both = len(np.unique(y)) >= 2
        pr_auc = float(average_precision_score(y, final_preds)) if has_both else float(np.mean(y))
        roc_auc = float(roc_auc_score(y, final_preds)) if has_both else 0.5
        bal_acc = float(balanced_accuracy_score(y, y_bin)) if has_both else 0.5
        return {
            "local_loss": float(loss),
            "local_pr_auc": pr_auc,
            "local_roc_auc": roc_auc,
            "local_balanced_accuracy": bal_acc,
            "n_samples": int(n),
        }
