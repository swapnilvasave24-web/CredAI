"""
Tests for ML model, credit scoring, SHAP, and preprocessing.
All assertions use real model outputs -- nothing is hard-coded.
"""
import pytest
import sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ml.credit_score import (
    build_credit_result, probability_to_score, risk_level, loan_recommendation,
    SCORE_MIN, SCORE_MAX
)


# ─── Credit score calculation unit tests ────────────────────────────────────

def test_score_range():
    for prob in np.linspace(0, 1, 21):
        score = probability_to_score(prob)
        assert SCORE_MIN <= score <= SCORE_MAX, f"Score {score} out of range for prob={prob}"


def test_score_monotone_decreasing():
    """Higher default probability must produce lower CredAI score."""
    probs = np.linspace(0.01, 0.99, 20)
    scores = [probability_to_score(p) for p in probs]
    for i in range(len(scores) - 1):
        assert scores[i] >= scores[i + 1], (
            f"Score not monotone: score({probs[i]:.2f})={scores[i]} > score({probs[i+1]:.2f})={scores[i+1]}"
        )


def test_risk_levels():
    assert risk_level(0.05) == "LOW_RISK"
    assert risk_level(0.10) == "LOW_RISK"
    assert risk_level(0.11) == "MEDIUM_RISK"
    assert risk_level(0.35) == "MEDIUM_RISK"
    assert risk_level(0.36) == "HIGH_RISK"
    assert risk_level(0.99) == "HIGH_RISK"


def test_recommendation_levels():
    assert loan_recommendation(0.05, threshold=0.15) == "ELIGIBLE"
    assert loan_recommendation(0.15, threshold=0.15) == "ELIGIBLE"
    assert loan_recommendation(0.20, threshold=0.15) == "REVIEW_REQUIRED"
    assert loan_recommendation(0.40, threshold=0.15) == "NOT_ELIGIBLE"


def test_build_credit_result_roundtrip():
    result = build_credit_result(0.08)
    assert result.risk_level == "LOW_RISK"
    assert result.recommendation == "ELIGIBLE"
    assert SCORE_MIN <= result.credit_score <= SCORE_MAX
    assert 0 <= result.default_probability <= 1


def test_edge_case_zero_prob():
    r = build_credit_result(0.0)
    assert r.credit_score == SCORE_MAX
    assert r.risk_level == "LOW_RISK"


def test_edge_case_one_prob():
    r = build_credit_result(1.0)
    assert r.credit_score == SCORE_MIN
    assert r.risk_level == "HIGH_RISK"
    assert r.recommendation == "NOT_ELIGIBLE"


# ─── Preprocessing unit tests ───────────────────────────────────────────────

def test_preprocessor_loads():
    from app.ml.preprocessing import load_preprocessor
    ct = load_preprocessor()
    assert ct is not None


def test_transform_produces_float_array():
    from app.ml.preprocessing import load_preprocessor, transform, NUMERIC_FEATURES, CATEGORICAL_FEATURES
    ct = load_preprocessor()
    row = pd.DataFrame([{
        "AMT_INCOME_TOTAL": 600000, "AMT_CREDIT": 400000, "AMT_ANNUITY": 12000,
        "EXT_SOURCE_1": 0.7, "EXT_SOURCE_2": 0.65, "EXT_SOURCE_3": 0.6,
        "BUREAU_LOAN_COUNT": 2, "BUREAU_OVERDUE_RATIO": 0.05,
        "PREV_APPLICATION_COUNT": 1, "PREV_APPROVAL_RATE": 0.9,
        "INSTALLMENT_LATE_RATIO": 0.02, "INSTALLMENT_AVG_DAYS_LATE": 1.0,
        "DEBT_TO_INCOME": 0.67, "ANNUITY_TO_INCOME": 0.02, "CREDIT_TERM": 33.3,
        "EMPLOYED_YEARS": 5.0, "AGE_YEARS": 35.0, "EMPLOYED_TO_AGE_RATIO": 0.143,
        "syn_upi_txn_count_monthly": 40, "syn_avg_txn_amount": 1500,
        "syn_txn_consistency": 0.8, "syn_utility_payment_reliability": 0.9,
        "syn_monthly_savings_rate": 0.15, "syn_income_stability_score": 0.75,
        "NAME_EDUCATION_TYPE": "Higher education", "NAME_FAMILY_STATUS": "Married",
        "NAME_HOUSING_TYPE": "House / apartment", "NAME_INCOME_TYPE": "Working",
    }])
    X = transform(ct, row)
    assert X.shape[0] == 1
    assert X.dtype in (np.float32, np.float64)
    assert not np.isnan(X).any()


