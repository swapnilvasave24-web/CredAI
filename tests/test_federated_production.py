"""
Production Federated Learning & Model Registry verification suite:
  1. Independent HTTP client microservice isolation & per-institution API key auth.
  2. Joint [weights, bias] DP clipping & CSPRNG Gaussian noise.
  3. RDP Moments Accountant monotonic epsilon across rounds (including dropouts).
  4. Real network timeout / unreachable client dropout resilience.
  5. Both logistic_regression (DP-FedAvg) and federated_gbdt model families.
  6. Champion / Challenger holdout evaluation equivalence & PR-AUC promotion gate.
"""
import pytest
import numpy as np
from fastapi.testclient import TestClient

from app.federated.client_service import create_client_app, ClientNodeState
from app.federated.privacy import (
    clip_weight_deltas,
    clip_joint_deltas,
    add_gaussian_noise,
    RDPPrivacyAccountant,
    compute_dp_budget,
)
from app.federated.server import run_federated_training
from app.ml.registry import (
    register_model_entry,
    get_model_registry,
    promote_model_to_champion,
    to_relative_model_path,
)


def test_client_service_isolation_and_api_key_auth():
    """Client service loads only its designated partition and enforces API-key auth."""
    app = create_client_app(client_id="bank_a", api_key="secret-bank-a-key")
    tc = TestClient(app)

    # Missing/wrong key -> 401 Unauthorized
    r_noauth = tc.get("/health")
    assert r_noauth.status_code == 401

    r_bad = tc.get("/health", headers={"X-Institution-Api-Key": "wrong-key"})
    assert r_bad.status_code == 401

    # Valid key -> 200 Ready with stats only (no raw rows)
    r_ok = tc.get("/health", headers={"X-Institution-Api-Key": "secret-bank-a-key"})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["client_id"] == "bank_a"
    assert body["n_train"] > 0
    assert "preprocessor_hash" in body


def test_joint_dp_clipping_bounds_weights_and_bias_l2_norm():
    """Joint [weights, bias] L2 norm after clipping must never exceed clip_norm."""
    w_delta = np.array([10.0, 10.0, 10.0])
    b_delta = 10.0
    cw, cb, orig_norm = clip_joint_deltas(w_delta, b_delta, clip_norm=2.0)
    assert orig_norm == pytest.approx(20.0)
    joint_norm = float(np.linalg.norm(np.concatenate([cw, [cb]])))
    assert joint_norm == pytest.approx(2.0)


def test_dp_noise_is_cryptographically_unpredictable_by_default():
    """Two calls with seed=None (production mode) must produce distinct perturbations."""
    base = np.zeros(20)
    n1 = add_gaussian_noise(base, clip_norm=1.0, noise_multiplier=1.0, n_participants=3, seed=None)
    n2 = add_gaussian_noise(base, clip_norm=1.0, noise_multiplier=1.0, n_participants=3, seed=None)
    assert not np.allclose(n1, n2)


def test_rdp_accountant_monotonic_even_with_dropouts_and_under_target():
    """
    RDP epsilon must be monotonically non-decreasing across rounds even if
    sample_ratio drops on some rounds, and achieve epsilon <= 8.0 at noise=3.2 over 20 rounds.
    """
    acct = RDPPrivacyAccountant(delta=1e-5)
    eps_history = []
    ratios = [1.0, 0.67, 1.0, 0.67, 1.0] * 4  # 20 rounds with intermittent client dropouts
    for q in ratios:
        res = acct.step(noise_multiplier=3.2, sample_ratio=q)
        eps_history.append(res["epsilon"])

    for i in range(1, len(eps_history)):
        assert eps_history[i] >= eps_history[i - 1], (
            f"Epsilon decreased at round {i+1}: {eps_history[i-1]} -> {eps_history[i]}"
        )
    assert eps_history[-1] <= 8.0, f"Expected final epsilon <= 8.0, got {eps_history[-1]}"

    # Higher noise must give strictly lower epsilon
    b_low = compute_dp_budget(rounds=20, noise_multiplier=3.2)
    b_high = compute_dp_budget(rounds=20, noise_multiplier=4.5)
    assert b_high["epsilon"] < b_low["epsilon"]


def test_federated_handles_real_network_unreachable_client():
    """
    When one client URL is unreachable/times out over HTTP, server marks it DROPPED_OUT
    and completes the round with remaining active clients (>= MIN_PARTICIPATING_CLIENTS).
    """
    logs = run_federated_training(
        n_rounds=2,
        local_epochs=2,
        noise_multiplier=3.2,
        round_timeout_seconds=0.5,
        early_stopping_patience=0,
        client_urls={"bank_b": "http://127.0.0.1:59999"},  # unreachable port
        deterministic_test_seed=101,
        persist_artifacts=False,
    )
    assert len(logs) == 2
    assert "bank_b" in logs[0]["dropped_clients"]
    assert set(logs[0]["participating_clients"]) == {"bank_a", "fintech_c"}
    assert logs[0]["client_reports"]["bank_b"]["status"] == "DROPPED_OUT"


