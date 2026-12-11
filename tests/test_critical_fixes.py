import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ml.credit_score import build_credit_result, evaluate_affordability
from app.schemas.schemas import AssessmentRequest


def test_hard_affordability_overrides_high_credit_score():
    # Very low default probability (score ~839), but EMI is 70% of income (> 50% max)
    aff = evaluate_affordability(monthly_income=50000, monthly_annuity=35000, requested_credit_amount=200000)
    assert aff["passed"] is False
    res = build_credit_result(
        prob_default=0.02,
        threshold=0.30,
        monthly_income=50000,
        monthly_annuity=35000,
        requested_credit_amount=200000,
    )
    assert res.credit_score >= 830
    assert res.recommendation == "NOT_ELIGIBLE"


def test_explicit_consent_required_on_assessment():
    base = dict(
        monthly_income=50000,
        requested_credit_amount=200000,
        monthly_annuity=10000,
        bureau_loan_count=1,
        bureau_overdue_ratio=0.0,
        prev_application_count=1,
        prev_approval_rate=0.8,
        installment_late_ratio=0.0,
        installment_avg_days_late=0.0,
        ext_source_1=0.7,
        ext_source_2=0.7,
        ext_source_3=0.7,
        syn_upi_txn_count_monthly=20,
        syn_avg_txn_amount=1000,
        syn_txn_consistency=0.7,
        syn_utility_payment_reliability=0.8,
        syn_monthly_savings_rate=0.1,
        syn_income_stability_score=0.8,
    )
    with pytest.raises(ValidationError, match="consent_granted"):
        AssessmentRequest(**base)  # default is False

    ok = AssessmentRequest(**base, consent_granted=True)
    assert ok.consent_granted is True


def test_extreme_affordability_10k_income_50_lakh_loan():
    # ₹10,000 monthly income with ₹50,00,000 (50 lakh) loan MUST be rejected regardless of ML score
    aff = evaluate_affordability(
        monthly_income=10000,
        monthly_annuity=0,
        requested_credit_amount=5000000,
        annual_interest_rate=0.14,
        assumed_tenure_months=36,
    )
    assert aff["passed"] is False
    assert aff["proposed_emi"] > 100000
    assert aff["dti_ratio"] > 10.0
    assert aff["loan_to_income_ratio"] == 500.0
    assert aff["disposable_monthly_income"] < 0

    res = build_credit_result(
        prob_default=0.01,  # High ML score (~845)
        threshold=0.30,
        monthly_income=10000,
        monthly_annuity=0,
        requested_credit_amount=5000000,
    )
    assert res.credit_score >= 840
    assert res.recommendation == "NOT_ELIGIBLE"


def test_verification_labels_never_fake_verified():
    root = Path(__file__).resolve().parents[1] / "backend" / "app"
    for rel in [
        "adapters/bureau_adapter.py",
        "adapters/account_aggregator_adapter.py",
        "adapters/document_verifier.py",
        "models/entities.py",
    ]:
        txt = (root / rel).read_text()
        assert '"VERIFIED"' not in txt, f"Fake VERIFIED label found in {rel}"
        assert '"is_verified": True' not in txt, f"Fake is_verified=True found in {rel}"


def test_ablation_and_model_comparison_reports_exist():
    models_dir = Path(__file__).resolve().parents[1] / "models"
    ab = json.loads((models_dir / "ablation_report.json").read_text())
    assert "traditional_only" in ab
    assert "alternative_only" in ab
    assert "combined_traditional_and_alternative" in ab

    comp = json.loads((models_dir / "model_comparison_report.json").read_text())
    for m in ("LogisticRegression", "RandomForest", "GradientBoosting", "XGBoost"):
        assert m in comp["models"]