# ─── Live model prediction tests ────────────────────────────────────────────

def test_model_predicts_low_risk_for_good_profile():
    from app.ml.train import load_model
    from app.ml.preprocessing import load_preprocessor, transform
    model = load_model()
    ct = load_preprocessor()
    row = pd.DataFrame([{
        "AMT_INCOME_TOTAL": 720000, "AMT_CREDIT": 300000, "AMT_ANNUITY": 10000,
        "EXT_SOURCE_1": 0.82, "EXT_SOURCE_2": 0.79, "EXT_SOURCE_3": 0.75,
        "BUREAU_LOAN_COUNT": 1, "BUREAU_OVERDUE_RATIO": 0.0,
        "PREV_APPLICATION_COUNT": 1, "PREV_APPROVAL_RATE": 1.0,
        "INSTALLMENT_LATE_RATIO": 0.0, "INSTALLMENT_AVG_DAYS_LATE": 0.0,
        "DEBT_TO_INCOME": 0.42, "ANNUITY_TO_INCOME": 0.014, "CREDIT_TERM": 30.0,
        "EMPLOYED_YEARS": 10.0, "AGE_YEARS": 42.0, "EMPLOYED_TO_AGE_RATIO": 0.24,
        "syn_upi_txn_count_monthly": 50, "syn_avg_txn_amount": 2000,
        "syn_txn_consistency": 0.95, "syn_utility_payment_reliability": 0.97,
        "syn_monthly_savings_rate": 0.22, "syn_income_stability_score": 0.90,
        "NAME_EDUCATION_TYPE": "Higher education", "NAME_FAMILY_STATUS": "Married",
        "NAME_HOUSING_TYPE": "House / apartment", "NAME_INCOME_TYPE": "Working",
    }])
    prob = float(model.predict_proba(transform(ct, row))[:, 1][0])
    assert prob < 0.3, f"Expected low risk probability, got {prob:.4f}"


def test_model_predicts_high_risk_for_bad_profile():
    from app.ml.train import load_model
    from app.ml.preprocessing import load_preprocessor, transform
    model = load_model()
    ct = load_preprocessor()
    row = pd.DataFrame([{
        "AMT_INCOME_TOTAL": 120000, "AMT_CREDIT": 900000, "AMT_ANNUITY": 40000,
        "EXT_SOURCE_1": 0.05, "EXT_SOURCE_2": 0.04, "EXT_SOURCE_3": 0.06,
        "BUREAU_LOAN_COUNT": 10, "BUREAU_OVERDUE_RATIO": 0.75,
        "PREV_APPLICATION_COUNT": 7, "PREV_APPROVAL_RATE": 0.05,
        "INSTALLMENT_LATE_RATIO": 0.85, "INSTALLMENT_AVG_DAYS_LATE": 35.0,
        "DEBT_TO_INCOME": 7.5, "ANNUITY_TO_INCOME": 0.33, "CREDIT_TERM": 22.5,
        "EMPLOYED_YEARS": 0.1, "AGE_YEARS": 24.0, "EMPLOYED_TO_AGE_RATIO": 0.004,
        "syn_upi_txn_count_monthly": 0, "syn_avg_txn_amount": 0,
        "syn_txn_consistency": 0.03, "syn_utility_payment_reliability": 0.02,
        "syn_monthly_savings_rate": 0.0, "syn_income_stability_score": 0.02,
        "NAME_EDUCATION_TYPE": "Lower secondary", "NAME_FAMILY_STATUS": "Single / not married",
        "NAME_HOUSING_TYPE": "Rented apartment", "NAME_INCOME_TYPE": "Self-employed",
    }])
    prob = float(model.predict_proba(transform(ct, row))[:, 1][0])
    assert prob > 0.5, f"Expected high risk probability, got {prob:.4f}"


# ─── SHAP tests ─────────────────────────────────────────────────────────────

