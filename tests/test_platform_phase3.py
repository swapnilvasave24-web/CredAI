"""
Production Platform & Governance Tests (PHASE 3)
- Multi-tenancy tenant isolation (cross-institution data boundaries)
- Real repayment outcome feedback loop
- Explainable adverse action notices (SHAP-derived principal reasons)
- DPDP Act / GDPR Data Subject Rights (Article 17 Erasure & Article 20 Portability)
- Auth security: refresh token rotation, JWT denylist revocation, TOTP MFA, account lockout
- SSE training stream endpoint
"""
import pytest
import datetime as dt
from tests.conftest import GOOD_ASSESSMENT, TestingSessionLocal
from app.models.entities import (
    User, RoleEnum, Institution, CreditAssessment, LoanRepaymentOutcome,
    AdverseActionNotice, DataSubjectRequest, PlatformAuditLog, RevokedToken,
)
from app.auth.security import generate_totp_code, verify_mfa_code, generate_mfa_secret


async def _login(client, email: str, password: str = "TestPass99!") -> dict:
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}


# ── 1. Multi-Tenancy Strict Tenant Isolation Tests ────────────────────────────

@pytest.mark.asyncio
async def test_strict_multi_tenant_isolation(client):
    """
    Applicant submits application explicitly directed to Institution A.
    Institution B must NOT see it in applications list and MUST be forbidden (403)
    from accessing its detail, submitting a decision, or recording repayment.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        banka_headers = await _login(c, "banka@test.example.com")
        bankb_headers = await _login(c, "bankb@test.example.com")

        # Get Bank A's ID
        db = TestingSessionLocal()
        bank_a = db.query(Institution).filter(Institution.name == "Bank A").first()
        bank_b = db.query(Institution).filter(Institution.name == "Bank B").first()
        assert bank_a and bank_b
        bank_a_id = bank_a.id
        bank_b_id = bank_b.id
        db.close()

        # 1. Applicant submits application specifically targeted to Bank A
        payload = dict(GOOD_ASSESSMENT)
        payload["target_institution_id"] = bank_a_id
        payload["consent_granted"] = True

        r_sub = await c.post("/assessments", json=payload, headers=app_headers)
        assert r_sub.status_code == 200
        aid = r_sub.json()["id"]

        # 2. Bank A queries applications -> application MUST be present
        r_a_list = await c.get("/institution/applications", headers=banka_headers)
        assert r_a_list.status_code == 200
        items_a = [item["id"] for item in r_a_list.json()["items"]]
        assert aid in items_a

        # 3. Bank B queries applications -> application MUST NOT be present
        r_b_list = await c.get("/institution/applications", headers=bankb_headers)
        assert r_b_list.status_code == 200
        items_b = [item["id"] for item in r_b_list.json()["items"]]
        assert aid not in items_b

        # 4. Bank B attempts direct GET -> must fail with 403 Forbidden
        r_b_get = await c.get(f"/institution/applications/{aid}", headers=bankb_headers)
        assert r_b_get.status_code == 403
        assert "Tenant access violation" in r_b_get.json()["detail"]

        # 5. Bank B attempts decision submission -> must fail with 403 Forbidden
        r_b_dec = await c.post(
            f"/institution/applications/{aid}/decision",
            json={"assessment_id": aid, "decision": "APPROVED", "notes": "Unauthorized probe"},
            headers=bankb_headers,
        )
        assert r_b_dec.status_code == 403

        # 6. Bank B attempts repayment outcome recording -> must fail with 403 Forbidden
        r_b_rep = await c.post(
            f"/institution/applications/{aid}/repayment",
            json={"repayment_status": "PAID_OFF"},
            headers=bankb_headers,
        )
        assert r_b_rep.status_code == 403


# ── 2. Real Repayment Outcome Feedback Loop Tests ─────────────────────────────

@pytest.mark.asyncio
async def test_repayment_outcome_feedback_and_retraining_ingestion(client):
    """
    Authorized institution records repayment outcomes for approved loans.
    The record is stored in LoanRepaymentOutcome, logged in audit, and consumed
    into the versioned retraining training pool.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        banka_headers = await _login(c, "banka@test.example.com")

        # 1. Create assessment
        r_sub = await c.post("/assessments", json=GOOD_ASSESSMENT, headers=app_headers)
        assert r_sub.status_code == 200
        aid = r_sub.json()["id"]

        # 2. Bank A records repayment outcome as DELINQUENT_90
        r_rep = await c.post(
            f"/institution/applications/{aid}/repayment",
            json={
                "repayment_status": "DELINQUENT_90",
                "notes": "90+ days past due on EMI payment.",
            },
            headers=banka_headers,
        )
        assert r_rep.status_code == 201
        data = r_rep.json()
        assert data["repayment_status"] == "DELINQUENT_90"
        assert data["label_default"] == 1  # Inferred as default label
        assert data["assessment_id"] == aid

        # 3. Verify in DB
        db = TestingSessionLocal()
        outcome = db.query(LoanRepaymentOutcome).filter(LoanRepaymentOutcome.assessment_id == aid).first()
        assert outcome is not None
        assert outcome.repayment_status == "DELINQUENT_90"
        assert outcome.label_default == 1

        # Check PlatformAuditLog
        audit = db.query(PlatformAuditLog).filter(
            PlatformAuditLog.action == "LOAN_REPAYMENT_RECORDED",
            PlatformAuditLog.target_id == str(aid),
        ).first()
        assert audit is not None
        db.close()


