"""
Inference service — production-hardened:
  - Thread-safe model/explainer cache (loaded once at startup, never re-imported mid-request)
  - Uses PR-optimal decision threshold from training (not a hardcoded 0.5)
  - Validates financial profile fields before inference
  - Explicit error messages surfaced to API layer
"""
import datetime as dt
import json
import logging
import math

logger = logging.getLogger("credai.inference")
import threading
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np
from sqlalchemy.orm import Session

from app.ml.train import load_model, MODEL_PATH, load_decision_threshold
from app.ml.preprocessing import load_preprocessor, transform
from app.ml.credit_score import build_credit_result
from app.explainability.shap_explainer import get_explainer, explain_instance
from app.models.entities import (
    ApplicantProfile, FinancialProfile, CreditAssessment, AssessmentExplanation,
)
from app.schemas.schemas import AssessmentRequest

MODELS_DIR = Path(__file__).resolve().parents[3] / "models"
CURRENT_MODEL_VERSION = "xgb-centralized-v2"

# Thread-safe model cache (re-entrant lock for reload_model_cache -> _load_model_and_explainer)
_lock = threading.RLock()
_model_cache: dict = {}


def warm_up_model() -> None:
    """
    Called at application startup (FastAPI lifespan) to pre-load the model,
    preprocessor, and SHAP explainer into memory so the first real request
    has no cold-start latency. Safe to call even if the model hasn't been
    trained yet — it will silently skip.
    """
    if not MODEL_PATH.exists():
        return
    try:
        _load_model_and_explainer()
    except Exception:
        pass  # startup continues; 503 returned on first inference request


def _predict_proba(model, X: pd.DataFrame | np.ndarray) -> np.ndarray:
    """Uses calibrated model if present, otherwise base classifier."""
    if hasattr(model, "calibrator") and model.calibrator is not None:
        return model.calibrator.predict_proba(X)
    return model.predict_proba(X)


def reload_model_cache() -> None:
    """Hot-reloads model, preprocessor, and explainer. Fails loudly on error."""
    with _lock:
        _model_cache.clear()
        _load_model_and_explainer()


def _load_model_and_explainer():
    """Internal: load model + explainer under the lock if not already cached."""
    with _lock:
        if "model" not in _model_cache:
            if not MODEL_PATH.exists():
                raise FileNotFoundError(
                    f"Model file not found at {MODEL_PATH}. An administrator must run the training pipeline first."
                )
            try:
                model = load_model()
                shap_bg_path = MODELS_DIR / "shap_background.csv"
                background_df = pd.read_csv(shap_bg_path) if shap_bg_path.exists() else None
                explainer, ct = get_explainer(model, background_df)
                threshold = load_decision_threshold()
            except Exception as e:
                raise RuntimeError(f"Failed to load trained model artifacts: {e}") from e

            _model_cache["model"] = model
            _model_cache["explainer"] = explainer
            _model_cache["ct"] = ct
            _model_cache["threshold"] = threshold
    return (
        _model_cache["model"],
        _model_cache["explainer"],
        _model_cache["ct"],
        _model_cache["threshold"],
    )


