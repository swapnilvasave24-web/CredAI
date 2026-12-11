import datetime as dt
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_serializer, field_validator, model_validator, ConfigDict


# ---------- Auth ----------
class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str = Field(min_length=8)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    role: str
    name: str
    user_id: int
    mfa_required: bool = False


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class MfaVerifyRequest(BaseModel):
    code: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)


class LoanRepaymentIn(BaseModel):
    repayment_status: str = Field(..., pattern="^(CURRENT|DELINQUENT_30|DELINQUENT_90|DEFAULTED|PAID_OFF)$")
    notes: Optional[str] = None


class DataDeletionRequest(BaseModel):
    reason: Optional[str] = "Applicant exercised right to erasure"


# ---------- Applicant profile ----------
class ApplicantProfileUpdate(BaseModel):
    age: Optional[int] = None
    employment_type: Optional[str] = None
    education_level: Optional[str] = None
    family_status: Optional[str] = None
    housing_type: Optional[str] = None
    employment_years: Optional[float] = None


class ApplicantProfileOut(ApplicantProfileUpdate):
    id: int
    user_id: int

    model_config = ConfigDict(from_attributes=True)


# ---------- Financial assessment input ----------
class AssessmentRequest(BaseModel):
    monthly_income: float = Field(gt=0)
    requested_credit_amount: float = Field(gt=0)
    monthly_annuity: float = Field(gt=0)
    bureau_loan_count: int = Field(ge=0)
    bureau_overdue_ratio: float = Field(ge=0, le=1)
    prev_application_count: int = Field(ge=0)
    prev_approval_rate: float = Field(ge=0, le=1)
    installment_late_ratio: float = Field(ge=0, le=1)
    installment_avg_days_late: float = Field(ge=0)
    ext_source_1: float = Field(ge=0, le=1)
    ext_source_2: float = Field(ge=0, le=1)
    ext_source_3: float = Field(ge=0, le=1)
    # Synthetic alternative-data inputs (clearly labeled to the user in the UI)
    syn_upi_txn_count_monthly: float = Field(ge=0)
    syn_avg_txn_amount: float = Field(ge=0)
    syn_txn_consistency: float = Field(ge=0, le=1)
    syn_utility_payment_reliability: float = Field(ge=0, le=1)
    syn_monthly_savings_rate: float = Field(ge=0, le=1)
    syn_income_stability_score: float = Field(ge=0, le=1)
    # Multi-tenancy & explicit consent
    target_institution_id: Optional[int] = None
    consent_granted: bool = False
    loan_tenure_months: int = Field(default=36, ge=6, le=360)
    annual_interest_rate: float = Field(default=0.14, ge=0.0, le=0.60)

    @model_validator(mode="after")
    def check_business_rules(self) -> "AssessmentRequest":
        if not self.consent_granted:
            raise ValueError("Explicit user consent (consent_granted=true) is required before processing financial data.")
        if self.monthly_annuity > self.monthly_income:
            raise ValueError("Monthly annuity cannot exceed monthly income.")
        if self.requested_credit_amount > self.monthly_income * 120:
            raise ValueError("Requested credit amount seems unrealistically high relative to income.")
        return self


class ExplanationItem(BaseModel):
    feature: str
    friendly_label: str
    shap_value: float
    contribution_type: str
    is_synthetic: bool


def _format_utc_iso(dt_val: Optional[dt.datetime]) -> Optional[str]:
    if dt_val is None:
        return None
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=dt.timezone.utc)
    return dt_val.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AssessmentResult(BaseModel):
    id: int
    model_version: str
    credit_score: int = Field(..., ge=300, le=850, description="Authoritative credit score in [300, 850]")
    risk_level: str
    default_probability: float = Field(..., ge=0.0, le=1.0)
    recommendation: str
    created_at: Optional[dt.datetime] = None
    top_contributors: list[ExplanationItem]

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    @field_serializer("created_at")
    def serialize_created_at(self, dt_val: Optional[dt.datetime]) -> Optional[str]:
        return _format_utc_iso(dt_val)


class AssessmentHistoryItem(BaseModel):
    id: int
    model_version: str
    credit_score: int = Field(..., ge=300, le=850, description="Authoritative credit score in [300, 850]")
    risk_level: str
    recommendation: str
    default_probability: float = Field(..., ge=0.0, le=1.0)
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    @field_serializer("created_at")
    def serialize_created_at(self, dt_val: Optional[dt.datetime]) -> Optional[str]:
        return _format_utc_iso(dt_val)


class SimulationRequest(BaseModel):
    monthly_income: Optional[float] = None
    requested_credit_amount: Optional[float] = None
    monthly_annuity: Optional[float] = None
    bureau_loan_count: Optional[int] = None
    bureau_overdue_ratio: Optional[float] = None
    prev_application_count: Optional[int] = None
    prev_approval_rate: Optional[float] = None
    installment_late_ratio: Optional[float] = None
    installment_avg_days_late: Optional[float] = None
    ext_source_1: Optional[float] = None
    ext_source_2: Optional[float] = None
    ext_source_3: Optional[float] = None
    syn_upi_txn_count_monthly: Optional[float] = None
    syn_avg_txn_amount: Optional[float] = None
    syn_txn_consistency: Optional[float] = None
    syn_utility_payment_reliability: Optional[float] = None
    syn_monthly_savings_rate: Optional[float] = None
    syn_income_stability_score: Optional[float] = None


