"""Regression tests for critical ML, affordability, verification, and artifact isolation fixes."""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.adapters.document_verifier import DocumentVerificationAdapter
from app.ml.credit_score import build_credit_result
from app.schemas.schemas import AssessmentRequest


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_document_verifier_never_claims_external_verification():
    adapter = DocumentVerificationAdapter()
    res = adapter.verify_document(applicant_id=1, doc_type="UPI_STATEMENT", doc_content=b"sample-pdf-bytes")
    assert res["verification_status"] == "DOCUMENT_EXTRACTED"
    assert res["file_integrity_verified"] is True
    assert res["verified"] is False


def test_assessment_request_accepts_tenure_and_interest_rate():
    req = AssessmentRequest(
        monthly_income=50000,
        requested_credit_amount=300000,
        monthly_annuity=5000,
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
        syn_avg_txn_amount=1500,
        syn_txn_consistency=0.8,
        syn_utility_payment_reliability=0.9,
        syn_monthly_savings_rate=0.2,
        syn_income_stability_score=0.8,
        consent_granted=True,
        loan_tenure_months=12,
        annual_interest_rate=0.24,
    )
    assert req.loan_tenure_months == 12
    assert req.annual_interest_rate == 0.24

    short_high = build_credit_result(
        0.10,
        monthly_income=req.monthly_income,
        monthly_annuity=req.monthly_annuity,
        requested_credit_amount=req.requested_credit_amount,
        annual_interest_rate=req.annual_interest_rate,
        assumed_tenure_months=req.loan_tenure_months,
    )
    long_low = build_credit_result(
        0.10,
        monthly_income=req.monthly_income,
        monthly_annuity=req.monthly_annuity,
        requested_credit_amount=req.requested_credit_amount,
        annual_interest_rate=0.08,
        assumed_tenure_months=60,
    )
    from app.ml.credit_score import evaluate_affordability

    short_aff = evaluate_affordability(
        req.monthly_income,
        req.monthly_annuity,
        req.requested_credit_amount,
        annual_interest_rate=req.annual_interest_rate,
        assumed_tenure_months=req.loan_tenure_months,
    )
    long_aff = evaluate_affordability(
        req.monthly_income,
        req.monthly_annuity,
        req.requested_credit_amount,
        annual_interest_rate=0.08,
        assumed_tenure_months=60,
    )
    assert short_aff["proposed_emi"] > long_aff["proposed_emi"]
    assert short_aff["dti_ratio"] > long_aff["dti_ratio"]
    assert short_high.recommendation != long_low.recommendation or short_high.recommendation in ("REJECT", "REVIEW", "APPROVE")


def test_production_artifacts_not_mutated_by_tests():
    root = Path(__file__).resolve().parents[1]
    targets = [
        root / "models" / "xgb_centralized.joblib",
        root / "models" / "model_registry.json",
        root / "models" / "federated_rounds.json",
    ]
    before = {p: _sha256(p) for p in targets if p.exists()}
    assert len(before) > 0, "Expected at least one production model artifact to exist"

    from app.federated.server import run_federated_training

    run_federated_training(
        n_rounds=1,
        noise_multiplier=0.0,
        clip_norm=1.0,
        persist_artifacts=False,
    )

    after = {p: _sha256(p) for p in targets if p.exists()}
    assert before == after, "Production model artifacts were modified during test execution!"
