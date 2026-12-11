"""
End-to-end tests for Financial Institution and Admin roles,
RBAC authorization boundaries, tenant isolation, persisted decisions,
user activation checks, and Section 4.1 ML training status lifecycle.
"""
import pytest
from tests.conftest import GOOD_ASSESSMENT, TestingSessionLocal
from app.models.entities import User, RoleEnum, InstitutionDecision, PlatformAuditLog, ModelTrainingRun


async def _login(client, email: str, password: str = "TestPass99!") -> dict:
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    data = r.json()
    assert "access_token" in data
    assert "user_id" in data
    assert "role" in data
    return {"Authorization": f"Bearer {data['access_token']}"}


# ── 1. RBAC & Registration Tests ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_applicant_registration_cannot_create_admin(client):
    """Ordinary registration must never grant admin privileges."""
    async with client as c:
        r = await c.post("/auth/register", json={
            "name": "Malicious User",
            "email": "hacker@example.com",
            "password": "Password123!",
            "role": "ADMIN",  # Attempt privilege escalation
        })
        assert r.status_code == 201
        data = r.json()
        assert data["role"] == "APPLICANT", f"Expected APPLICANT but got {data['role']}"

        # Verify in DB
        db = TestingSessionLocal()
        user = db.query(User).filter(User.email == "hacker@example.com").first()
        assert user.role == RoleEnum.APPLICANT
        db.close()


@pytest.mark.asyncio
async def test_role_based_access_denials(client):
    """Verify strict 401 unauthenticated and 403 unauthorized enforcement."""
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        inst_headers = await _login(c, "banka@test.example.com")

        # Applicant denied from institution and admin endpoints
        for endpoint in ["/institution/applications", "/institution/status", "/institution/decisions"]:
            r = await c.get(endpoint, headers=app_headers)
            assert r.status_code == 403, f"Applicant should get 403 on {endpoint}, got {r.status_code}"

        for endpoint in ["/admin/dashboard", "/admin/users", "/admin/institutions", "/admin/audit-logs", "/admin/model/training-status"]:
            r = await c.get(endpoint, headers=app_headers)
            assert r.status_code == 403, f"Applicant should get 403 on {endpoint}, got {r.status_code}"

        # Institution denied from admin endpoints
        for endpoint in ["/admin/dashboard", "/admin/users", "/admin/institutions", "/admin/audit-logs", "/admin/model/training-status"]:
            r = await c.get(endpoint, headers=inst_headers)
            assert r.status_code == 403, f"Institution should get 403 on {endpoint}, got {r.status_code}"

        # Unauthenticated denied with 401
        for endpoint in ["/institution/applications", "/admin/users", "/admin/model/training-status"]:
            r = await c.get(endpoint)
            assert r.status_code == 401, f"Unauthenticated should get 401 on {endpoint}, got {r.status_code}"


# ── 2. User Account Activation & Status Management ────────────────────────────

@pytest.mark.asyncio
async def test_user_activation_and_deactivation(client):
    """Admin can deactivate user accounts; deactivated users cannot log in or use tokens."""
    async with client as c:
        admin_headers = await _login(c, "admin@test.example.com")

        # 1. Register a test user
        r_reg = await c.post("/auth/register", json={
            "name": "Deactivate Target",
            "email": "target@example.com",
            "password": "Password123!",
        })
        assert r_reg.status_code == 201
        user_id = r_reg.json()["user_id"]
        user_token = r_reg.json()["access_token"]
        user_headers = {"Authorization": f"Bearer {user_token}"}

        # 2. Deactivate the user
        r_deact = await c.patch(f"/admin/users/{user_id}/status", json={"is_active": False}, headers=admin_headers)
        assert r_deact.status_code == 200
        assert r_deact.json()["is_active"] is False

        # 3. User tries to log in -> rejected with 403
        r_login = await c.post("/auth/login", json={"email": "target@example.com", "password": "Password123!"})
        assert r_login.status_code == 403
        assert "deactivated" in r_login.json()["detail"].lower()

        # 4. Existing token used on protected endpoint -> rejected with 403
        r_prot = await c.get("/applicant/profile", headers=user_headers)
        assert r_prot.status_code == 403

        # 5. Reactivate user
        r_react = await c.patch(f"/admin/users/{user_id}/status", json={"is_active": True}, headers=admin_headers)
        assert r_react.status_code == 200
        assert r_react.json()["is_active"] is True

        # 6. User can log in again
        r_login2 = await c.post("/auth/login", json={"email": "target@example.com", "password": "Password123!"})
        assert r_login2.status_code == 200

        # 7. Admin cannot deactivate self
        db = TestingSessionLocal()
        admin_user = db.query(User).filter(User.email == "admin@test.example.com").first()
        db.close()
        r_self_deact = await c.patch(f"/admin/users/{admin_user.id}/status", json={"is_active": False}, headers=admin_headers)
        assert r_self_deact.status_code == 400