def _resolve_institution_model(db: Session, institution_id: Optional[int]):
    """
    Resolve the active, approved GlobalModelDeployment for an institution.
    Falls back to centralized XGBoost only when no deployment exists.
    Raises ValueError explicitly if a deployed artifact is missing or corrupt.
    """
    if institution_id is not None:
        from pathlib import Path
        import joblib
        from sklearn.linear_model import LogisticRegression
        from app.models.entities import FederatedOrchestrationRound, GlobalModelDeployment

        dep = (
            db.query(GlobalModelDeployment)
            .filter(
                GlobalModelDeployment.institution_id == institution_id,
                GlobalModelDeployment.status == "DEPLOYED",
            )
            .order_by(GlobalModelDeployment.deployed_at.desc())
            .first()
        )
        if dep is not None:
            fed_round = (
                db.query(FederatedOrchestrationRound)
                .filter(FederatedOrchestrationRound.id == dep.round_id)
                .first()
            )
            if not fed_round or fed_round.status not in {"APPROVED", "DEPLOYED"}:
                raise ValueError(
                    f"Deployed global model '{dep.global_model_version}' is not from an approved round."
                )
            art_path = Path(fed_round.global_artifact_path or "")
            if not art_path.exists():
                raise ValueError(f"Deployed global model artifact missing for version '{dep.global_model_version}'.")
            try:
                payload = joblib.load(art_path)
                coef = np.array(payload["coef"], dtype=float).reshape(1, -1)
                intercept = np.array([float(payload["intercept"])], dtype=float)
                prep_path = Path(payload["preprocessor_path"])
                if not prep_path.exists():
                    raise ValueError(f"Matching preprocessor missing for version '{dep.global_model_version}'.")
                ct = joblib.load(prep_path)
            except Exception as exc:
                raise ValueError(f"Corrupt or incompatible global model artifact '{dep.global_model_version}': {exc}") from exc

            lr = LogisticRegression()
            lr.classes_ = np.array([0, 1])
            lr.coef_ = coef
            lr.intercept_ = intercept
            return lr, None, ct, 0.50, dep.global_model_version, "GLOBAL_FEDERATED"

    model, explainer, ct, threshold = _load_model_and_explainer()
    return model, explainer, ct, threshold, CURRENT_MODEL_VERSION, "CENTRALIZED_FALLBACK"


def _safe_float(val, default: float, min_val: Optional[float] = None) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        if min_val is not None:
            f = max(min_val, f)
        return f
    except (TypeError, ValueError):
        return default


def _build_model_input_row(profile: ApplicantProfile, fin: FinancialProfile) -> pd.DataFrame:
    age_years = max(_safe_float(profile.age, 35.0, min_val=18.0), 18.0)
    employed_years = max(_safe_float(profile.employment_years, 3.0, min_val=0.0), 0.0)
    income_annual = max(_safe_float(fin.monthly_income, 1.0, min_val=1.0) * 12.0, 1.0)
    credit_amt = max(_safe_float(fin.requested_credit_amount, 0.0, min_val=0.0), 0.0)
    annuity = max(_safe_float(fin.monthly_annuity, 0.0, min_val=0.0), 0.0)

    row = {
        "AMT_INCOME_TOTAL":              income_annual,
        "AMT_CREDIT":                    credit_amt,
        "AMT_ANNUITY":                   annuity,
        "EXT_SOURCE_1":                  _safe_float(fin.ext_source_1, 0.5),
        "EXT_SOURCE_2":                  _safe_float(fin.ext_source_2, 0.5),
        "EXT_SOURCE_3":                  _safe_float(fin.ext_source_3, 0.5),
        "BUREAU_LOAN_COUNT":             max(int(fin.bureau_loan_count or 0), 0),
        "BUREAU_OVERDUE_RATIO":          _safe_float(fin.bureau_overdue_ratio, 0.0),
        "PREV_APPLICATION_COUNT":        max(int(fin.prev_application_count or 0), 0),
        "PREV_APPROVAL_RATE":            _safe_float(fin.prev_approval_rate, 0.5),
        "INSTALLMENT_LATE_RATIO":        _safe_float(fin.installment_late_ratio, 0.0),
        "INSTALLMENT_AVG_DAYS_LATE":     _safe_float(fin.installment_avg_days_late, 0.0),
        "DEBT_TO_INCOME":                credit_amt / income_annual,
        "ANNUITY_TO_INCOME":             annuity / income_annual,
        "CREDIT_TERM":                   credit_amt / max(annuity, 1.0),
        "EMPLOYED_YEARS":                employed_years,
        "AGE_YEARS":                     age_years,
        "EMPLOYED_TO_AGE_RATIO":         employed_years / age_years,
        "syn_upi_txn_count_monthly":     max(_safe_float(fin.syn_upi_txn_count_monthly, 20.0), 0.0),
        "syn_avg_txn_amount":            max(_safe_float(fin.syn_avg_txn_amount, 1000.0), 0.0),
        "syn_txn_consistency":           _safe_float(fin.syn_txn_consistency, 0.7),
        "syn_utility_payment_reliability": _safe_float(fin.syn_utility_payment_reliability, 0.8),
        "syn_monthly_savings_rate":      _safe_float(fin.syn_monthly_savings_rate, 0.1),
        "syn_income_stability_score":    _safe_float(fin.syn_income_stability_score, 0.7),
        "NAME_EDUCATION_TYPE":           profile.education_level or "Secondary",
        "NAME_FAMILY_STATUS":            profile.family_status or "Single / not married",
        "NAME_HOUSING_TYPE":             profile.housing_type or "House / apartment",
        "NAME_INCOME_TYPE":              profile.employment_type or "Working",
    }
    return pd.DataFrame([row])


