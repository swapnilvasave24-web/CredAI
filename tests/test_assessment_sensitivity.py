"""Regression tests A-G for input-dependent, reproducible, explainable assessments."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.ml.credit_score import build_credit_result, evaluate_affordability
from app.ml.preprocessing import transform
from app.models.entities import ApplicantProfile, FinancialProfile
from app.schemas.schemas import AssessmentRequest
from app.services.inference_service import _build_model_input_row, _load_model_and_explainer, _predict_proba


def _predict_profile(fin_kwargs: dict, profile_kwargs: dict | None = None) -> tuple[float, object]:
    model, _, ct, threshold = _load_model_and_explainer()
    p = ApplicantProfile(id=1, user_id=1, **(profile_kwargs or {"age": 32, "employment_years": 5}))
    f = FinancialProfile(applicant_id=1, **fin_kwargs)
    row = _build_model_input_row(p, f)
    prob = float(_predict_proba(model, transform(ct, row))[:, 1][0])
    res = build_credit_result(
        prob,
        threshold=threshold,
        monthly_income=fin_kwargs["monthly_income"],
        monthly_annuity=fin_kwargs["monthly_annuity"],
        requested_credit_amount=fin_kwargs["requested_credit_amount"],
    )
    return prob, res


STRONG_FIN = dict(
    monthly_income=150000,
    requested_credit_amount=300000,
    monthly_annuity=5000,
    bureau_loan_count=1,
    bureau_overdue_ratio=0.0,
    prev_application_count=2,
    prev_approval_rate=1.0,
    installment_late_ratio=0.0,
    installment_avg_days_late=0.0,
    ext_source_1=0.90,
    ext_source_2=0.90,
    ext_source_3=0.90,
    syn_upi_txn_count_monthly=45,
    syn_avg_txn_amount=2500,
    syn_txn_consistency=0.95,
    syn_utility_payment_reliability=0.99,
    syn_monthly_savings_rate=0.40,
    syn_income_stability_score=0.95,
)

WEAK_FIN = dict(
    monthly_income=20000,
    requested_credit_amount=500000,
    monthly_annuity=12000,
    bureau_loan_count=8,
    bureau_overdue_ratio=0.65,
    prev_application_count=10,
    prev_approval_rate=0.10,
    installment_late_ratio=0.70,
    installment_avg_days_late=45.0,
    ext_source_1=0.10,
    ext_source_2=0.10,
    ext_source_3=0.10,
    syn_upi_txn_count_monthly=3,
    syn_avg_txn_amount=300,
    syn_txn_consistency=0.15,
    syn_utility_payment_reliability=0.20,
    syn_monthly_savings_rate=0.0,
    syn_income_stability_score=0.20,
)


def test_a_and_b_strong_vs_weak_profile_predictions_differ():
    prob_strong, res_strong = _predict_profile(STRONG_FIN)
    prob_weak, res_weak = _predict_profile(WEAK_FIN)
    assert prob_strong < prob_weak
    assert res_strong.credit_score > res_weak.credit_score
    assert res_strong.recommendation == "ELIGIBLE"
    assert res_weak.recommendation == "NOT_ELIGIBLE"


def test_c_high_income_excessive_emi_rejected_by_affordability():
    aff = evaluate_affordability(
        monthly_income=200000,
        monthly_annuity=110000,
        requested_credit_amount=3000000,
        annual_interest_rate=0.16,
        assumed_tenure_months=24,
    )
    assert aff["passed"] is False
    res = build_credit_result(
        0.05,  # even with very low ML default probability
        monthly_income=200000,
        monthly_annuity=110000,
        requested_credit_amount=3000000,
        annual_interest_rate=0.16,
        assumed_tenure_months=24,
    )
    assert res.recommendation == "NOT_ELIGIBLE"


def test_d_poor_credit_and_overdue_increases_risk():
    prob_clean, _ = _predict_profile(STRONG_FIN)
    degraded = dict(STRONG_FIN)
    degraded.update(
        ext_source_1=0.15,
        ext_source_2=0.15,
        ext_source_3=0.15,
        bureau_overdue_ratio=0.60,
        installment_late_ratio=0.50,
    )
    prob_degraded, _ = _predict_profile(degraded)
    assert prob_degraded > prob_clean


def test_e_reproducible_identical_applicant():
    prob_1, res_1 = _predict_profile(STRONG_FIN)
    prob_2, res_2 = _predict_profile(STRONG_FIN)
    assert prob_1 == prob_2
    assert res_1 == res_2


def test_f_single_feature_sensitivity():
    prob_base, _ = _predict_profile(STRONG_FIN)
    tweaked = dict(STRONG_FIN, ext_source_2=0.10)
    prob_tweaked, _ = _predict_profile(tweaked)
    assert prob_tweaked != prob_base


def test_g_invalid_or_missing_inputs_rejected():
    with pytest.raises(ValidationError):
        AssessmentRequest(
            monthly_income=-5000,
            requested_credit_amount=100000,
            monthly_annuity=1000,
            bureau_loan_count=0,
            bureau_overdue_ratio=0.0,
            prev_application_count=0,
            prev_approval_rate=0.0,
            installment_late_ratio=0.0,
            installment_avg_days_late=0.0,
            ext_source_1=0.5,
            ext_source_2=0.5,
            ext_source_3=0.5,
            syn_upi_txn_count_monthly=10,
            syn_avg_txn_amount=500,
            syn_txn_consistency=0.5,
            syn_utility_payment_reliability=0.5,
            syn_monthly_savings_rate=0.1,
            syn_income_stability_score=0.5,
            consent_granted=True,
        )