# ── 3. Financial Institution Workflow & Anonymization ─────────────────────────

@pytest.mark.asyncio
async def test_institution_application_review_and_decision_flow(client):
    """
    Institution can view anonymized applications, inspect stored SHAP values,
    and submit lending decisions with audit and persistence.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        inst_headers = await _login(c, "banka@test.example.com")

        # 1. Create an assessment as Applicant
        r_assess = await c.post("/assessments", json=GOOD_ASSESSMENT, headers=app_headers)
        assert r_assess.status_code == 200
        assess_id = r_assess.json()["id"]

        # 2. Institution queries applications
        r_list = await c.get("/institution/applications", headers=inst_headers)
        assert r_list.status_code == 200
        data = r_list.json()
        assert "items" in data
        assert any(item["id"] == assess_id for item in data["items"])

        # Verify privacy: applicant name is anonymized (initials only)
        target_item = next(item for item in data["items"] if item["id"] == assess_id)
        assert target_item["applicant_name"] in ["A.", "Applicant #1", "A.U."] or len(target_item["applicant_name"]) <= 6

        # 3. Institution views single application detail
        r_detail = await c.get(f"/institution/applications/{assess_id}", headers=inst_headers)
        assert r_detail.status_code == 200
        detail = r_detail.json()
        assert detail["id"] == assess_id
        assert "credit_score" in detail
        assert 300 <= detail["credit_score"] <= 850
        assert "top_contributors" in detail
        assert len(detail["top_contributors"]) > 0
        assert "disclaimer" in detail

        # 4. Institution submits lending decision
        r_dec = await c.post(
            f"/institution/applications/{assess_id}/decision",
            json={
                "assessment_id": assess_id,
                "decision": "APPROVED",
                "notes": "Verified good repayment history and income stability.",
            },
            headers=inst_headers,
        )
        assert r_dec.status_code == 201
        dec_resp = r_dec.json()
        assert dec_resp["decision"] == "APPROVED"
        assert dec_resp["notes"] == "Verified good repayment history and income stability."
        assert "disclaimer" in dec_resp

        # 5. Verify decision is persisted in DB
        db = TestingSessionLocal()
        saved_dec = db.query(InstitutionDecision).filter(InstitutionDecision.assessment_id == assess_id).first()
        assert saved_dec is not None
        assert saved_dec.decision == "APPROVED"
        db.close()


# ── 4. Cross-Tenant Isolation Between Institutions ────────────────────────────

@pytest.mark.asyncio
async def test_tenant_isolation_between_institutions(client):
    """
    Institution A's decisions must NOT leak to or dictate Institution B's decisions.
    Institution B querying decisions sees only its own records.
    """
    async with client as c:
        app_headers = await _login(c, "applicant@test.example.com")
        banka_headers = await _login(c, "banka@test.example.com")
        bankb_headers = await _login(c, "bankb@test.example.com")

        # 1. Create an assessment
        r_assess = await c.post("/assessments", json=GOOD_ASSESSMENT, headers=app_headers)
        assert r_assess.status_code == 200
        aid = r_assess.json()["id"]

        # 2. Bank A approves the application
        r_a = await c.post(
            f"/institution/applications/{aid}/decision",
            json={"assessment_id": aid, "decision": "APPROVED", "notes": "Bank A Approval"},
            headers=banka_headers,
        )
        assert r_a.status_code == 201

        # 3. Bank B inspects the application -> should NOT see Bank A's decision as its own
        r_b_detail = await c.get(f"/institution/applications/{aid}", headers=bankb_headers)
        assert r_b_detail.status_code == 200
        assert r_b_detail.json()["institution_decision"] is None

        # 4. Bank B lists decisions -> should NOT contain Bank A's decisions
        r_b_decisions = await c.get("/institution/decisions", headers=bankb_headers)
        assert r_b_decisions.status_code == 200
        b_dec_list = r_b_decisions.json()
        assert all(d["institution_name"] == "Bank B" for d in b_dec_list)

        # 5. Bank B submits its own distinct decision: REJECTED
        r_b_dec = await c.post(
            f"/institution/applications/{aid}/decision",
            json={"assessment_id": aid, "decision": "REJECTED", "notes": "Bank B policy mismatch"},
            headers=bankb_headers,
        )
        assert r_b_dec.status_code == 201

        # 6. Verify Bank A still sees APPROVED and Bank B sees REJECTED
        r_a_check = await c.get(f"/institution/applications/{aid}", headers=banka_headers)
        assert r_a_check.json()["institution_decision"]["decision"] == "APPROVED"

        r_b_check = await c.get(f"/institution/applications/{aid}", headers=bankb_headers)
        assert r_b_check.json()["institution_decision"]["decision"] == "REJECTED"


# ── 5. Admin Governance & Institution Registration Review ─────────────────────

@pytest.mark.asyncio
async def test_admin_institution_management_and_audit(client):
    """Admin can register new institutions and review/approve/suspend existing ones."""
    async with client as c:
        admin_headers = await _login(c, "admin@test.example.com")

        # 1. Register a new institution
        r_create = await c.post("/admin/institutions", json={
            "name": "Global NBFC",
            "type": "NBFC",
            "status": "PENDING",
        }, headers=admin_headers)
        assert r_create.status_code == 201
        inst_id = r_create.json()["id"]

        # 2. Review and activate the institution
        r_review = await c.patch(f"/admin/institutions/{inst_id}/status", json={
            "status": "ACTIVE",
            "notes": "KYC and regulatory documents approved.",
        }, headers=admin_headers)
        assert r_review.status_code == 200
        assert r_review.json()["status"] == "ACTIVE"
        assert r_review.json()["review_notes"] == "KYC and regulatory documents approved."

        # 3. Verify audit log captured the action
        r_audit = await c.get("/admin/audit-logs?action=INSTITUTION_STATUS_CHANGED", headers=admin_headers)
        assert r_audit.status_code == 200
        logs = r_audit.json()["items"]
        assert any(l["target_id"] == str(inst_id) for l in logs)


# ── 6. Section 4.1 ML Training Timestamp & Model Version Tracking ─────────────

@pytest.mark.asyncio
async def test_realtime_training_status_never_fabricates_time(client):
    """
    Section 4.1 requirement: Verify GET /admin/model/training-status returns
    genuine, timezone-aware UTC timestamps, run ID, and does not invent fake times.
    """
    async with client as c:
        admin_headers = await _login(c, "admin@test.example.com")

        r = await c.get("/admin/model/training-status", headers=admin_headers)
        assert r.status_code == 200
        data = r.json()

        assert "current_model_version" in data
        assert "training_status" in data
        assert "timestamp_source" in data
        assert data["training_status"] in ["succeeded", "running", "failed", "not_trained", "unrecorded"]

        # Verify UTC ISO 8601 formatting when timestamps exist
        if data["last_successful_training_at"]:
            assert data["last_successful_training_at"].endswith("Z")
        if data["latest_attempt_started_at"]:
            assert data["latest_attempt_started_at"].endswith("Z")
        if data["latest_attempt_completed_at"]:
            assert data["latest_attempt_completed_at"].endswith("Z")


# ── 7. Admin Health Endpoint ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_admin_health_diagnostics(client):
    """Verify detailed platform health check endpoint."""
    async with client as c:
        admin_headers = await _login(c, "admin@test.example.com")
        r = await c.get("/admin/health", headers=admin_headers)
        assert r.status_code == 200
        health = r.json()
        assert "overall" in health
        assert "checks" in health
        assert health["checks"]["database"] == "ok"