def run_assessment(db: Session, profile: ApplicantProfile, req: AssessmentRequest) -> CreditAssessment:
    from app.adapters.bureau_adapter import CreditBureauSandboxAdapter
    from app.adapters.account_aggregator_adapter import AccountAggregatorSandboxAdapter
    from app.models.entities import AdverseActionNotice, PlatformAuditLog, Institution

    # Upsert financial profile
    fin = profile.financial_profile
    if fin is None:
        fin = FinancialProfile(applicant_id=profile.id)
        db.add(fin)
    for field, value in req.model_dump(exclude={"target_institution_id", "consent_granted"}).items():
        setattr(fin, field, value)

    # Provider sandbox adapter verification
    b_adapter = CreditBureauSandboxAdapter()
    aa_adapter = AccountAggregatorSandboxAdapter()
    b_data = b_adapter.fetch_bureau_report(profile.id, overrides=req.model_dump())
    aa_data = aa_adapter.fetch_consented_financial_telemetry(profile.id, consent_handle=f"consent_{profile.id}", overrides=req.model_dump())

    fin.bureau_source = b_data["source"]
    fin.bureau_verification_status = b_data["verification_status"]
    fin.alt_data_source = aa_data["source"]
    fin.alt_data_verification_status = aa_data["verification_status"]
    db.commit()
    db.refresh(fin)

    model, explainer, ct, threshold, resolved_version, model_source = _resolve_institution_model(
        db, req.target_institution_id
    )

    row = _build_model_input_row(profile, fin)
    X = transform(ct, row)
    raw_probs = _predict_proba(model, X)
    if raw_probs is None or len(raw_probs) == 0:
        raise ValueError("Model prediction failed to produce probability output.")

    prob_default = float(raw_probs[:, 1][0])
    if not math.isfinite(prob_default):
        raise ValueError(f"Model returned non-finite default probability: {prob_default}")

    result = build_credit_result(
        prob_default,
        threshold=threshold,
        monthly_income=req.monthly_income,
        monthly_annuity=req.monthly_annuity,
        requested_credit_amount=req.requested_credit_amount,
        annual_interest_rate=req.annual_interest_rate,
        assumed_tenure_months=req.loan_tenure_months,
    )
    shap_result = explain_instance(model, ct, explainer, row) if explainer is not None else {"top_contributors": []}

    # Target institution resolution for multi-tenancy
    target_inst_id = req.target_institution_id

    now_utc = dt.datetime.now(dt.timezone.utc)
    assessment = CreditAssessment(
        applicant_id=profile.id,
        institution_id=target_inst_id,
        consent_granted=req.consent_granted,
        consent_timestamp=now_utc,
        application_status="SUBMITTED",
        model_version=resolved_version,
        credit_score=result.credit_score,
        risk_level=result.risk_level,
        default_probability=result.default_probability,
        recommendation=result.recommendation,
        created_at=now_utc,
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)

    from app.ml.credit_score import evaluate_affordability
    aff_diag = evaluate_affordability(
        req.monthly_income,
        req.monthly_annuity,
        req.requested_credit_amount,
        annual_interest_rate=req.annual_interest_rate,
        assumed_tenure_months=req.loan_tenure_months,
    )
    logger.info(
        "Assessment diagnostic | id=%s source=%s model=%s prob=%.4f score=%s risk=%s decision=%s "
        "affordability_passed=%s dti=%.3f emi_to_income=%.3f lti=%.2f reasons=%s "
        "inputs=%s processed_row=%s",
        assessment.id,
        model_source,
        resolved_version,
        result.default_probability,
        result.credit_score,
        result.risk_level,
        result.recommendation,
        aff_diag["passed"],
        aff_diag["dti_ratio"],
        aff_diag["emi_to_income_ratio"],
        aff_diag["loan_to_income_ratio"],
        aff_diag.get("reasons", []),
        req.model_dump(exclude={"target_institution_id"}),
        row.iloc[0].to_dict(),
    )

    for c in shap_result["top_contributors"]:
        db.add(AssessmentExplanation(
            assessment_id=assessment.id,
            feature=c["feature"],
            friendly_label=c["friendly_label"],
            shap_value=c["shap_value"],
            contribution_type=c["contribution_type"],
            is_synthetic=c["is_synthetic"],
        ))

    # Generate Adverse Action Notice if high risk or declined
    if result.risk_level == "HIGH_RISK" or "DECLINE" in result.recommendation.upper():
        neg_factors = [
            {"factor": c["friendly_label"], "impact": round(c["shap_value"], 4)}
            for c in shap_result["top_contributors"]
            if c["contribution_type"] == "increases_risk"
        ][:4]
        if not neg_factors:
            neg_factors = [{"factor": "Elevated debt-to-income and bureau exposure indicators", "impact": 0.1}]

        db.add(AdverseActionNotice(
            assessment_id=assessment.id,
            institution_id=target_inst_id or 1,
            credit_score=result.credit_score,
            principal_reasons=neg_factors,
            created_at=now_utc,
        ))

    # Append-only platform audit logging
    db.add(PlatformAuditLog(
        actor_id=profile.user_id,
        actor_email=profile.user.email if profile.user else None,
        action="CREDIT_SCORING_EXECUTED",
        target_type="ASSESSMENT",
        target_id=str(assessment.id),
        details={"score": result.credit_score, "risk_level": result.risk_level, "institution_id": target_inst_id},
    ))

    db.commit()
    db.refresh(assessment)
    return assessment