def test_shap_returns_correct_structure():
    from app.ml.train import load_model
    from app.ml.preprocessing import load_preprocessor
    from app.explainability.shap_explainer import get_explainer, explain_instance
    import pandas as pd

    model = load_model()
    ct = load_preprocessor()
    holdout_path = Path(__file__).resolve().parents[1] / "data" / "processed" / "eval_holdout.csv"
    bg_path = Path(__file__).resolve().parents[1] / "models" / "shap_background.csv"
    holdout = pd.read_csv(holdout_path)
    bg_df = pd.read_csv(bg_path) if bg_path.exists() else None
    explainer, _ = get_explainer(model, bg_df)

    row = holdout.head(1).copy()
    result = explain_instance(model, ct, explainer, row)

    assert "top_contributors" in result
    assert "base_value" in result
    assert len(result["top_contributors"]) > 0
    for c in result["top_contributors"]:
        assert "feature" in c
        assert "friendly_label" in c
        assert "shap_value" in c
        assert c["contribution_type"] in ("increases_risk", "decreases_risk")
        assert isinstance(c["is_synthetic"], bool)


def test_shap_values_not_all_zero():
    """SHAP values must show real variation, not degenerate all-zero output."""
    from app.ml.train import load_model
    from app.ml.preprocessing import load_preprocessor
    from app.explainability.shap_explainer import get_explainer, explain_instance
    model = load_model()
    ct = load_preprocessor()
    holdout_path = Path(__file__).resolve().parents[1] / "data" / "processed" / "eval_holdout.csv"
    bg_path = Path(__file__).resolve().parents[1] / "models" / "shap_background.csv"
    holdout = pd.read_csv(holdout_path)
    bg_df = pd.read_csv(bg_path) if bg_path.exists() else None
    explainer, _ = get_explainer(model, bg_df)
    row = holdout.head(1).copy()
    result = explain_instance(model, ct, explainer, row)
    shap_vals = [abs(c["shap_value"]) for c in result["top_contributors"]]
    assert max(shap_vals) > 0.01, "All SHAP values are near-zero — explanation is degenerate"


def test_synthetic_features_labeled_correctly():
    """Any syn_ feature must have is_synthetic=True."""
    from app.ml.train import load_model
    from app.ml.preprocessing import load_preprocessor
    from app.explainability.shap_explainer import get_explainer, explain_instance
    model = load_model()
    ct = load_preprocessor()
    holdout_path = Path(__file__).resolve().parents[1] / "data" / "processed" / "eval_holdout.csv"
    bg_path = Path(__file__).resolve().parents[1] / "models" / "shap_background.csv"
    holdout = pd.read_csv(holdout_path)
    bg_df = pd.read_csv(bg_path) if bg_path.exists() else None
    explainer, _ = get_explainer(model, bg_df)
    row = holdout.head(5)
    for _, r in row.iterrows():
        result = explain_instance(model, ct, explainer, pd.DataFrame([r]))
        for c in result["top_contributors"]:
            if "syn_" in c["feature"]:
                assert c["is_synthetic"], f"syn_ feature {c['feature']} not labeled as synthetic"


# ─── Invalid probabilities & bounds tests ──────────────────────────────────

def test_invalid_probabilities_raise_error():
    """Ensure NaN, Inf, None, negative, or >1 probabilities raise ValueError."""
    from app.ml.credit_score import validate_probability
    for invalid_val in [np.nan, np.inf, -np.inf, -0.01, 1.01, None, "bad"]:
        with pytest.raises(ValueError):
            validate_probability(invalid_val)
        with pytest.raises(ValueError):
            probability_to_score(invalid_val)


def test_score_boundaries_strict():
    """Probability 0.0 must map to exactly 850 and 1.0 to exactly 300."""
    assert probability_to_score(0.0) == 850
    assert probability_to_score(1.0) == 300
    assert SCORE_MIN == 300
    assert SCORE_MAX == 850


def test_feature_schema_file_valid():
    """Verify models/feature_schema.json exists and defines 300-850 bounds."""
    import json
    schema_path = Path(__file__).resolve().parents[1] / "models" / "feature_schema.json"
    assert schema_path.exists(), "models/feature_schema.json does not exist"
    with open(schema_path) as f:
        schema = json.load(f)
    range_info = schema.get("score_range") or schema.get("score_bounds")
    assert range_info is not None
    assert range_info["min"] == 300
    assert range_info["max"] == 850
    assert schema["model_version"] == "xgb-centralized-v2"
    assert len(schema["features"]["numeric"]) > 0
    assert len(schema["features"]["categorical"]) > 0


# ─── Step 1: PR-AUC, separate splits, baselines, business threshold tests ───

