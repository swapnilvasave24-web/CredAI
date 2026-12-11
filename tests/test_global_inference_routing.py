"""Regression tests for institution-specific Global Federated Model inference routing."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ml.preprocessing import ALL_FEATURES
from app.models.entities import (
    ApplicantProfile,
    Base,
    FederatedOrchestrationRound,
    GlobalModelDeployment,
    Institution,
    RoleEnum,
    User,
)
from app.schemas.schemas import AssessmentRequest
from app.services.federated_orchestration_service import (
    approve_federated_round,
    publish_global_model,
    rollback_global_model_deployment,
    run_centralized_federated_round,
)
from app.services.inference_service import (
    CURRENT_MODEL_VERSION,
    _resolve_institution_model,
    run_assessment,
)
from app.services.institution_training_service import (
    train_institution_local_model,
    validate_and_store_dataset,
)

TARGET_COLUMN = "TARGET"


def _make_csv(n: int = 80, seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    data = {
        col: (rng.choice(["A", "B"], size=n) if col.startswith("NAME_") else rng.uniform(0.1, 1.0, size=n))
        for col in ALL_FEATURES
    }
    data[TARGET_COLUMN] = np.array([0, 1] * (n // 2))
    buf = io.StringIO()
    pd.DataFrame(data).to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8")


def _make_req(inst_id: int | None) -> AssessmentRequest:
    return AssessmentRequest(
        monthly_income=80000,
        requested_credit_amount=250000,
        monthly_annuity=5000,
        bureau_loan_count=1,
        bureau_overdue_ratio=0.0,
        prev_application_count=1,
        prev_approval_rate=0.9,
        installment_late_ratio=0.0,
        installment_avg_days_late=0.0,
        ext_source_1=0.8,
        ext_source_2=0.8,
        ext_source_3=0.8,
        syn_upi_txn_count_monthly=30,
        syn_avg_txn_amount=1500,
        syn_txn_consistency=0.9,
        syn_utility_payment_reliability=0.95,
        syn_monthly_savings_rate=0.3,
        syn_income_stability_score=0.9,
        consent_granted=True,
        target_institution_id=inst_id,
    )


@pytest.fixture()
def env(tmp_path):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    inst_a = Institution(name="Bank A", type="BANK", status="APPROVED")
    inst_b = Institution(name="Bank B", type="NBFC", status="APPROVED")
    inst_c = Institution(name="Bank C (No Deploy)", type="BANK", status="APPROVED")
    admin = User(email="admin@credai.test", name="Admin", password_hash="x", role=RoleEnum.ADMIN)
    app_user = User(email="app@credai.test", name="Applicant", password_hash="x", role=RoleEnum.APPLICANT)
    db.add_all([inst_a, inst_b, inst_c, admin, app_user])
    db.commit()
    for obj in (inst_a, inst_b, inst_c, admin, app_user):
        db.refresh(obj)

    profile = ApplicantProfile(user_id=app_user.id, age=32, employment_years=5)
    db.add(profile)
    db.commit()
    db.refresh(profile)

    ds_a = validate_and_store_dataset(db, inst_a.id, "a.csv", _make_csv(80, 1), base_dir=tmp_path)
    ds_b = validate_and_store_dataset(db, inst_b.id, "b.csv", _make_csv(80, 2), base_dir=tmp_path)
    train_institution_local_model(db, inst_a.id, ds_a.id, algorithm="logistic_regression", base_dir=tmp_path)
    train_institution_local_model(db, inst_b.id, ds_b.id, algorithm="logistic_regression", base_dir=tmp_path)

    r1 = run_centralized_federated_round(db, [inst_a.id, inst_b.id], min_participants=2, base_dir=tmp_path)
    approve_federated_round(db, r1.id)
    publish_global_model(db, r1.id, admin.id)

    yield db, inst_a, inst_b, inst_c, admin, profile, r1, tmp_path
    db.close()


def test_institution_routing_fallback_and_isolation(env):
    db, inst_a, inst_b, inst_c, _, profile, r1, _ = env

    # 1 & 2: Inst A and Inst B use deployed global model
    _, _, _, _, ver_a, src_a = _resolve_institution_model(db, inst_a.id)
    _, _, _, _, ver_b, src_b = _resolve_institution_model(db, inst_b.id)
    assert src_a == "GLOBAL_FEDERATED" and ver_a == r1.global_model_version
    assert src_b == "GLOBAL_FEDERATED" and ver_b == r1.global_model_version

    # 4: Inst C without deployment uses centralized fallback
    _, _, _, _, ver_c, src_c = _resolve_institution_model(db, inst_c.id)
    assert src_c == "CENTRALIZED_FALLBACK" and ver_c == CURRENT_MODEL_VERSION

    # 8: Assessment records store exact model_version used
    a1 = run_assessment(db, profile, _make_req(inst_a.id))
    assert a1.model_version == r1.global_model_version


def test_unapproved_and_missing_artifact_raise_explicit_errors(env):
    db, inst_a, _, _, _, _, r1, _ = env

    # 5: Unapproved round cannot be used
    r1.status = "AGGREGATED"
    db.commit()
    with pytest.raises(ValueError, match="not from an approved round"):
        _resolve_institution_model(db, inst_a.id)

    # Restore approved, then 6: Missing artifact raises explicit error
    r1.status = "DEPLOYED"
    Path(r1.global_artifact_path).unlink()
    db.commit()
    with pytest.raises(ValueError, match="artifact missing"):
        _resolve_institution_model(db, inst_a.id)


def test_rollback_and_historical_version_preservation(env):
    db, inst_a, inst_b, _, admin, profile, r1, tmp_path = env

    a_r1 = run_assessment(db, profile, _make_req(inst_a.id))
    assert a_r1.model_version == r1.global_model_version

    # Deploy Round 2
    r2 = run_centralized_federated_round(db, [inst_a.id, inst_b.id], min_participants=2, base_dir=tmp_path)
    approve_federated_round(db, r2.id)
    publish_global_model(db, r2.id, admin.id)

    _, _, _, _, ver_now, _ = _resolve_institution_model(db, inst_a.id)
    assert ver_now == r2.global_model_version

    # Historical assessment retains r1 version
    db.refresh(a_r1)
    assert a_r1.model_version == r1.global_model_version

    # 7: Rollback to r1
    rollback_global_model_deployment(db, inst_a.id, r1.global_model_version)
    _, _, _, _, ver_rolled, _ = _resolve_institution_model(db, inst_a.id)
    assert ver_rolled == r1.global_model_version