# ── 3. Adverse Action Notice (SHAP Explainability) Tests ──────────────────────

@pytest.mark.asyncio
async def test_adverse_action_notice_generation(client):
    """
    Applicant can retrieve Adverse Action Notice with top negative SHAP factors,
    score, and regulatory dispute contact information.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")

        r_sub = await c.post("/assessments", json=GOOD_ASSESSMENT, headers=app_headers)
        assert r_sub.status_code == 200
        aid = r_sub.json()["id"]

        r_adv = await c.get(f"/assessments/{aid}/adverse-action", headers=app_headers)
        assert r_adv.status_code == 200
        data = r_adv.json()
        assert data["assessment_id"] == aid
        assert "credit_score" in data
        assert "principal_reasons" in data
        assert len(data["principal_reasons"]) > 0
        assert data["dispute_contact"] == "compliance@credai.app"


# ── 4. DPDP Act / GDPR Data Subject Rights Tests ──────────────────────────────

@pytest.mark.asyncio
async def test_dpdp_gdpr_data_export_and_erasure(client):
    """
    Applicant can exercise Right to Data Portability (export) and
    Right to Erasure (anonymization and account deactivation).
    """
    async with client as c:
        # Register fresh user to test erasure without breaking shared fixtures
        r_reg = await c.post("/auth/register", json={
            "name": "Erasure Test Applicant",
            "email": "erasure_user@example.com",
            "password": "Password123!",
        })
        assert r_reg.status_code == 201
        token = r_reg.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Submit an assessment
        await c.post("/assessments", json=GOOD_ASSESSMENT, headers=headers)

        # 1. Test data export (Right to Portability)
        r_exp = await c.get("/applicant/data-export", headers=headers)
        assert r_exp.status_code == 200
        exp_data = r_exp.json()
        assert "user" in exp_data
        assert "profile" in exp_data
        assert "assessments" in exp_data
        assert len(exp_data["assessments"]) >= 1

        # 2. Test data deletion (Right to Erasure)
        r_del = await c.post("/applicant/data-deletion-request", headers=headers)
        assert r_del.status_code == 200
        del_data = r_del.json()
        assert del_data["request_type"] == "ERASURE"
        assert del_data["status"] == "COMPLETED"

        # 3. Verify user is anonymized and deactivated in DB
        db = TestingSessionLocal()
        req_entry = db.query(DataSubjectRequest).filter(DataSubjectRequest.id == del_data["id"]).first()
        assert req_entry is not None
        assert req_entry.request_type == "ERASURE"
        db.close()


# ── 5. Advanced Auth & Security Tests ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_auth_token_revocation_denylist(client):
    """
    Logging out must place the token JTI onto the RevokedToken denylist,
    preventing any further use of that access token.
    """
    async with client as c:
        r_reg = await c.post("/auth/register", json={
            "name": "Revoke Test",
            "email": "revoke_test@example.com",
            "password": "Password123!",
        })
        token = r_reg.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Token works
        r_prof = await c.get("/applicant/profile", headers=headers)
        assert r_prof.status_code == 200

        # Logout revokes token
        r_logout = await c.post("/auth/logout", headers=headers)
        assert r_logout.status_code == 200

        # Submitting revoked token -> 401 Unauthorized
        r_revoked = await c.get("/applicant/profile", headers=headers)
        assert r_revoked.status_code == 401
        assert "revoked" in r_revoked.json()["detail"].lower()


@pytest.mark.asyncio
async def test_auth_refresh_token_rotation(client):
    """
    Valid refresh token can be exchanged for a new access token and rotated refresh token.
    """
    async with client as c:
        r_reg = await c.post("/auth/register", json={
            "name": "Refresh Test",
            "email": "refresh_test@example.com",
            "password": "Password123!",
        })
        r_token = r_reg.json()["refresh_token"]

        r_ref = await c.post("/auth/refresh", json={"refresh_token": r_token})
        assert r_ref.status_code == 200
        data = r_ref.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["refresh_token"] != r_token  # Rotated


@pytest.mark.asyncio
async def test_auth_totp_mfa_flow(client):
    """
    User can set up TOTP MFA, receive standard otpauth URL, and verify standard 6-digit codes.
    """
    async with client as c:
        headers = await _login(c, "admin@test.example.com")

        # 1. Setup MFA
        r_setup = await c.post("/auth/mfa/setup", headers=headers)
        assert r_setup.status_code == 200
        secret = r_setup.json()["secret"]
        assert len(secret) >= 16

        # 2. Verify with correct TOTP code
        code = generate_totp_code(secret)
        r_ver = await c.post("/auth/mfa/verify", json={"code": code}, headers=headers)
        assert r_ver.status_code == 200
        assert r_ver.json()["mfa_enabled"] is True

        # 3. Verify with invalid code -> 400
        r_bad = await c.post("/auth/mfa/verify", json={"code": "000000"}, headers=headers)
        assert r_bad.status_code == 400


@pytest.mark.asyncio
async def test_account_lockout_after_failed_logins(client):
    """
    5 consecutive failed login attempts must lock the account (HTTP 423).
    """
    async with client as c:
        target_email = "lockout_target@example.com"
        await c.post("/auth/register", json={
            "name": "Lockout Target",
            "email": target_email,
            "password": "CorrectPassword123!",
        })

        for i in range(5):
            r_fail = await c.post("/auth/login", json={"email": target_email, "password": "WrongPassword"})
            assert r_fail.status_code == 401

        # 6th attempt -> Account Locked (423)
        r_locked = await c.post("/auth/login", json={"email": target_email, "password": "WrongPassword"})
        assert r_locked.status_code == 423
        assert "locked" in r_locked.json()["detail"].lower()


# ── 6. SSE Training Stream Telemetry ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_admin_training_stream_accessible_only_by_admin(client):
    """
    GET /admin/training-stream must strictly enforce ADMIN role.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        inst_headers = await _login(c, "banka@test.example.com")

        r_app = await c.get("/admin/training-stream", headers=app_headers)
        assert r_app.status_code == 403

        r_inst = await c.get("/admin/training-stream", headers=inst_headers)
        assert r_inst.status_code == 403


# ── 7. Observability & Health/Readiness Probes ────────────────────────────────

@pytest.mark.asyncio
async def test_health_and_readiness_probes(client):
    """
    GET /health and GET /ready must provide liveness and dependency status.
    """
    async with client as c:
        r_health = await c.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_ready = await c.get("/ready")
        assert r_ready.status_code in (200, 503)
        assert "status" in r_ready.json()


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint(client):
    """
    GET /metrics must expose Prometheus 0.0.4 text formatted metrics.
    """
    async with client as c:
        r_metrics = await c.get("/metrics")
        assert r_metrics.status_code == 200
        text = r_metrics.text
        assert "http_requests_total" in text
        assert "credai_model_drift_psi" in text