def test_split_data_five_way_disjoint():
    """train_fit, early_stop, calibration, threshold, and test splits must not share applicant IDs."""
    from app.ml.train import split_data
    from app.ml.splits import TRAIN_POOL_PATH
    df = pd.read_csv(Path(__file__).resolve().parents[1] / "data" / "processed" / "applicant_dataset.csv")
    train_fit, early, calib, thresh, test = split_data(df)
    assert len(train_fit) > 0 and len(early) > 0 and len(calib) > 0 and len(thresh) > 0 and len(test) > 0

    id_col = "applicant_id" if "applicant_id" in df.columns else "SK_ID_CURR"
    sets = [set(train_fit[id_col]), set(early[id_col]), set(calib[id_col]), set(thresh[id_col]), set(test[id_col])]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            assert sets[i].isdisjoint(sets[j]), f"Overlap between split {i} and {j}"


def test_threshold_selection_strategies_unclipped():
    """Threshold selector implements precision_floor and min_cost without [0.15, 0.50] hard clipping."""
    from app.ml.metrics import select_decision_threshold
    rng = np.random.default_rng(7)
    y_true = np.array([0] * 180 + [1] * 20)
    # High separation around 0.70 threshold (> 0.50 upper bound of old clip)
    y_prob = np.concatenate([rng.uniform(0.05, 0.55, size=180), rng.uniform(0.65, 0.95, size=20)])

    res_pf = select_decision_threshold(y_true, y_prob, strategy="precision_floor", target_precision=0.90)
    assert res_pf["threshold"] > 0.50, f"Threshold unexpectedly clipped: {res_pf['threshold']}"

    res_mc = select_decision_threshold(y_true, y_prob, strategy="min_cost", cost_fn=5.0, cost_fp=1.0)
    assert 0.0 < res_mc["threshold"] < 1.0


def test_evaluate_predictions_accuracy_informational_only():
    """Accuracy must reside strictly inside `informational` and CIs must be computed."""
    from app.ml.metrics import evaluate_predictions
    y_true = np.array([0] * 80 + [1] * 20)
    y_prob = np.linspace(0.05, 0.95, 100)
    res = evaluate_predictions(y_true, y_prob, threshold=0.75, compute_ci=True, n_bootstraps=50)

    assert "accuracy" not in res
    assert "accuracy" in res["informational"]
    assert "pr_auc" in res
    assert "balanced_accuracy" in res
    assert "recall_at_target_precision" in res
    assert "pr_auc" in res["confidence_intervals_95"]
    assert "roc_auc" in res["confidence_intervals_95"]


# ─── Step 3: Leakage & stale artifact invariants ───────────────────────────

def test_no_holdout_leakage_across_data_and_models():
    """
    Asserts:
      1. Stale models/holdout_test.csv is removed.
      2. No applicant_id in data/processed/eval_holdout.csv appears in train_pool,
         shap_background.csv, or any federated client train/val partition.
    """
    root = Path(__file__).resolve().parents[1]
    assert not (root / "models" / "holdout_test.csv").exists(), "Stale models/holdout_test.csv must be deleted"

    eval_df = pd.read_csv(root / "data" / "processed" / "eval_holdout.csv")
    eval_ids = set(eval_df["applicant_id"])
    assert len(eval_ids) > 0

    train_files = [
        root / "data" / "processed" / "train_pool.csv",
        root / "models" / "shap_background.csv",
    ] + list((root / "data" / "federated").glob("*.csv"))

    for tf in train_files:
        assert tf.exists(), f"Expected training file missing: {tf}"
        tdf = pd.read_csv(tf)
        overlap = eval_ids.intersection(set(tdf["applicant_id"]))
        assert len(overlap) == 0, f"Data leakage: {len(overlap)} eval_holdout IDs found in {tf.name}"


def test_model_registry_uses_relative_paths_and_no_test_entries():
    """Registry must store repo-relative paths and never contain test artifacts."""
    import json
    root = Path(__file__).resolve().parents[1]
    reg_path = root / "models" / "model_registry.json"
    assert reg_path.exists()
    entries = json.loads(reg_path.read_text())
    for e in entries:
        assert e["version"] != "corrupt-candidate-v1", "Test entry leaked into shipped model_registry.json"
        mp = e.get("model_path", "")
        assert not mp.startswith("/"), f"Absolute model_path found in registry: {mp}"

