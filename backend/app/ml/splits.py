"""
Unified split manager for CredAI.

CRITICAL INTEGRITY INVARIANT:
One split definition is shared by the centralized and federated pipelines.
No federated client is ever permitted to train on any row in the evaluation holdout.
Both centralized and federated models are evaluated on the exact same untouched holdout.
"""
import json
import hashlib
from pathlib import Path
from typing import Tuple
import pandas as pd
from sklearn.model_selection import StratifiedKFold, train_test_split

ROOT = Path(__file__).resolve().parents[3]
PROCESSED_DIR = ROOT / "data" / "processed"
MODELS_DIR = ROOT / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

TRAIN_POOL_PATH = PROCESSED_DIR / "train_pool.csv"
EVAL_HOLDOUT_PATH = PROCESSED_DIR / "eval_holdout.csv"
SPLIT_META_PATH = MODELS_DIR / "split_definition.json"

SEED = 42
HOLDOUT_FRACTION = 0.20


def get_holdout_ids_hash(holdout_ids: list) -> str:
    sorted_str = ",".join(str(x) for x in sorted(holdout_ids))
    return hashlib.sha256(sorted_str.encode("utf-8")).hexdigest()[:16]


def create_or_load_splits(
    df: pd.DataFrame,
    force_recreate: bool = False,
    holdout_fraction: float = HOLDOUT_FRACTION,
    seed: int = SEED,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Creates or loads the shared train_pool and eval_holdout splits.
    Ensures disjointness between training data and evaluation holdout.
    """
    if not force_recreate and TRAIN_POOL_PATH.exists() and EVAL_HOLDOUT_PATH.exists():
        train_pool = pd.read_csv(TRAIN_POOL_PATH)
        eval_holdout = pd.read_csv(EVAL_HOLDOUT_PATH)
        # Verify disjointness
        id_col = "applicant_id" if "applicant_id" in train_pool.columns else "SK_ID_CURR"
        train_ids = set(train_pool[id_col])
        holdout_ids = set(eval_holdout[id_col])
        overlap = train_ids.intersection(holdout_ids)
        if overlap:
            raise RuntimeError(f"Data leakage detected! {len(overlap)} IDs present in both train and holdout splits.")
        return train_pool, eval_holdout

    id_col = "applicant_id" if "applicant_id" in df.columns else "SK_ID_CURR"
    target_col = "TARGET"

    if target_col in df.columns and df[target_col].nunique() > 1:
        train_pool, eval_holdout = train_test_split(
            df,
            test_size=holdout_fraction,
            random_state=seed,
            stratify=df[target_col],
        )
    else:
        train_pool, eval_holdout = train_test_split(
            df,
            test_size=holdout_fraction,
            random_state=seed,
        )

    # Reset indices
    train_pool = train_pool.reset_index(drop=True)
    eval_holdout = eval_holdout.reset_index(drop=True)

    # Disjointness assert
    train_ids = set(train_pool[id_col])
    holdout_ids = set(eval_holdout[id_col])
    assert train_ids.isdisjoint(holdout_ids), "Evaluation holdout must be completely disjoint from training pool!"

    # Save to disk
    train_pool.to_csv(TRAIN_POOL_PATH, index=False)
    eval_holdout.to_csv(EVAL_HOLDOUT_PATH, index=False)

    metadata = {
        "split_type": "stratified_holdout",
        "total_rows": len(df),
        "train_pool_rows": len(train_pool),
        "eval_holdout_rows": len(eval_holdout),
        "holdout_fraction": holdout_fraction,
        "seed": seed,
        "holdout_id_hash": get_holdout_ids_hash(list(holdout_ids)),
        "target_rate_train": float(train_pool[target_col].mean()) if target_col in train_pool else None,
        "target_rate_holdout": float(eval_holdout[target_col].mean()) if target_col in eval_holdout else None,
    }
    with open(SPLIT_META_PATH, "w") as f:
        json.dump(metadata, f, indent=2)

    return train_pool, eval_holdout

