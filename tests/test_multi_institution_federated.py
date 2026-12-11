"""Tests for Institution-Level Local Training & Centralized Federated Learning."""
from __future__ import annotations

import io
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ml.preprocessing import ALL_FEATURES

TARGET_COLUMN = "TARGET"
from app.models.entities import Base, Institution, InstitutionDataset, InstitutionLocalModel, RoleEnum, User
from app.services.federated_orchestration_service import (
    approve_federated_round,
    publish_global_model,
    run_centralized_federated_round,
)
from app.services.institution_training_service import (
    extract_federated_update,
    train_institution_local_model,
    validate_and_store_dataset,
)


def _make_synthetic_csv(n: int = 80, seed: int = 42) -> bytes:
    rng = np.random.default_rng(seed)
    data = {}
    for col in ALL_FEATURES:
        if col.startswith("NAME_"):
            data[col] = rng.choice(["A", "B"], size=n)
        else:
            data[col] = rng.uniform(0.1, 1.0, size=n)
    data[TARGET_COLUMN] = np.array([0, 1] * (n // 2))
    buf = io.StringIO()
    pd.DataFrame(data).to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8")


@pytest.fixture()
def isolated_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    inst_a = Institution(name="Bank A", type="BANK", status="APPROVED")
    inst_b = Institution(name="Bank B", type="NBFC", status="APPROVED")
    admin = User(email="admin@credai.test", name="Admin", password_hash="x", role=RoleEnum.ADMIN)
    db.add_all([inst_a, inst_b, admin])
    db.commit()
    db.refresh(inst_a)
    db.refresh(inst_b)
    db.refresh(admin)
    yield db, inst_a, inst_b, admin
    db.close()


def test_institution_local_training_and_isolation(isolated_db, tmp_path):
    db, inst_a, inst_b, _ = isolated_db
    ds_a = validate_and_store_dataset(db, inst_a.id, "bank_a.csv", _make_synthetic_csv(80, 1), base_dir=tmp_path)
    ds_b = validate_and_store_dataset(db, inst_b.id, "bank_b.csv", _make_synthetic_csv(80, 2), base_dir=tmp_path)
    assert ds_a.validation_status == "VALID"
    assert ds_b.validation_status == "VALID"

    m_a = train_institution_local_model(db, inst_a.id, ds_a.id, algorithm="logistic_regression", base_dir=tmp_path)
    m_b = train_institution_local_model(db, inst_b.id, ds_b.id, algorithm="logistic_regression", base_dir=tmp_path)
    assert m_a.eligible_for_federation is True
    assert m_b.eligible_for_federation is True
    assert "roc_auc" in m_a.metrics and "confusion_matrix" in m_a.metrics

    # Tenant isolation: Institution A cannot train on Institution B's dataset
    with pytest.raises(ValueError, match="not found for this institution"):
        train_institution_local_model(db, inst_a.id, ds_b.id, algorithm="logistic_regression", base_dir=tmp_path)


def test_centralized_fedavg_and_incompatible_rejection(isolated_db, tmp_path):
    db, inst_a, inst_b, admin = isolated_db
    ds_a = validate_and_store_dataset(db, inst_a.id, "a.csv", _make_synthetic_csv(80, 10), base_dir=tmp_path)
    ds_b = validate_and_store_dataset(db, inst_b.id, "b.csv", _make_synthetic_csv(80, 20), base_dir=tmp_path)

    m_a = train_institution_local_model(db, inst_a.id, ds_a.id, algorithm="logistic_regression", base_dir=tmp_path)
    m_xgb = train_institution_local_model(db, inst_b.id, ds_b.id, algorithm="xgboost", base_dir=tmp_path)
    assert m_xgb.eligible_for_federation is False

    # Incompatible XGBoost model cannot be extracted for FedAvg
    with pytest.raises(ValueError, match="not FedAvg-compatible"):
        extract_federated_update(m_xgb)

    # Train compatible LR for Bank B
    m_b = train_institution_local_model(db, inst_b.id, ds_b.id, algorithm="logistic_regression", base_dir=tmp_path)
    upd = extract_federated_update(m_b)
    assert set(upd.keys()) == {"institution_id", "local_model_id", "sample_count", "coef", "intercept", "weight_dim"}

    # Admin runs FedAvg round
    fed_round = run_centralized_federated_round(
        db,
        selected_institution_ids=[inst_a.id, inst_b.id],
        min_participants=2,
        local_epochs=1,
        base_dir=tmp_path,
    )
    assert fed_round.status == "AGGREGATED"
    assert fed_round.global_model_version.startswith("global-fedavg-r1-")

    approve_federated_round(db, fed_round.id)
    deps = publish_global_model(db, fed_round.id, admin.id)
    assert len(deps) == 2
    assert all(d.status == "DEPLOYED" for d in deps)


def test_storage_path_traversal_blocked(tmp_path):
    from app.storage import get_institution_dirs, safe_join

    dirs = get_institution_dirs(1, base_models_dir=tmp_path)
    assert dirs["datasets"].is_relative_to(tmp_path.resolve())
    with pytest.raises(ValueError, match="Path traversal blocked"):
        safe_join(dirs["datasets"], "..", "..", "etc", "passwd")