def test_federated_gbdt_family_runs_and_evaluates():
    """Federated GBDT family trains tree stages across isolated clients and evaluates on holdout."""
    logs = run_federated_training(
        n_rounds=2,
        model_family="federated_gbdt",
        early_stopping_patience=0,
        deterministic_test_seed=42,
        persist_artifacts=False,
    )
    assert len(logs) == 2
    gm = logs[-1]["global_metrics"]
    assert 0.5 <= gm["roc_auc"] <= 1.0
    assert 0.1 <= gm["pr_auc"] <= 1.0


def test_champion_challenger_same_holdout_hash():
    """Champion and Challenger models must evaluate on the exact same holdout hash."""
    registry = get_model_registry()
    assert len(registry) >= 2

    champion = next((m for m in registry if m.get("status") == "CHAMPION"), None)
    challenger = next((m for m in registry if m.get("status") == "CHALLENGER"), None)

    assert champion is not None
    assert challenger is not None
    assert champion.get("holdout_hash") == challenger.get("holdout_hash")
    assert champion.get("preprocessor_hash") == challenger.get("preprocessor_hash")


def test_promote_model_fails_loudly_on_corrupt_artifact(tmp_path):
    """Promote model must fail loudly (raise RuntimeError) if model cannot load."""
    temp_reg = tmp_path / "model_registry.json"
    register_model_entry(
        version="corrupt-candidate-v1",
        algorithm="test_bad",
        metrics={"pr_auc": 0.9, "roc_auc": 0.9},
        model_path="nonexistent_path.joblib",
        preprocessor_hash="wrong_hash_123",
        holdout_hash="a65cb559af06ce6b",
        status="CHALLENGER",
        registry_path=temp_reg,
    )

    with pytest.raises(RuntimeError) as exc_info:
        promote_model_to_champion("corrupt-candidate-v1", registry_path=temp_reg)

    assert "Promotion rejected" in str(exc_info.value) or "failed" in str(exc_info.value)


def test_promotion_gate_enforces_pr_auc_and_holdout_hash(tmp_path):
    """Challenger promotion must beat Champion PR-AUC by bootstrap margin on same holdout hash."""
    from app.ml.preprocessing import load_preprocessor, compute_preprocessor_hash
    from app.ml.train import MODEL_PATH

    temp_reg = tmp_path / "model_registry.json"
    ct = load_preprocessor()
    p_hash = compute_preprocessor_hash(ct)
    rel_path = to_relative_model_path(MODEL_PATH)

    register_model_entry(
        version="champ-v1",
        algorithm="centralized_xgboost",
        metrics={
            "pr_auc": 0.60,
            "recall_at_target_precision": 0.62,
            "confidence_intervals_95": {
                "pr_auc": [0.58, 0.62],
                "recall_at_target_precision": [0.59, 0.65],
            },
        },
        model_path=rel_path,
        preprocessor_hash=p_hash,
        holdout_hash="hash_same_123",
        status="CHAMPION",
        registry_path=temp_reg,
    )

    register_model_entry(
        version="challenger-diff-holdout",
        algorithm="federated_fedavg",
        metrics={"pr_auc": 0.70, "recall_at_target_precision": 0.70},
        model_path=rel_path,
        preprocessor_hash=p_hash,
        holdout_hash="hash_other_999",
        status="CHALLENGER",
        registry_path=temp_reg,
    )
    with pytest.raises(RuntimeError, match="Holdout hash mismatch"):
        promote_model_to_champion("challenger-diff-holdout", registry_path=temp_reg)

    register_model_entry(
        version="challenger-weak",
        algorithm="federated_fedavg",
        metrics={"pr_auc": 0.601, "recall_at_target_precision": 0.63},
        model_path=rel_path,
        preprocessor_hash=p_hash,
        holdout_hash="hash_same_123",
        status="CHALLENGER",
        registry_path=temp_reg,
    )
    with pytest.raises(RuntimeError, match="does not beat Champion PR-AUC"):
        promote_model_to_champion("challenger-weak", registry_path=temp_reg)

    register_model_entry(
        version="challenger-strong",
        algorithm="federated_fedavg",
        metrics={"pr_auc": 0.63, "recall_at_target_precision": 0.64},
        model_path=rel_path,
        preprocessor_hash=p_hash,
        holdout_hash="hash_same_123",
        status="CHALLENGER",
        registry_path=temp_reg,
    )
    res = promote_model_to_champion("challenger-strong", registry_path=temp_reg)
    assert res["status"] == "success"
    assert res["promoted_version"] == "challenger-strong"