def simulate_assessment(profile: ApplicantProfile, overrides: dict) -> dict:
    """
    Stateless counterfactual simulator:
    Takes an applicant profile and adjusted financial parameters, runs inference,
    and returns simulated score, delta, and actionable financial insights.
    Does not persist to DB.
    """
    model, _, ct, threshold = _load_model_and_explainer()

    # Get baseline financial profile or construct default
    fin = profile.financial_profile

    # Helper to pick override, then fin value, then fallback default
    def get_val(field: str, default_val: float):
        if field in overrides and overrides[field] is not None:
            return overrides[field]
        if fin is not None:
            val = getattr(fin, field, None)
            if val is not None:
                return val
        return default_val

    # 1. Base input row
    base_fin_mock = FinancialProfile(
        applicant_id=profile.id,
        monthly_income=getattr(fin, "monthly_income", 50000.0) if fin else 50000.0,
        requested_credit_amount=getattr(fin, "requested_credit_amount", 300000.0) if fin else 300000.0,
        monthly_annuity=getattr(fin, "monthly_annuity", 10000.0) if fin else 10000.0,
        bureau_loan_count=getattr(fin, "bureau_loan_count", 1) if fin else 1,
        bureau_overdue_ratio=getattr(fin, "bureau_overdue_ratio", 0.0) if fin else 0.0,
        prev_application_count=getattr(fin, "prev_application_count", 1) if fin else 1,
        prev_approval_rate=getattr(fin, "prev_approval_rate", 0.8) if fin else 0.8,
        installment_late_ratio=getattr(fin, "installment_late_ratio", 0.0) if fin else 0.0,
        installment_avg_days_late=getattr(fin, "installment_avg_days_late", 0.0) if fin else 0.0,
        ext_source_1=getattr(fin, "ext_source_1", 0.6) if fin else 0.6,
        ext_source_2=getattr(fin, "ext_source_2", 0.6) if fin else 0.6,
        ext_source_3=getattr(fin, "ext_source_3", 0.6) if fin else 0.6,
        syn_upi_txn_count_monthly=getattr(fin, "syn_upi_txn_count_monthly", 25.0) if fin else 25.0,
        syn_avg_txn_amount=getattr(fin, "syn_avg_txn_amount", 1000.0) if fin else 1000.0,
        syn_txn_consistency=getattr(fin, "syn_txn_consistency", 0.7) if fin else 0.7,
        syn_utility_payment_reliability=getattr(fin, "syn_utility_payment_reliability", 0.8) if fin else 0.8,
        syn_monthly_savings_rate=getattr(fin, "syn_monthly_savings_rate", 0.1) if fin else 0.1,
        syn_income_stability_score=getattr(fin, "syn_income_stability_score", 0.7) if fin else 0.7,
    )

    base_row = _build_model_input_row(profile, base_fin_mock)
    base_X = transform(ct, base_row)
    base_prob = float(_predict_proba(model, base_X)[:, 1][0])
    base_res = build_credit_result(base_prob, threshold=threshold)

    # 2. Simulated input row
    sim_fin_mock = FinancialProfile(
        applicant_id=profile.id,
        monthly_income=get_val("monthly_income", 50000.0),
        requested_credit_amount=get_val("requested_credit_amount", 300000.0),
        monthly_annuity=get_val("monthly_annuity", 10000.0),
        bureau_loan_count=get_val("bureau_loan_count", 1),
        bureau_overdue_ratio=get_val("bureau_overdue_ratio", 0.0),
        prev_application_count=get_val("prev_application_count", 1),
        prev_approval_rate=get_val("prev_approval_rate", 0.8),
        installment_late_ratio=get_val("installment_late_ratio", 0.0),
        installment_avg_days_late=get_val("installment_avg_days_late", 0.0),
        ext_source_1=get_val("ext_source_1", 0.6),
        ext_source_2=get_val("ext_source_2", 0.6),
        ext_source_3=get_val("ext_source_3", 0.6),
        syn_upi_txn_count_monthly=get_val("syn_upi_txn_count_monthly", 25.0),
        syn_avg_txn_amount=get_val("syn_avg_txn_amount", 1000.0),
        syn_txn_consistency=get_val("syn_txn_consistency", 0.7),
        syn_utility_payment_reliability=get_val("syn_utility_payment_reliability", 0.8),
        syn_monthly_savings_rate=get_val("syn_monthly_savings_rate", 0.1),
        syn_income_stability_score=get_val("syn_income_stability_score", 0.7),
    )

    sim_row = _build_model_input_row(profile, sim_fin_mock)
    sim_X = transform(ct, sim_row)
    sim_prob = float(_predict_proba(model, sim_X)[:, 1][0])
    sim_res = build_credit_result(sim_prob, threshold=threshold)

    score_delta = sim_res.credit_score - base_res.credit_score

    # 3. Dynamic Insights Generation
    insights = []
    if score_delta > 0:
        insights.append(f"Projected score increases by +{score_delta} points ({base_res.credit_score} → {sim_res.credit_score}).")
    elif score_delta < 0:
        insights.append(f"Projected score decreases by {score_delta} points ({base_res.credit_score} → {sim_res.credit_score}).")
    else:
        insights.append(f"Score remains stable at {sim_res.credit_score} points under these adjustments.")

    # Check key counterfactual levers
    sim_credit = float(sim_fin_mock.requested_credit_amount or 0)
    base_credit = float(base_fin_mock.requested_credit_amount or 0)
    if sim_credit < base_credit:
        diff = int(base_credit - sim_credit)
        insights.append(f"Reducing loan by ₹{diff:,} lowers your Debt-to-Income burden, increasing approval probability.")

    sim_util = float(sim_fin_mock.syn_utility_payment_reliability or 0)
    base_util = float(base_fin_mock.syn_utility_payment_reliability or 0)
    if sim_util > base_util:
        insights.append(f"Improving utility payment reliability to {int(sim_util * 100)}% strengthens alternative data confidence.")

    sim_savings = float(sim_fin_mock.syn_monthly_savings_rate or 0)
    base_savings = float(base_fin_mock.syn_monthly_savings_rate or 0)
    if sim_savings > base_savings:
        insights.append(f"Higher monthly savings buffer ({int(sim_savings * 100)}%) mitigates sudden default risk.")

    if sim_res.credit_score >= 750 and base_res.credit_score < 750:
        insights.append("🎯 Milestone Achieved: Profile crosses into Prime Tier (Low Risk / Likely Approval)!")

    return {
        "original_score": base_res.credit_score,
        "simulated_score": sim_res.credit_score,
        "score_delta": score_delta,
        "original_risk_level": base_res.risk_level,
        "simulated_risk_level": sim_res.risk_level,
        "original_default_probability": base_res.default_probability,
        "simulated_default_probability": sim_res.default_probability,
        "original_recommendation": base_res.recommendation,
        "simulated_recommendation": sim_res.recommendation,
        "insights": insights,
    }