class SimulationResult(BaseModel):
    original_score: int
    simulated_score: int
    score_delta: int
    original_risk_level: str
    simulated_risk_level: str
    original_default_probability: float
    simulated_default_probability: float
    original_recommendation: str
    simulated_recommendation: str
    insights: list[str]


# ---------- Institution ----------
class InstitutionStatus(BaseModel):
    id: int
    name: str
    type: str
    status: str
    latest_round: Optional[int]
    local_metrics: Optional[dict]
    global_model_version: Optional[str]


# ---------- Federated ----------
class FederatedTrainRequest(BaseModel):
    rounds: int = Field(default=20, ge=1, le=100)
    local_epochs: int = Field(default=10, ge=1, le=200)
    model_family: str = Field(default="logistic_regression", pattern="^(logistic_regression|federated_gbdt)$")
    clip_norm: float = Field(default=1.0, gt=0.0, le=50.0)
    noise_multiplier: float = Field(default=3.2, ge=0.0, le=20.0)
    early_stopping_patience: int = Field(default=5, ge=0, le=50)


class FederatedRoundOut(BaseModel):
    round_number: int
    status: str
    global_model_version: str
    participating_clients: list[str]
    metrics: dict
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    @field_serializer("created_at")
    def serialize_created_at(self, dt_val: Optional[dt.datetime]) -> Optional[str]:
        return _format_utc_iso(dt_val)



# ---------- Admin ----------
class AdminDashboardOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    total_applicants: int
    total_institutions: int
    total_assessments: int = 0
    total_users: int = 0
    current_global_model_version: Optional[str] = None
    latest_federated_round: Optional[int] = None
    centralized_metrics: Optional[dict] = None
    federated_metrics: Optional[dict] = None
    fairness_metrics: Optional[dict] = None
    system_status: str
    data_mode: str = "synthetic"
    model_trained_at: Optional[str] = None


class UserAdminOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    is_active: bool = True
    institution_name: Optional[str] = None
    created_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InstitutionAdminOut(BaseModel):
    id: int
    name: str
    type: str
    status: str
    reviewer_name: Optional[str] = None
    review_notes: Optional[str] = None
    reviewed_at: Optional[str] = None
    user_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class AuditLogOut(BaseModel):
    id: int
    assessment_id: int
    original_score: int
    corrected_score: int
    reason: str
    corrected_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("corrected_at")
    def serialize_corrected_at(self, dt_val: Optional[dt.datetime]) -> Optional[str]:
        return _format_utc_iso(dt_val)


class PlatformAuditLogOut(BaseModel):
    id: int
    actor_id: Optional[int] = None
    actor_email: Optional[str] = None
    action: str
    target_type: str
    target_id: Optional[str] = None
    details: Optional[dict] = None
    created_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ModelTrainingStatusOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    current_model_version: str
    training_status: str
    last_successful_training_at: Optional[str] = None
    latest_attempt_started_at: Optional[str] = None
    latest_attempt_completed_at: Optional[str] = None
    training_duration_seconds: Optional[float] = None
    training_run_id: Optional[str] = None
    dataset_version: Optional[str] = None
    metrics: Optional[dict] = None
    timestamp_source: str
    error_summary: Optional[str] = None


# ---------- Institution extended ----------
class ApplicationReviewOut(BaseModel):
    """Assessment summary visible to an institution user for review."""
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())
    id: int
    applicant_name: str
    credit_score: int
    risk_level: str
    recommendation: str
    default_probability: float
    model_version: str
    created_at: Optional[str] = None
    institution_decision: Optional[dict] = None


class InstitutionDecisionIn(BaseModel):
    assessment_id: int
    decision: str = Field(..., pattern="^(APPROVED|REJECTED|MORE_INFO)$")
    notes: Optional[str] = None


class InstitutionDecisionOut(BaseModel):
    id: int
    assessment_id: int
    institution_id: int
    institution_name: str
    decision: str
    notes: Optional[str] = None
    decided_at: str
    decided_by: str

    model_config = ConfigDict(from_attributes=True)


class LoanRepaymentIn(BaseModel):
    repayment_status: str = Field(..., pattern="^(CURRENT|DELINQUENT_30|DELINQUENT_90|DEFAULTED|PAID_OFF)$")
    label_default: Optional[int] = Field(default=None, ge=0, le=1)
    notes: Optional[str] = None

    @model_validator(mode="after")
    def infer_default_label(self) -> "LoanRepaymentIn":
        if self.label_default is None:
            if self.repayment_status in ("DEFAULTED", "DELINQUENT_90"):
                self.label_default = 1
            else:
                self.label_default = 0
        return self


class LoanRepaymentOut(BaseModel):
    id: int
    assessment_id: int
    institution_id: int
    repayment_status: str
    label_default: int
    recorded_at: str
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AdverseActionNoticeOut(BaseModel):
    id: int
    assessment_id: int
    credit_score: int
    principal_reasons: list[dict]
    dispute_contact: str
    created_at: str

    model_config = ConfigDict(from_attributes=True)


class DataSubjectRequestOut(BaseModel):
    id: int
    request_type: str
    status: str
    created_at: str
    message: str

    model_config = ConfigDict(from_attributes=True)
