"""Runs networked federated training (FedAvg / FedGBDT across Bank A / Bank B / FinTech C)."""
import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.federated.server import run_federated_training

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--local-epochs", type=int, default=10)
    parser.add_argument("--model-family", type=str, default="logistic_regression", choices=["logistic_regression", "federated_gbdt"])
    parser.add_argument("--clip-norm", type=float, default=1.0)
    parser.add_argument("--noise-multiplier", type=float, default=3.2)
    parser.add_argument("--patience", type=int, default=5)
    args = parser.parse_args()

    logs = run_federated_training(
        n_rounds=args.rounds,
        local_epochs=args.local_epochs,
        model_family=args.model_family,
        clip_norm=args.clip_norm,
        noise_multiplier=args.noise_multiplier,
        early_stopping_patience=args.patience,
    )
    print("\nFinal round summary:")
    print(json.dumps(logs[-1], indent=2, default=str))
